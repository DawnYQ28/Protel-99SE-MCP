"""Protel 99 SE ASCII PCB (.PCB) generator, parser, and basic DRC checker.

Supports generating Protel 99 SE PCB 4.0 ASCII files (coordinates in mil; 1 mm = 39.3701 mil)
and extracting |RECORD=...| metadata from both ASCII and Binary PCB 4.0 files.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

PCB_ASCII_HEADER = "|RECORD=Board|FILENAME={filename}|VERSION=4.00"
MM_TO_MIL = 39.37007874


def mm_to_mil(mm: float) -> float:
    return round(float(mm) * MM_TO_MIL, 2)


def _mil(val: float) -> str:
    return f"{val:.2f}mil"


@dataclass
class PcbPad:
    name: str
    x_mil: float
    y_mil: float
    net: str = ""
    size_x_mil: float = 60.0
    size_y_mil: float = 60.0
    hole_mil: float = 32.0
    layer: str = "MULTILAYER"  # MULTILAYER for THT, TOP/BOTTOM for SMD
    shape: str = "ROUND"  # ROUND, RECTANGLE, OCTAGONAL


@dataclass
class PcbComponent:
    designator: str
    footprint: str
    comment: str = ""
    x_mil: float = 1000.0
    y_mil: float = 1000.0
    rotation_deg: float = 0.0
    layer: str = "TOP"
    pads: list[PcbPad] = field(default_factory=list)


@dataclass
class PcbTrack:
    x1_mil: float
    y1_mil: float
    x2_mil: float
    y2_mil: float
    width_mil: float = 10.0
    layer: str = "TOP"
    net: str = ""


@dataclass
class PcbVia:
    x_mil: float
    y_mil: float
    diameter_mil: float = 28.0
    hole_mil: float = 14.0
    net: str = ""


@dataclass
class PcbBoardSpec:
    filename: str = "board.pcb"
    origin_x_mil: float = 1000.0
    origin_y_mil: float = 1000.0
    width_mil: float = 2000.0
    height_mil: float = 1500.0
    nets: list[str] = field(default_factory=list)
    components: list[PcbComponent] = field(default_factory=list)
    tracks: list[PcbTrack] = field(default_factory=list)
    vias: list[PcbVia] = field(default_factory=list)


def _rec(pairs: list[tuple[str, Any]]) -> str:
    return "|" + "|".join(f"{k}={v}" for k, v in pairs)


def build_pcb_ascii(spec: PcbBoardSpec) -> str:
    """Generate a Protel 99 SE PCB 4.0 ASCII file with board outline, nets, parts, pads, tracks, vias."""
    ox, oy = spec.origin_x_mil, spec.origin_y_mil
    w, h = spec.width_mil, spec.height_mil

    lines: list[str] = [
        _rec(
            [
                ("RECORD", "Board"),
                ("FILENAME", spec.filename),
                ("KIND", "Protel_Advanced_PCB"),
                ("VERSION", "4.00"),
                ("SHEETX", _mil(ox)),
                ("SHEETY", _mil(oy)),
                ("SHEETWIDTH", _mil(w)),
                ("SHEETHEIGHT", _mil(h)),
                ("LAYER1NAME", "TopLayer"),
                ("LAYER32NAME", "BottomLayer"),
                ("DISPLAYUNIT", 0),
                ("SNAPGRIDSIZE", "5mil"),
            ]
        )
    ]

    # Nets
    net_names: list[str] = []
    seen_nets: set[str] = set()
    for n in spec.nets:
        if n and n not in seen_nets:
            seen_nets.add(n)
            net_names.append(n)
    for comp in spec.components:
        for pad in comp.pads:
            if pad.net and pad.net not in seen_nets:
                seen_nets.add(pad.net)
                net_names.append(pad.net)
    for trk in spec.tracks:
        if trk.net and trk.net not in seen_nets:
            seen_nets.add(trk.net)
            net_names.append(trk.net)

    net_id_map: dict[str, int] = {}
    for idx, name in enumerate(net_names):
        net_id_map[name] = idx
        lines.append(_rec([("RECORD", "Net"), ("ID", idx), ("NAME", name)]))

    # KeepOutLayer board outline rectangle
    corners = [
        (ox, oy, ox + w, oy),
        (ox + w, oy, ox + w, oy + h),
        (ox + w, oy + h, ox, oy + h),
        (ox, oy + h, ox, oy),
    ]
    for x1, y1, x2, y2 in corners:
        lines.append(
            _rec(
                [
                    ("RECORD", "Track"),
                    ("LAYER", "KEEPOUT"),
                    ("X1", _mil(x1)),
                    ("Y1", _mil(y1)),
                    ("X2", _mil(x2)),
                    ("Y2", _mil(y2)),
                    ("WIDTH", _mil(10.0)),
                ]
            )
        )

    # Components and their pads
    for comp_idx, comp in enumerate(spec.components):
        lines.append(
            _rec(
                [
                    ("RECORD", "Component"),
                    ("ID", comp_idx),
                    ("LAYER", comp.layer),
                    ("X", _mil(comp.x_mil)),
                    ("Y", _mil(comp.y_mil)),
                    ("ROTATION", f"{comp.rotation_deg:.2f}"),
                    ("PATTERN", comp.footprint),
                    ("SOURCEDESIGNATOR", comp.designator),
                    ("NAMEON", "TRUE"),
                    ("COMMENTON", "TRUE" if comp.comment else "FALSE"),
                ]
            )
        )
        # Silkscreen designator text
        lines.append(
            _rec(
                [
                    ("RECORD", "Text"),
                    ("COMPONENT", comp_idx),
                    ("LAYER", "TOPOVERLAY" if comp.layer.upper() == "TOP" else "BOTTOMOVERLAY"),
                    ("X", _mil(comp.x_mil)),
                    ("Y", _mil(comp.y_mil + 60.0)),
                    ("HEIGHT", _mil(50.0)),
                    ("WIDTH", _mil(8.0)),
                    ("TEXT", comp.designator),
                    ("DESIGNATOR", "TRUE"),
                ]
            )
        )
        if comp.comment:
            lines.append(
                _rec(
                    [
                        ("RECORD", "Text"),
                        ("COMPONENT", comp_idx),
                        ("LAYER", "TOPOVERLAY" if comp.layer.upper() == "TOP" else "BOTTOMOVERLAY"),
                        ("X", _mil(comp.x_mil)),
                        ("Y", _mil(comp.y_mil - 70.0)),
                        ("HEIGHT", _mil(40.0)),
                        ("WIDTH", _mil(6.0)),
                        ("TEXT", comp.comment),
                        ("COMMENT", "TRUE"),
                    ]
                )
            )
        for pad in comp.pads:
            pairs: list[tuple[str, Any]] = [
                ("RECORD", "Pad"),
                ("COMPONENT", comp_idx),
                ("LAYER", pad.layer),
                ("NAME", pad.name),
                ("X", _mil(pad.x_mil)),
                ("Y", _mil(pad.y_mil)),
                ("XSIZE", _mil(pad.size_x_mil)),
                ("YSIZE", _mil(pad.size_y_mil)),
                ("HOLESIZE", _mil(pad.hole_mil)),
                ("SHAPE", pad.shape),
                ("PLATED", "TRUE" if pad.hole_mil > 0 else "FALSE"),
            ]
            if pad.net in net_id_map:
                pairs.append(("NET", net_id_map[pad.net]))
            lines.append(_rec(pairs))

    # Copper tracks
    for trk in spec.tracks:
        pairs = [
            ("RECORD", "Track"),
            ("LAYER", trk.layer),
            ("X1", _mil(trk.x1_mil)),
            ("Y1", _mil(trk.y1_mil)),
            ("X2", _mil(trk.x2_mil)),
            ("Y2", _mil(trk.y2_mil)),
            ("WIDTH", _mil(trk.width_mil)),
        ]
        if trk.net in net_id_map:
            pairs.append(("NET", net_id_map[trk.net]))
        lines.append(_rec(pairs))

    # Vias
    for via in spec.vias:
        pairs = [
            ("RECORD", "Via"),
            ("LAYER", "MULTILAYER"),
            ("X", _mil(via.x_mil)),
            ("Y", _mil(via.y_mil)),
            ("DIAMETER", _mil(via.diameter_mil)),
            ("HOLESIZE", _mil(via.hole_mil)),
            ("STARTLAYER", "TOP"),
            ("ENDLAYER", "BOTTOM"),
        ]
        if via.net in net_id_map:
            pairs.append(("NET", net_id_map[via.net]))
        lines.append(_rec(pairs))

    return "\n".join(lines) + "\n"


_RECORD_BYTES_RE = re.compile(rb"\|RECORD=[A-Za-z]+[^\x00\r\n]*")


def _parse_mil_value(raw: str | None) -> float | None:
    if not raw:
        return None
    s = raw.strip().lower()
    try:
        if s.endswith("mil"):
            return float(s[:-3])
        if s.endswith("mm"):
            return mm_to_mil(float(s[:-2]))
        return float(s)
    except ValueError:
        return None


def parse_pcb_records(data: bytes | str) -> dict[str, Any]:
    """Extract structured |RECORD=...| data from Protel ASCII PCB or Binary PCB 4.0 files."""
    if isinstance(data, str):
        raw_lines = [ln.strip() for ln in data.splitlines() if "|RECORD=" in ln]
        is_binary = False
    else:
        is_binary = b"PCB 4.0 Binary File" in data[:64] or b"PCB 3.0 Binary File" in data[:64]
        raw_lines = [m.group(0).decode("latin1", errors="replace") for m in _RECORD_BYTES_RE.finditer(data)]

    counts: dict[str, int] = {}
    board: dict[str, str] = {}
    nets: list[str] = []
    components: list[dict[str, Any]] = []
    pads: list[dict[str, Any]] = []
    tracks: list[dict[str, Any]] = []
    vias: list[dict[str, Any]] = []

    for ln in raw_lines:
        kv: dict[str, str] = {}
        for tok in ln.split("|"):
            if "=" in tok:
                k, v = tok.split("=", 1)
                kv[k.strip().upper()] = v.strip()
        rtype = kv.get("RECORD", "")
        if not rtype:
            continue
        counts[rtype] = counts.get(rtype, 0) + 1
        if rtype == "Board":
            board.update(kv)
        elif rtype == "Net" and kv.get("NAME"):
            nets.append(kv["NAME"])
        elif rtype == "Component":
            components.append(
                {
                    "designator": kv.get("SOURCEDESIGNATOR", kv.get("NAME", "")),
                    "footprint": kv.get("PATTERN", ""),
                    "layer": kv.get("LAYER", "TOP"),
                    "x_mil": _parse_mil_value(kv.get("X")),
                    "y_mil": _parse_mil_value(kv.get("Y")),
                }
            )
        elif rtype == "Pad":
            pads.append(
                {
                    "name": kv.get("NAME", ""),
                    "layer": kv.get("LAYER", ""),
                    "x_mil": _parse_mil_value(kv.get("X")),
                    "y_mil": _parse_mil_value(kv.get("Y")),
                    "hole_mil": _parse_mil_value(kv.get("HOLESIZE")),
                }
            )
        elif rtype == "Track":
            tracks.append(
                {
                    "layer": kv.get("LAYER", ""),
                    "x1_mil": _parse_mil_value(kv.get("X1")),
                    "y1_mil": _parse_mil_value(kv.get("Y1")),
                    "x2_mil": _parse_mil_value(kv.get("X2")),
                    "y2_mil": _parse_mil_value(kv.get("Y2")),
                    "width_mil": _parse_mil_value(kv.get("WIDTH")),
                }
            )
        elif rtype == "Via":
            vias.append(
                {
                    "x_mil": _parse_mil_value(kv.get("X")),
                    "y_mil": _parse_mil_value(kv.get("Y")),
                    "diameter_mil": _parse_mil_value(kv.get("DIAMETER")),
                    "hole_mil": _parse_mil_value(kv.get("HOLESIZE")),
                }
            )

    return {
        "is_binary": is_binary,
        "record_counts": counts,
        "board_bounds_mil": {
            "x": _parse_mil_value(board.get("SHEETX")),
            "y": _parse_mil_value(board.get("SHEETY")),
            "width": _parse_mil_value(board.get("SHEETWIDTH")),
            "height": _parse_mil_value(board.get("SHEETHEIGHT")),
        },
        "nets": nets,
        "components": components,
        "pads": pads,
        "tracks": tracks,
        "vias": vias,
    }


def check_pcb_basic_drc(
    parsed_pcb: dict[str, Any],
    min_track_width_mil: float = 6.0,
    min_via_hole_mil: float = 10.0,
    min_annular_ring_mil: float = 4.0,
) -> dict[str, Any]:
    """Run headless basic manufacturability & DRC checks on parsed PCB records."""
    violations: list[dict[str, Any]] = []
    bounds = parsed_pcb.get("board_bounds_mil", {})
    bx, by, bw, bh = bounds.get("x"), bounds.get("y"), bounds.get("width"), bounds.get("height")
    has_bounds = all(v is not None for v in (bx, by, bw, bh))

    # 1. Duplicate designators, component bounds & courtyard overlaps
    from .profiles import estimate_footprint_size_mil

    seen_des: set[str] = set()
    comp_boxes: list[tuple[str, str, tuple[float, float, float, float]]] = []
    for idx, comp in enumerate(parsed_pcb.get("components", [])):
        des = comp.get("designator", "") or f"COMP_{idx}"
        if comp.get("designator"):
            if des in seen_des:
                violations.append(
                    {"rule": "DUPLICATE_DESIGNATOR", "severity": "error", "message": f"PCB 器件位号重复: {des}"}
                )
            seen_des.add(des)

        cx, cy = comp.get("x_mil"), comp.get("y_mil")
        if cx is not None and cy is not None:
            if has_bounds and not (bx <= cx <= bx + bw and by <= cy <= by + bh):
                violations.append(
                    {
                        "rule": "COMPONENT_OUT_OF_BOARD_BOUNDS",
                        "severity": "warning",
                        "designator": des,
                        "x_mil": cx,
                        "y_mil": cy,
                        "message": f"器件 {des} ({cx}, {cy}) 超出板框范围",
                    }
                )
            fp_w, fp_h = estimate_footprint_size_mil(comp.get("footprint", ""))
            layer = (comp.get("layer") or "TOP").upper()
            box = (cx - fp_w / 2.0, cy - fp_h / 2.0, cx + fp_w / 2.0, cy + fp_h / 2.0)
            for other_des, other_layer, other_box in comp_boxes:
                if other_layer == layer and not (
                    box[2] <= other_box[0]
                    or box[0] >= other_box[2]
                    or box[3] <= other_box[1]
                    or box[1] >= other_box[3]
                ):
                    violations.append(
                        {
                            "rule": "COMPONENT_OVERLAP",
                            "severity": "warning",
                            "designators": [other_des, des],
                            "layer": layer,
                            "message": f"器件 {other_des} 与 {des} ({layer}) 封装区域存在重叠",
                        }
                    )
            comp_boxes.append((des, layer, box))

    # 2. Track width & bounds
    for idx, trk in enumerate(parsed_pcb.get("tracks", [])):
        layer = (trk.get("layer") or "").upper()
        if layer == "KEEPOUT":
            continue
        w = trk.get("width_mil")
        if w is not None and w < min_track_width_mil:
            violations.append(
                {
                    "rule": "MIN_TRACK_WIDTH",
                    "severity": "error",
                    "track_index": idx,
                    "width_mil": w,
                    "message": f"走线 #{idx} 线宽 {w} mil 小于最小允许值 {min_track_width_mil} mil",
                }
            )
        if has_bounds:
            for px, py in ((trk.get("x1_mil"), trk.get("y1_mil")), (trk.get("x2_mil"), trk.get("y2_mil"))):
                if px is not None and py is not None:
                    if not (bx <= px <= bx + bw and by <= py <= by + bh):
                        violations.append(
                            {
                                "rule": "OUT_OF_BOARD_BOUNDS",
                                "severity": "warning",
                                "track_index": idx,
                                "message": f"走线 #{idx} 端点 ({px}, {py}) 超出板框范围",
                            }
                        )

    # 3. Via hole & annular ring
    for idx, via in enumerate(parsed_pcb.get("vias", [])):
        hole = via.get("hole_mil")
        diam = via.get("diameter_mil")
        if hole is not None and hole < min_via_hole_mil:
            violations.append(
                {
                    "rule": "MIN_VIA_HOLE",
                    "severity": "error",
                    "via_index": idx,
                    "message": f"过孔 #{idx} 孔径 {hole} mil 小于 {min_via_hole_mil} mil",
                }
            )
        if hole is not None and diam is not None:
            ring = (diam - hole) / 2.0
            if ring < min_annular_ring_mil:
                violations.append(
                    {
                        "rule": "MIN_ANNULAR_RING",
                        "severity": "error",
                        "via_index": idx,
                        "annular_ring_mil": round(ring, 2),
                        "message": f"过孔 #{idx} 焊环 {ring:.2f} mil 小于 {min_annular_ring_mil} mil",
                    }
                )

    errors = [v for v in violations if v["severity"] == "error"]
    warnings = [v for v in violations if v["severity"] == "warning"]
    return {
        "ok": len(errors) == 0,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "violations": violations,
    }
