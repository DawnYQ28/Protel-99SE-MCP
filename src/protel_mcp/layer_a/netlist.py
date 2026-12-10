"""Protel 99 SE Standard Netlist (.NET) parser, generator, validator, and BOM exporter."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class NetlistComponent:
    designator: str
    footprint: str
    value: str = ""
    extra_fields: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "designator": self.designator,
            "footprint": self.footprint,
            "value": self.value,
            "extra_fields": list(self.extra_fields),
        }


@dataclass
class NetlistNet:
    name: str
    nodes: list[str] = field(default_factory=list)  # e.g. ["R1-1", "D1-1"]

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "nodes": list(self.nodes)}


@dataclass
class Netlist:
    components: list[NetlistComponent] = field(default_factory=list)
    nets: list[NetlistNet] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "component_count": len(self.components),
            "net_count": len(self.nets),
            "components": [c.to_dict() for c in self.components],
            "nets": [n.to_dict() for n in self.nets],
        }


def parse_protel_netlist(text: str) -> Netlist:
    """Parse Protel Standard Netlist format ([...] components, (...) nets)."""
    # Normalize CRLF / stray CR so double-CR files also parse cleanly
    lines = [line.strip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    components: list[NetlistComponent] = []
    nets: list[NetlistNet] = []

    i = 0
    total = len(lines)
    while i < total:
        line = lines[i]
        if line == "[":
            block: list[str] = []
            i += 1
            while i < total and lines[i] != "]":
                block.append(lines[i])
                i += 1
            # Strip leading empty lines if any
            while block and not block[0]:
                block.pop(0)
            if block:
                designator = block[0] if len(block) > 0 else ""
                footprint = block[1] if len(block) > 1 else ""
                value = block[2] if len(block) > 2 else ""
                extra = [x for x in block[3:] if x]
                if designator:
                    components.append(
                        NetlistComponent(
                            designator=designator,
                            footprint=footprint,
                            value=value,
                            extra_fields=extra,
                        )
                    )
        elif line == "(":
            block = []
            i += 1
            while i < total and lines[i] != ")":
                if lines[i]:
                    block.append(lines[i])
                i += 1
            if block:
                nets.append(NetlistNet(name=block[0], nodes=block[1:]))
        i += 1

    return Netlist(components=components, nets=nets)


def format_protel_netlist(netlist: Netlist) -> str:
    """Serialize a Netlist into Protel 99 SE Standard Netlist (.NET) text."""
    out: list[str] = []
    for comp in netlist.components:
        out.append("[")
        out.append(comp.designator)
        out.append(comp.footprint)
        out.append(comp.value)
        extras = list(comp.extra_fields)
        while len(extras) < 3:
            extras.append("")
        out.extend(extras[:3])
        out.append("]")
    for net in netlist.nets:
        out.append("(")
        out.append(net.name)
        for node in net.nodes:
            out.append(node)
        out.append(")")
    return "\n".join(out) + "\n"


def validate_netlist(netlist: Netlist) -> dict[str, Any]:
    """Run electrical rule checks (ERC-style) on a Protel netlist."""
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    seen_designators: set[str] = set()
    for comp in netlist.components:
        if comp.designator in seen_designators:
            errors.append(
                {"code": "DUPLICATE_DESIGNATOR", "designator": comp.designator, "message": f"重复器件位号: {comp.designator}"}
            )
        seen_designators.add(comp.designator)
        if not comp.footprint.strip():
            warnings.append(
                {"code": "MISSING_FOOTPRINT", "designator": comp.designator, "message": f"器件 {comp.designator} 缺少 PCB 封装"}
            )

    seen_nets: set[str] = set()
    pin_owner: dict[str, str] = {}
    for net in netlist.nets:
        if net.name in seen_nets:
            errors.append({"code": "DUPLICATE_NET", "net": net.name, "message": f"重复网络名: {net.name}"})
        seen_nets.add(net.name)
        if len(net.nodes) < 2:
            warnings.append(
                {
                    "code": "SINGLE_NODE_NET",
                    "net": net.name,
                    "nodes": net.nodes,
                    "message": f"单脚/空网络（悬空）: {net.name} ({net.nodes})",
                }
            )
        for node in net.nodes:
            if "-" not in node:
                errors.append(
                    {"code": "INVALID_NODE_FORMAT", "net": net.name, "node": node, "message": f"引脚格式无效（应为 位号-引脚）: {node}"}
                )
                continue
            des, _pin = node.split("-", 1)
            if des not in seen_designators:
                errors.append(
                    {"code": "UNKNOWN_COMPONENT_IN_NET", "net": net.name, "node": node, "message": f"网络 {net.name} 引用了未定义器件: {des}"}
                )
            if node in pin_owner and pin_owner[node] != net.name:
                errors.append(
                    {
                        "code": "PIN_MULTI_NET_CONFLICT",
                        "node": node,
                        "nets": [pin_owner[node], net.name],
                        "message": f"引脚 {node} 同时连接到了多个网络: {pin_owner[node]}, {net.name}",
                    }
                )
            pin_owner[node] = net.name

    return {
        "ok": len(errors) == 0,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
    }


def export_bom_csv(netlist: Netlist, output_path: str | Path | None = None) -> tuple[str, list[dict[str, Any]]]:
    """Group components by (value, footprint) and produce a BOM CSV and structured rows."""
    groups: dict[tuple[str, str], list[str]] = {}
    for comp in netlist.components:
        key = (comp.value.strip(), comp.footprint.strip())
        groups.setdefault(key, []).append(comp.designator)

    rows: list[dict[str, Any]] = []
    for idx, ((value, footprint), designators) in enumerate(sorted(groups.items()), start=1):
        designators_sorted = sorted(designators)
        rows.append(
            {
                "item": idx,
                "value": value,
                "footprint": footprint,
                "quantity": len(designators_sorted),
                "designators": ", ".join(designators_sorted),
            }
        )

    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=["item", "value", "footprint", "quantity", "designators"])
    writer.writeheader()
    writer.writerows(rows)
    csv_text = buf.getvalue()

    if output_path is not None:
        dest = Path(output_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(csv_text, encoding="utf-8-sig")

    return csv_text, rows
