"""Pure-Python parser for Protel 99 SE Binary Schematic (.Sch Version 1.2 - 2.0) files.

Parses embedded symbol library definitions (pins, parts), sheet component instances,
wires, junctions, power ports, and net labels, then extracts a real electrical Netlist
and ASCII-compatible schematic representation.
"""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Any

from .netlist import Netlist, NetlistComponent, NetlistNet
from .sch_ascii import (
    SchComponent,
    SchNetLabel,
    SchPin,
    SchPowerPort,
    SchSheet,
    SchWire,
    build_sch_ascii,
)

BINARY_SCH_SIG = b"Protel for Windows - Schematic Capture Binary File Version 1.2 - 2.0"


def _r_pstr(buf: bytes, pos: int) -> tuple[str, int]:
    ln = buf[pos]
    return buf[pos + 1 : pos + 1 + ln].decode("gb18030", errors="replace"), pos + 1 + ln


def _transform_pin(
    cx: int,
    cy: int,
    comp_orient: int,
    px: int,
    py: int,
    pinlen: int,
    pin_orient: int,
) -> tuple[int, int]:
    """Compute schematic sheet (x, y) of a pin's electrical connection endpoint."""
    po = pin_orient & 3
    if po == 0:
        lx, ly = px + pinlen, py
    elif po == 1:
        lx, ly = px, py + pinlen
    elif po == 2:
        lx, ly = px - pinlen, py
    else:
        lx, ly = px, py - pinlen

    if comp_orient & 4:  # mirrored horizontally
        lx = -lx
    rot = comp_orient & 3
    if rot == 0:
        rx, ry = lx, ly
    elif rot == 1:
        rx, ry = -ly, lx
    elif rot == 2:
        rx, ry = -lx, -ly
    else:
        rx, ry = ly, -lx
    return cx + rx, cy + ry


def _point_on_segment(px: int, py: int, x1: int, y1: int, x2: int, y2: int, tol: int = 2) -> bool:
    if px < min(x1, x2) - tol or px > max(x1, x2) + tol:
        return False
    if py < min(y1, y2) - tol or py > max(y1, y2) + tol:
        return False
    dx, dy = x2 - x1, y2 - y1
    if dx == 0 and dy == 0:
        return abs(px - x1) <= tol and abs(py - y1) <= tol
    # Cross product distance check for axis-aligned or diagonal wire segments
    cross = abs((px - x1) * dy - (py - y1) * dx)
    seg_len = max(abs(dx), abs(dy))
    return cross <= tol * seg_len


def parse_sch_binary(data: bytes) -> dict[str, Any]:
    """Parse Protel 99 SE Binary Schematic (Version 1.2 - 2.0) bytes into components, pins, wires, nets."""
    if not data or len(data) < 80:
        raise ValueError("File too small to be a Protel 99 SE Binary Schematic")
    hlen = data[0]
    sig = data[1 : 1 + hlen]
    if BINARY_SCH_SIG not in sig:
        raise ValueError(f"Unsupported binary schematic header: {sig!r}")

    pos = 1 + hlen
    rec_cnt, font_cnt = struct.unpack_from("<IH", data, pos)
    pos += 6
    for _ in range(font_cnt):
        pos += 8
        _, pos = _r_pstr(data, pos)

    sym_cnt = struct.unpack_from("<H", data, pos)[0]
    pos += 2

    # 1. Parse embedded symbol definitions
    symbols: list[dict[str, Any]] = []
    for _ in range(sym_cnt):
        pos += 2  # version/flags
        libref, pos = _r_pstr(data, pos)
        _, pos = _r_pstr(data, pos)
        desc, pos = _r_pstr(data, pos)
        fps: list[str] = []
        for _ in range(4):
            fp, pos = _r_pstr(data, pos)
            fps.append(fp)
        for _ in range(8):
            _, pos = _r_pstr(data, pos)
        def_des, pos = _r_pstr(data, pos)
        _, pos = _r_pstr(data, pos)
        part_cnt = struct.unpack_from("<H", data, pos)[0]
        pos += 2

        pins_by_part: dict[int, list[dict[str, Any]]] = {}
        for part_idx in range(1, part_cnt + 1):
            pos += 4  # part origin offset
            part_pins: list[dict[str, Any]] = []
            blocks = 0
            while blocks < 3 and pos < len(data):
                t = data[pos]
                if t == 0xFF:
                    pos += 1
                    blocks += 1
                elif t == 0x02:  # Pin
                    pinlen, px, py = struct.unpack_from("<hhh", data, pos + 7)
                    orient = data[pos + 13]
                    pos += 18
                    pname, pos = _r_pstr(data, pos)
                    pdes, pos = _r_pstr(data, pos)
                    if blocks == 0:  # Normal display mode
                        part_pins.append(
                            {
                                "designator": pdes or pname,
                                "name": pname or pdes,
                                "x": px,
                                "y": py,
                                "length": pinlen,
                                "orientation": orient,
                            }
                        )
                elif t == 0x0B:
                    pos += 27
                elif t == 0x0C:
                    pos += 25
                elif t == 0x0D:
                    pos += 16
                elif t == 0x0E:
                    pos += 20
                elif t == 0x06:
                    cnt = struct.unpack_from("<H", data, pos + 8)[0]
                    pos += 10 + cnt * 4
                elif t == 0x07:
                    cnt = struct.unpack_from("<H", data, pos + 12)[0]
                    pos += 14 + cnt * 4
                else:
                    raise ValueError(f"Unsupported symbol primitive 0x{t:02X} at 0x{pos:X} in symbol {libref!r}")
            pins_by_part[part_idx] = part_pins

        symbols.append(
            {
                "lib_reference": libref,
                "description": desc,
                "default_footprint": fps[0] if fps else "",
                "default_designator": def_des,
                "part_count": part_cnt,
                "pins_by_part": pins_by_part,
            }
        )

    # 2. Skip 52-byte sheet header and parse sheet objects until 0xFF
    pos += 52
    instances: list[dict[str, Any]] = []
    wires: list[list[tuple[int, int]]] = []
    net_labels: list[dict[str, Any]] = []
    power_ports: list[dict[str, Any]] = []
    junctions: list[tuple[int, int]] = []
    current_comp: dict[str, Any] | None = None

    while pos < len(data):
        t = data[pos]
        if t == 0xFF:
            break
        if t == 0x01:  # Component instance
            cx, cy = struct.unpack_from("<hh", data, pos + 1)
            orient = data[pos + 5]
            cur_part = struct.unpack_from("<H", data, pos + 9)[0]
            sym_id = struct.unpack_from("<H", data, pos + 11)[0]
            pos += 15
            libref, pos = _r_pstr(data, pos)
            fp, pos = _r_pstr(data, pos)
            sym = symbols[sym_id] if 0 <= sym_id < len(symbols) else None
            part_num = max(1, cur_part) if sym and cur_part <= sym["part_count"] else 1
            raw_pins = sym["pins_by_part"].get(part_num, []) if sym else []
            resolved_pins = []
            for p in raw_pins:
                ex, ey = _transform_pin(cx, cy, orient, p["x"], p["y"], p["length"], p["orientation"])
                resolved_pins.append(
                    {
                        "designator": p["designator"],
                        "name": p["name"],
                        "x": ex,
                        "y": ey,
                    }
                )
            current_comp = {
                "designator": "",
                "value": "",
                "lib_reference": libref or (sym["lib_reference"] if sym else ""),
                "footprint": fp or (sym["default_footprint"] if sym else ""),
                "x": cx,
                "y": cy,
                "orientation": orient,
                "part": part_num,
                "symbol_id": sym_id,
                "pins": resolved_pins,
            }
            instances.append(current_comp)
        elif t == 0x22:  # Designator
            pos += 14
            txt, pos = _r_pstr(data, pos)
            if current_comp is not None:
                current_comp["designator"] = txt.strip()
        elif t == 0x23:  # PartType / Value
            pos += 14
            txt, pos = _r_pstr(data, pos)
            if current_comp is not None:
                current_comp["value"] = txt.strip()
        elif t in (0x24, 0x26):
            pos += 14
            _, pos = _r_pstr(data, pos)
        elif t == 0x11:  # Power port
            style = data[pos + 1]
            px, py = struct.unpack_from("<hh", data, pos + 2)
            orient = data[pos + 6]
            pos += 12
            txt, pos = _r_pstr(data, pos)
            power_ports.append({"text": txt.strip(), "x": px, "y": py, "style": style, "orientation": orient})
        elif t == 0x19:  # Net label
            lx, ly = struct.unpack_from("<hh", data, pos + 1)
            pos += 13
            txt, pos = _r_pstr(data, pos)
            net_labels.append({"text": txt.strip(), "x": lx, "y": ly})
        elif t == 0x04:  # Free text annotation
            pos += 13
            _, pos = _r_pstr(data, pos)
        elif t == 0x1B:  # Wire polyline
            cnt = struct.unpack_from("<H", data, pos + 7)[0]
            pts = [struct.unpack_from("<hh", data, pos + 9 + i * 4) for i in range(cnt)]
            wires.append(pts)
            pos += 9 + cnt * 4
        elif t == 0x1D:  # Junction
            jx, jy = struct.unpack_from("<hh", data, pos + 1)
            junctions.append((jx, jy))
            pos += 11
        elif t == 0x0D:
            pos += 16
        elif t == 0x0E:
            pos += 20
        elif t == 0x06:
            cnt = struct.unpack_from("<H", data, pos + 8)[0]
            pos += 10 + cnt * 4
        elif t == 0x07:
            cnt = struct.unpack_from("<H", data, pos + 12)[0]
            pos += 14 + cnt * 4
        elif t == 0x0B:
            pos += 27
        elif t == 0x0C:
            pos += 25
        else:
            break

    # 3. Extract electrical connectivity using Union-Find over wire segments, pins, labels, and power ports
    wire_segs: list[tuple[int, int, int, int]] = []
    for pts in wires:
        for i in range(len(pts) - 1):
            wire_segs.append((pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1]))

    parent: dict[Any, Any] = {}

    def find(x: Any) -> Any:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: Any, b: Any) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    # Connect wire segment endpoints and touching wire vertices
    for idx, (x1, y1, x2, y2) in enumerate(wire_segs):
        wkey = ("W", idx)
        union(wkey, ("P", x1, y1))
        union(wkey, ("P", x2, y2))

    # Connect T-junctions where one wire endpoint lies on another wire segment
    endpoints = set()
    for x1, y1, x2, y2 in wire_segs:
        endpoints.add((x1, y1))
        endpoints.add((x2, y2))
    for jx, jy in junctions:
        endpoints.add((jx, jy))
    for ex, ey in endpoints:
        pkey = ("P", ex, ey)
        for idx, (x1, y1, x2, y2) in enumerate(wire_segs):
            if _point_on_segment(ex, ey, x1, y1, x2, y2, tol=1):
                union(pkey, ("W", idx))

    # Attach power ports and net labels (and merge global names)
    named_nodes: dict[Any, str] = {}
    for pwr in power_ports:
        if not pwr["text"]:
            continue
        pkey = ("P", pwr["x"], pwr["y"])
        gkey = ("NETNAME", pwr["text"])
        union(pkey, gkey)
        named_nodes[gkey] = pwr["text"]
        for idx, (x1, y1, x2, y2) in enumerate(wire_segs):
            if _point_on_segment(pwr["x"], pwr["y"], x1, y1, x2, y2, tol=2):
                union(pkey, ("W", idx))

    for lb in net_labels:
        if not lb["text"]:
            continue
        pkey = ("P", lb["x"], lb["y"])
        gkey = ("NETNAME", lb["text"])
        union(pkey, gkey)
        named_nodes[gkey] = lb["text"]
        for idx, (x1, y1, x2, y2) in enumerate(wire_segs):
            if _point_on_segment(lb["x"], lb["y"], x1, y1, x2, y2, tol=2):
                union(pkey, ("W", idx))

    # Merge multi-part physical components and attach pins to connectivity graph
    phys_comps: dict[str, dict[str, Any]] = {}
    pin_entries: list[tuple[str, str, int, int]] = []
    for inst in instances:
        des = inst["designator"]
        if not des or des == "*":
            continue
        if des not in phys_comps:
            phys_comps[des] = {
                "designator": des,
                "value": inst["value"],
                "lib_reference": inst["lib_reference"],
                "footprint": inst["footprint"],
                "x": inst["x"],
                "y": inst["y"],
                "pins": [],
                "_seen_pins": set(),
            }
        else:
            if not phys_comps[des]["footprint"] and inst["footprint"]:
                phys_comps[des]["footprint"] = inst["footprint"]
            if not phys_comps[des]["value"] and inst["value"]:
                phys_comps[des]["value"] = inst["value"]
        for pin in inst["pins"]:
            pdes = str(pin["designator"]).strip()
            if not pdes:
                continue
            pkey = ("P", pin["x"], pin["y"])
            find(pkey)
            for idx, (x1, y1, x2, y2) in enumerate(wire_segs):
                if _point_on_segment(pin["x"], pin["y"], x1, y1, x2, y2, tol=2):
                    union(pkey, ("W", idx))
            if pdes not in phys_comps[des]["_seen_pins"]:
                phys_comps[des]["_seen_pins"].add(pdes)
                phys_comps[des]["pins"].append(pin)
                pin_entries.append((des, pdes, pin["x"], pin["y"]))

    # Group pins by connected component root
    root_name: dict[Any, str] = {}
    for gkey, name in named_nodes.items():
        r = find(gkey)
        if r not in root_name:
            root_name[r] = name

    nets_map: dict[Any, list[str]] = {}
    for des, pdes, px, py in pin_entries:
        r = find(("P", px, py))
        node = f"{des}-{pdes}"
        lst = nets_map.setdefault(r, [])
        if node not in lst:
            lst.append(node)

    # Build final Netlist (only nets with >=2 pins, or named nets with >=1 pin)
    final_nets: list[NetlistNet] = []
    auto_idx = 1
    used_names: set[str] = set()
    for root, nodes in nets_map.items():
        name = root_name.get(root, "")
        if len(nodes) < 2 and not name:
            continue
        if not name:
            name = f"NET_{nodes[0].replace('-', '_')}"
            while name in used_names:
                auto_idx += 1
                name = f"NET_{auto_idx}"
        elif name in used_names:
            # Merge into existing net with same name
            for existing in final_nets:
                if existing.name == name:
                    for n in nodes:
                        if n not in existing.nodes:
                            existing.nodes.append(n)
                    break
            continue
        used_names.add(name)
        final_nets.append(NetlistNet(name=name, nodes=sorted(nodes)))

    components_clean: list[dict[str, Any]] = []
    nl_comps: list[NetlistComponent] = []
    for des in sorted(phys_comps.keys()):
        c = phys_comps[des]
        c.pop("_seen_pins", None)
        components_clean.append(c)
        nl_comps.append(NetlistComponent(des, c["footprint"], c["value"]))

    netlist = Netlist(components=nl_comps, nets=sorted(final_nets, key=lambda n: n.name))

    # Also build an ASCII-compatible SchSheet for downstream placement & preview
    sch_sheet = SchSheet(
        title="Converted Binary Schematic",
        components=[
            SchComponent(
                designator=c["designator"],
                lib_reference=c["lib_reference"],
                value=c["value"],
                footprint=c["footprint"],
                x=c["x"],
                y=c["y"],
                pins=[SchPin(p["designator"], p["name"], p["x"], p["y"]) for p in c["pins"]],
            )
            for c in components_clean
        ],
        wires=[SchWire(x1, y1, x2, y2) for (x1, y1, x2, y2) in wire_segs],
        net_labels=[SchNetLabel(lb["text"], lb["x"], lb["y"]) for lb in net_labels if lb["text"]],
        power_ports=[SchPowerPort(pw["text"], pw["x"], pw["y"], pw["style"], pw["orientation"]) for pw in power_ports if pw["text"]],
    )

    return {
        "symbol_count": len(symbols),
        "instance_count": len(instances),
        "physical_component_count": len(components_clean),
        "wire_segment_count": len(wire_segs),
        "power_port_count": len(power_ports),
        "net_label_count": len(net_labels),
        "net_count": len(netlist.nets),
        "components": components_clean,
        "netlist": netlist,
        "sch_ascii": build_sch_ascii(sch_sheet),
    }


def load_sch_any(path: str | Path) -> dict[str, Any]:
    """Load either Binary or ASCII Protel 99 SE .Sch file seamlessly."""
    raw = Path(path).read_bytes()
    if BINARY_SCH_SIG in raw[:96]:
        return parse_sch_binary(raw)
    text = raw.decode("gb18030", errors="replace")
    return {"sch_ascii": text, "netlist": None}
