"""Protel 99 SE ASCII Schematic (.SCH) generator and parser.

Format header: Protel for Windows - Schematic Capture Ascii File Version 1.2 - 2.0
Coordinates are in Protel schematic units (10 mil increments; 1 unit = 10 mil = 0.254 mm).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

SCH_ASCII_HEADER = "Protel for Windows - Schematic Capture Ascii File Version 1.2 - 2.0"


@dataclass
class SchPin:
    designator: str
    name: str
    x: int
    y: int
    length: int = 20
    orientation: int = 0  # 0=right, 1=up, 2=left, 3=down
    electrical: int = 4  # 4=Passive


@dataclass
class SchComponent:
    designator: str
    lib_reference: str
    value: str = ""
    footprint: str = ""
    x: int = 200
    y: int = 200
    orientation: int = 0
    pins: list[SchPin] = field(default_factory=list)


@dataclass
class SchWire:
    x1: int
    y1: int
    x2: int
    y2: int


@dataclass
class SchNetLabel:
    text: str
    x: int
    y: int
    orientation: int = 0


@dataclass
class SchPowerPort:
    text: str
    x: int
    y: int
    style: int = 1  # 1=Bar, 4=Power Ground
    orientation: int = 1


@dataclass
class SchSheet:
    title: str = "ProtelMCP Schematic"
    components: list[SchComponent] = field(default_factory=list)
    wires: list[SchWire] = field(default_factory=list)
    net_labels: list[SchNetLabel] = field(default_factory=list)
    power_ports: list[SchPowerPort] = field(default_factory=list)


def _fmt_record(pairs: list[tuple[str, Any]]) -> str:
    return "|" + "|".join(f"{k}={v}" for k, v in pairs)


def build_sch_ascii(sheet: SchSheet) -> str:
    """Serialize a SchSheet into Protel 99 SE ASCII .SCH text."""
    lines: list[str] = [
        SCH_ASCII_HEADER,
        _fmt_record(
            [
                ("RECORD", 31),
                ("FONTIDCOUNT", 1),
                ("SIZE1", 10),
                ("FONTNAME1", "Times New Roman"),
                ("USEMBCS", "T"),
                ("ISBOC", "T"),
                ("HOTSPOTGRIDON", "T"),
                ("HOTSPOTGRIDSIZE", 4),
                ("SHEETSTYLE", 4),  # A4
                ("SYSTEMFONT", 1),
                ("BORDERON", "T"),
                ("TITLEBLOCKON", "T"),
                ("SHEETNUMBERSPACESIZE", 4),
                ("AREACOLOR", 16317695),
                ("SNAPGRIDON", "T"),
                ("SNAPGRIDSIZE", 10),
                ("VISIBLEGRIDON", "T"),
                ("VISIBLEGRIDSIZE", 10),
                ("CUSTOMX", 1150),
                ("CUSTOMY", 760),
                ("CUSTOMXZONES", 6),
                ("CUSTOMYZONES", 4),
                ("CUSTOMMARGINWIDTH", 20),
                ("DISPLAY_UNIT", 4),
            ]
        ),
    ]

    record_idx = 0
    for comp in sheet.components:
        comp_owner_idx = record_idx
        lines.append(
            _fmt_record(
                [
                    ("RECORD", 1),
                    ("LIBREFERENCE", comp.lib_reference),
                    ("PARTCOUNT", 2),
                    ("DISPLAYMODECOUNT", 1),
                    ("INDEXINSHEET", comp_owner_idx),
                    ("OWNERPARTID", -1),
                    ("LOCATION.X", comp.x),
                    ("LOCATION.Y", comp.y),
                    ("ORIENTATION", comp.orientation),
                    ("CURRENTPARTID", 1),
                    ("LIBRARYPATH", "*"),
                    ("SOURCELIBRARYNAME", "*"),
                    ("TARGETFILENAME", "*"),
                    ("AREACOLOR", 11599871),
                    ("COLOR", 128),
                    ("PARTIDLOCKED", "F"),
                    ("DESIGNITEMID", comp.lib_reference),
                ]
            )
        )
        record_idx += 1

        # Component body rectangle
        lines.append(
            _fmt_record(
                [
                    ("RECORD", 14),
                    ("OWNERINDEX", comp_owner_idx),
                    ("ISNOTACCESIBLE", "T"),
                    ("OWNERPARTID", 1),
                    ("LOCATION.X", comp.x - 20),
                    ("LOCATION.Y", comp.y - 15),
                    ("CORNER.X", comp.x + 20),
                    ("CORNER.Y", comp.y + 15),
                    ("COLOR", 128),
                    ("AREACOLOR", 11599871),
                    ("ISSOLID", "T"),
                ]
            )
        )
        record_idx += 1

        # Pins
        pins = comp.pins or [
            SchPin("1", "1", comp.x - 20, comp.y, length=20, orientation=2),
            SchPin("2", "2", comp.x + 20, comp.y, length=20, orientation=0),
        ]
        for pin in pins:
            lines.append(
                _fmt_record(
                    [
                        ("RECORD", 2),
                        ("OWNERINDEX", comp_owner_idx),
                        ("OWNERPARTID", 1),
                        ("FORMALTYPE", 1),
                        ("ELECTRICAL", pin.electrical),
                        ("PINCONGLOMERATE", 56 | (pin.orientation & 3)),
                        ("PINLENGTH", pin.length),
                        ("LOCATION.X", pin.x),
                        ("LOCATION.Y", pin.y),
                        ("NAME", pin.name),
                        ("DESIGNATOR", pin.designator),
                    ]
                )
            )
            record_idx += 1

        # Designator (RECORD=34)
        lines.append(
            _fmt_record(
                [
                    ("RECORD", 34),
                    ("OWNERINDEX", comp_owner_idx),
                    ("OWNERPARTID", -1),
                    ("LOCATION.X", comp.x - 15),
                    ("LOCATION.Y", comp.y + 20),
                    ("COLOR", 8388608),
                    ("FONTID", 1),
                    ("TEXT", comp.designator),
                    ("NAME", "Designator"),
                    ("READONLYSTATE", 1),
                ]
            )
        )
        record_idx += 1

        # Comment / Value (RECORD=41)
        if comp.value:
            lines.append(
                _fmt_record(
                    [
                        ("RECORD", 41),
                        ("OWNERINDEX", comp_owner_idx),
                        ("OWNERPARTID", -1),
                        ("LOCATION.X", comp.x - 15),
                        ("LOCATION.Y", comp.y - 30),
                        ("COLOR", 8388608),
                        ("FONTID", 1),
                        ("TEXT", comp.value),
                        ("NAME", "Comment"),
                    ]
                )
            )
            record_idx += 1

        # Footprint (RECORD=41)
        if comp.footprint:
            lines.append(
                _fmt_record(
                    [
                        ("RECORD", 41),
                        ("OWNERINDEX", comp_owner_idx),
                        ("OWNERPARTID", -1),
                        ("LOCATION.X", comp.x - 15),
                        ("LOCATION.Y", comp.y - 42),
                        ("COLOR", 8388608),
                        ("FONTID", 1),
                        ("ISHIDDEN", "T"),
                        ("TEXT", comp.footprint),
                        ("NAME", "Footprint"),
                    ]
                )
            )
            record_idx += 1

    # Wires (RECORD=27)
    for wire in sheet.wires:
        lines.append(
            _fmt_record(
                [
                    ("RECORD", 27),
                    ("OWNERPARTID", -1),
                    ("LINEWIDTH", 1),
                    ("COLOR", 8388608),
                    ("LOCATIONCOUNT", 2),
                    ("X1", wire.x1),
                    ("Y1", wire.y1),
                    ("X2", wire.x2),
                    ("Y2", wire.y2),
                ]
            )
        )

    # Net labels (RECORD=25)
    for label in sheet.net_labels:
        lines.append(
            _fmt_record(
                [
                    ("RECORD", 25),
                    ("OWNERPARTID", -1),
                    ("LOCATION.X", label.x),
                    ("LOCATION.Y", label.y),
                    ("ORIENTATION", label.orientation),
                    ("COLOR", 128),
                    ("FONTID", 1),
                    ("TEXT", label.text),
                ]
            )
        )

    # Power ports (RECORD=17)
    for pwr in sheet.power_ports:
        lines.append(
            _fmt_record(
                [
                    ("RECORD", 17),
                    ("OWNERPARTID", -1),
                    ("STYLE", pwr.style),
                    ("SHOWNETNAME", "T"),
                    ("LOCATION.X", pwr.x),
                    ("LOCATION.Y", pwr.y),
                    ("ORIENTATION", pwr.orientation),
                    ("COLOR", 128),
                    ("FONTID", 1),
                    ("TEXT", pwr.text),
                ]
            )
        )

    return "\n".join(lines) + "\n"


def _parse_kv_line(line: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for token in line.strip().split("|"):
        if "=" in token:
            k, v = token.split("=", 1)
            out[k.strip().upper()] = v.strip()
    return out


def parse_sch_ascii(text: str) -> dict[str, Any]:
    """Parse Protel 99 SE ASCII .SCH text into structured components, wires, and nets."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    header = lines[0] if lines else ""
    records: list[dict[str, str]] = [_parse_kv_line(ln) for ln in lines[1:] if "|RECORD=" in ln or ln.startswith("RECORD=")]

    comp_by_index: dict[int, dict[str, Any]] = {}
    wires: list[dict[str, int]] = []
    net_labels: list[dict[str, Any]] = []
    power_ports: list[dict[str, Any]] = []

    for rec_idx, rec in enumerate(records):
        rtype = rec.get("RECORD", "")
        if rtype == "1":
            idx_key = int(rec.get("INDEXINSHEET", rec_idx))
            comp_by_index[idx_key] = {
                "index": idx_key,
                "lib_reference": rec.get("LIBREFERENCE", ""),
                "designator": "",
                "value": "",
                "footprint": "",
                "x": int(float(rec.get("LOCATION.X", "0"))),
                "y": int(float(rec.get("LOCATION.Y", "0"))),
                "pins": [],
            }
        elif rtype == "2":
            owner = int(rec.get("OWNERINDEX", "-1"))
            if owner in comp_by_index:
                comp_by_index[owner]["pins"].append(
                    {
                        "designator": rec.get("DESIGNATOR", ""),
                        "name": rec.get("NAME", ""),
                        "x": int(float(rec.get("LOCATION.X", "0"))),
                        "y": int(float(rec.get("LOCATION.Y", "0"))),
                    }
                )
        elif rtype == "34":
            owner = int(rec.get("OWNERINDEX", "-1"))
            if owner in comp_by_index:
                comp_by_index[owner]["designator"] = rec.get("TEXT", "")
        elif rtype == "41":
            owner = int(rec.get("OWNERINDEX", "-1"))
            if owner in comp_by_index:
                name = rec.get("NAME", "").lower()
                if name == "comment":
                    comp_by_index[owner]["value"] = rec.get("TEXT", "")
                elif name == "footprint":
                    comp_by_index[owner]["footprint"] = rec.get("TEXT", "")
        elif rtype == "27":
            wires.append(
                {
                    "x1": int(float(rec.get("X1", "0"))),
                    "y1": int(float(rec.get("Y1", "0"))),
                    "x2": int(float(rec.get("X2", "0"))),
                    "y2": int(float(rec.get("Y2", "0"))),
                }
            )
        elif rtype == "25":
            net_labels.append(
                {
                    "text": rec.get("TEXT", ""),
                    "x": int(float(rec.get("LOCATION.X", "0"))),
                    "y": int(float(rec.get("LOCATION.Y", "0"))),
                }
            )
        elif rtype == "17":
            power_ports.append(
                {
                    "text": rec.get("TEXT", ""),
                    "x": int(float(rec.get("LOCATION.X", "0"))),
                    "y": int(float(rec.get("LOCATION.Y", "0"))),
                }
            )

    return {
        "header": header,
        "record_count": len(records),
        "components": list(comp_by_index.values()),
        "wires": wires,
        "net_labels": net_labels,
        "power_ports": power_ports,
    }
