"""Schematic/PCB Auto-Tidy and Schematic-Guided PCB Placement Engine for Protel 99 SE."""

from __future__ import annotations

import math
import re
from typing import Any

from .netlist import parse_protel_netlist
from .pcb_ascii import (
    PcbBoardSpec,
    PcbComponent,
    PcbPad,
    build_pcb_ascii,
    check_pcb_basic_drc,
    parse_pcb_records,
)
from .profiles import estimate_footprint_size_mil, load_profile
from .sch_ascii import parse_sch_ascii

_POWER_NET_RE = re.compile(r"^(GND|AGND|DGND|PGND|VSS|VCC|VDD|VEE|VBAT|VBUS|\+?3V3|\+?5V|\+?12V|\+?24V|3\.3V)$", re.I)


def _snap(val: float, grid: float) -> float:
    if grid <= 0:
        return val
    return round(val / grid) * grid


def _snap_int(val: float, grid: int) -> int:
    if grid <= 0:
        return int(round(val))
    return int(round(val / grid) * grid)


def _prefix_of(designator: str) -> str:
    m = re.match(r"^([A-Za-z]+)", (designator or "").strip())
    return m.group(1).upper() if m else "X"


def _boxes_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    return not (a[2] <= b[0] or a[0] >= b[2] or a[3] <= b[1] or a[1] >= b[3])


def _find_non_overlapping_spot(
    target_x: float,
    target_y: float,
    half_w: float,
    half_h: float,
    placed_boxes: list[tuple[float, float, float, float]],
    bounds: tuple[float, float, float, float] | None,
    grid: float,
) -> tuple[float, float, bool]:
    """Find the closest grid-aligned position to (target_x, target_y) without overlapping placed_boxes."""
    step = max(grid, 10.0)
    cx0 = _snap(target_x, step)
    cy0 = _snap(target_y, step)

    def clamp(x: float, y: float) -> tuple[float, float]:
        if bounds is None:
            return x, y
        min_x, min_y, max_x, max_y = bounds
        x = max(min_x + half_w, min(max_x - half_w, x))
        y = max(min_y + half_h, min(max_y - half_h, y))
        return _snap(x, step), _snap(y, step)

    cx0, cy0 = clamp(cx0, cy0)
    cand0 = (cx0 - half_w, cy0 - half_h, cx0 + half_w, cy0 + half_h)
    if not any(_boxes_overlap(cand0, b) for b in placed_boxes):
        return cx0, cy0, False

    # Expanding ring search around target
    for ring in range(1, 60):
        for dx_i in range(-ring, ring + 1):
            for dy_i in range(-ring, ring + 1):
                if abs(dx_i) != ring and abs(dy_i) != ring:
                    continue
                tx, ty = clamp(cx0 + dx_i * step, cy0 + dy_i * step)
                box = (tx - half_w, ty - half_h, tx + half_w, ty + half_h)
                if not any(_boxes_overlap(box, b) for b in placed_boxes):
                    return tx, ty, True

    return cx0, cy0, True


# ===========================================================================
# 1. Schematic Auto-Tidy (ASCII .SCH)
# ===========================================================================


def _parse_line_pairs(line: str) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for tok in line.strip().split("|"):
        if "=" in tok:
            k, v = tok.split("=", 1)
            pairs.append((k.strip(), v.strip()))
    return pairs


def _format_line_pairs(pairs: list[tuple[str, str]]) -> str:
    return "|" + "|".join(f"{k}={v}" for k, v in pairs)


def _get_kv(pairs: list[tuple[str, str]], key: str, default: str = "") -> str:
    ku = key.upper()
    for k, v in pairs:
        if k.upper() == ku:
            return v
    return default


def _set_kv(pairs: list[tuple[str, str]], key: str, value: Any) -> list[tuple[str, str]]:
    ku = key.upper()
    found = False
    out: list[tuple[str, str]] = []
    for k, v in pairs:
        if k.upper() == ku:
            out.append((k, str(value)))
            found = True
        else:
            out.append((k, v))
    if not found:
        out.append((key, str(value)))
    return out


def tidy_sch_ascii(
    sch_text: str,
    profile_name: str = "tht_standard",
    mode: str = "preserve_relative",
) -> dict[str, Any]:
    """Tidy a Protel 99 SE ASCII .SCH file: snap to grid, resolve component overlaps, align labels.

    Args:
        sch_text: Raw Protel 99 SE ASCII .SCH text.
        profile_name: Design profile name or JSON path.
        mode:
            - "preserve_relative": Keep rough relative positions, snap to grid, push apart overlaps,
              and normalize Designator/Comment positions.
            - "regroup_modules": Re-arrange scattered components into clean functional columns
              (Connectors/Power -> ICs/Crystals -> Resistors/Diodes -> Capacitors).
    """
    profile = load_profile(profile_name)
    sch_cfg = profile.get("schematic", {})
    grid = int(sch_cfg.get("grid", 10))
    spacing_x = int(sch_cfg.get("component_spacing_x", 140))
    spacing_y = int(sch_cfg.get("component_spacing_y", 110))
    margin_x = int(sch_cfg.get("margin_x", 120))
    margin_y = int(sch_cfg.get("margin_y", 120))

    if "\x00" in sch_text or "Schematic Capture Binary File" in sch_text[:120]:
        raise ValueError(
            "检测到 Binary .SCH 二进制文件，当前自动整理仅支持 ASCII .SCH；"
            "请先在 Protel 99 SE 中将原理图另存为 ASCII 格式后再整理，避免丢失图形。"
        )

    raw_lines = [ln for ln in sch_text.replace("\r\n", "\n").replace("\r", "\n").split("\n") if ln.strip()]
    if not raw_lines:
        raise ValueError("Empty schematic text")

    header = raw_lines[0]
    records: list[list[tuple[str, str]]] = [_parse_line_pairs(ln) for ln in raw_lines[1:]]

    # Identify components and their owned child record indices.
    # Real Protel 99 SE ASCII .SCH often writes INDEXINSHEET=-1 on all RECORD=1 items
    # while child records reference the 0-based record index via OWNERINDEX.
    comp_records: dict[int, int] = {}  # owner_key -> record list index
    comp_designators: dict[int, str] = {}
    children_by_owner: dict[int, list[int]] = {}

    for idx, pairs in enumerate(records):
        rtype = _get_kv(pairs, "RECORD")
        if rtype == "1":
            idx_in_sheet_str = _get_kv(pairs, "INDEXINSHEET")
            if idx_in_sheet_str and idx_in_sheet_str not in ("-1", "") and int(idx_in_sheet_str) not in comp_records:
                key = int(idx_in_sheet_str)
            else:
                key = idx
            comp_records[key] = idx
            children_by_owner.setdefault(key, [])
        else:
            owner_str = _get_kv(pairs, "OWNERINDEX")
            if owner_str:
                owner = int(owner_str)
                children_by_owner.setdefault(owner, []).append(idx)
                if rtype == "34":
                    comp_designators[owner] = _get_kv(pairs, "TEXT")

    placed_boxes: list[tuple[float, float, float, float]] = []
    half_w, half_h = spacing_x / 2.0 - 5.0, spacing_y / 2.0 - 5.0
    deltas: dict[int, tuple[int, int]] = {}
    overlaps_resolved = 0
    grid_snapped = 0

    if mode == "regroup_modules":
        # Group into 4 clean functional columns: Connectors -> ICs/Crystals -> R/D/Q -> Capacitors
        buckets: dict[int, list[int]] = {0: [], 1: [], 2: [], 3: []}
        for owner in sorted(comp_records.keys(), key=lambda k: comp_designators.get(k, f"Z{k}")):
            p = _prefix_of(comp_designators.get(owner, ""))
            if p in ("J", "P", "CON", "CN", "JP"):
                buckets[0].append(owner)
            elif p in ("U", "IC", "Y", "X", "XTAL", "T", "K"):
                buckets[1].append(owner)
            elif p in ("C", "CP", "CE"):
                buckets[3].append(owner)
            else:
                buckets[2].append(owner)

        col_x = margin_x
        for col_idx in (0, 1, 2, 3):
            owners = buckets[col_idx]
            if not owners:
                continue
            for row_idx, owner in enumerate(owners):
                rec_idx = comp_records[owner]
                ox = int(float(_get_kv(records[rec_idx], "LOCATION.X", "0")))
                oy = int(float(_get_kv(records[rec_idx], "LOCATION.Y", "0")))
                nx = _snap_int(col_x, grid)
                ny = _snap_int(margin_y + row_idx * spacing_y, grid)
                deltas[owner] = (nx - ox, ny - oy)
                placed_boxes.append((nx - half_w, ny - half_h, nx + half_w, ny + half_h))
                if nx != ox or ny != oy:
                    grid_snapped += 1
            col_x += spacing_x + 40
    else:
        # preserve_relative: snap to grid and push apart colliding boxes
        for owner in sorted(comp_records.keys()):
            rec_idx = comp_records[owner]
            ox = int(float(_get_kv(records[rec_idx], "LOCATION.X", "0")))
            oy = int(float(_get_kv(records[rec_idx], "LOCATION.Y", "0")))
            nx_f, ny_f, pushed = _find_non_overlapping_spot(
                max(margin_x, ox),
                max(margin_y, oy),
                half_w,
                half_h,
                placed_boxes,
                bounds=(margin_x - half_w, margin_y - half_h, 2400.0, 1600.0),
                grid=float(grid),
            )
            nx, ny = _snap_int(nx_f, grid), _snap_int(ny_f, grid)
            placed_boxes.append((nx - half_w, ny - half_h, nx + half_w, ny + half_h))
            deltas[owner] = (nx - ox, ny - oy)
            if pushed:
                overlaps_resolved += 1
            if nx != ox or ny != oy:
                grid_snapped += 1

    # Apply deltas to component + all owned child primitives, and tidy Designator/Comment positions
    for owner, (dx, dy) in deltas.items():
        rec_idx = comp_records[owner]
        comp_x = int(float(_get_kv(records[rec_idx], "LOCATION.X", "0"))) + dx
        comp_y = int(float(_get_kv(records[rec_idx], "LOCATION.Y", "0"))) + dy
        records[rec_idx] = _set_kv(records[rec_idx], "LOCATION.X", comp_x)
        records[rec_idx] = _set_kv(records[rec_idx], "LOCATION.Y", comp_y)

        for c_idx in children_by_owner.get(owner, []):
            pairs = records[c_idx]
            rtype = _get_kv(pairs, "RECORD")
            if rtype == "34":  # Designator -> tidy cleanly above component
                pairs = _set_kv(pairs, "LOCATION.X", comp_x - 20)
                pairs = _set_kv(pairs, "LOCATION.Y", comp_y + 20)
            elif rtype == "41":  # Comment / Footprint -> tidy cleanly below component
                pname = _get_kv(pairs, "NAME").lower()
                if pname == "comment":
                    pairs = _set_kv(pairs, "LOCATION.X", comp_x - 20)
                    pairs = _set_kv(pairs, "LOCATION.Y", comp_y - 30)
                elif pname == "footprint":
                    pairs = _set_kv(pairs, "LOCATION.X", comp_x - 20)
                    pairs = _set_kv(pairs, "LOCATION.Y", comp_y - 42)
                else:
                    if _get_kv(pairs, "LOCATION.X"):
                        pairs = _set_kv(pairs, "LOCATION.X", int(float(_get_kv(pairs, "LOCATION.X"))) + dx)
                    if _get_kv(pairs, "LOCATION.Y"):
                        pairs = _set_kv(pairs, "LOCATION.Y", int(float(_get_kv(pairs, "LOCATION.Y"))) + dy)
            else:
                # Shift all coordinate keys including LOCATION.X/Y, CORNER.X/Y,
                # and multi-vertex X1/Y1/X2/Y2... (Polyline/Polygon/Bezier/Line).
                new_pairs: list[tuple[str, str]] = []
                for k, v in pairs:
                    ku = k.upper()
                    if ku in ("LOCATION.X", "CORNER.X") or re.fullmatch(r"X\d+", ku):
                        try:
                            new_pairs.append((k, str(int(float(v)) + dx)))
                        except ValueError:
                            new_pairs.append((k, v))
                    elif ku in ("LOCATION.Y", "CORNER.Y") or re.fullmatch(r"Y\d+", ku):
                        try:
                            new_pairs.append((k, str(int(float(v)) + dy)))
                        except ValueError:
                            new_pairs.append((k, v))
                    else:
                        new_pairs.append((k, v))
                pairs = new_pairs
            records[c_idx] = pairs

    # Snap standalone wires, net labels, power ports to grid
    for idx, pairs in enumerate(records):
        rtype = _get_kv(pairs, "RECORD")
        if rtype == "27":  # Wire
            for k in ("X1", "Y1", "X2", "Y2"):
                v = _get_kv(pairs, k)
                if v:
                    pairs = _set_kv(pairs, k, _snap_int(float(v), grid))
            records[idx] = pairs
        elif rtype in ("25", "17"):  # NetLabel, PowerPort
            for k in ("LOCATION.X", "LOCATION.Y"):
                v = _get_kv(pairs, k)
                if v:
                    pairs = _set_kv(pairs, k, _snap_int(float(v), grid))
            records[idx] = pairs

    out_text = "\n".join([header] + [_format_line_pairs(r) for r in records]) + "\n"
    return {
        "mode": mode,
        "profile": profile.get("name", profile_name),
        "grid": grid,
        "component_count": len(comp_records),
        "components_adjusted": grid_snapped,
        "overlaps_resolved": overlaps_resolved,
        "text": out_text,
    }


# ===========================================================================
# 2. PCB Auto-Tidy (ASCII .PCB)
# ===========================================================================


def _parse_mil(val: str) -> float:
    s = (val or "0").strip().lower()
    if s.endswith("mil"):
        return float(s[:-3])
    if s.endswith("mm"):
        return float(s[:-2]) * 39.37007874
    return float(s)


def _fmt_mil(val: float) -> str:
    return f"{val:.2f}mil"


def tidy_pcb_ascii(pcb_text: str, profile_name: str = "tht_standard") -> dict[str, Any]:
    """Tidy an ASCII .PCB file: pull out-of-bounds parts inside, push apart overlaps, snap grid, align silkscreen."""
    profile = load_profile(profile_name)
    pcb_cfg = profile.get("pcb", {})
    grid = float(pcb_cfg.get("placement_grid_mil", 50.0))
    margin = float(pcb_cfg.get("edge_margin_mil", 150.0))
    gap = float(pcb_cfg.get("courtyard_gap_mil", 60.0))

    if "\x00" in pcb_text or "PCB 4.0 Binary File" in pcb_text[:120] or "PCB 3.0 Binary File" in pcb_text[:120]:
        raise ValueError(
            "检测到 Binary PCB 二进制文件，当前自动整理仅支持 ASCII .PCB；"
            "请先在 Protel 99 SE 中另存为 PCB 4.0 ASCII (.PCB) 后再整理，避免丢失二进制图形。"
        )

    raw_lines = [ln for ln in pcb_text.replace("\r\n", "\n").replace("\r", "\n").split("\n") if "|RECORD=" in ln]
    if not raw_lines:
        raise ValueError("No |RECORD=...| lines found in PCB ASCII text")

    records = [_parse_line_pairs(ln) for ln in raw_lines]
    board_x, board_y, board_w, board_h = 1000.0, 1000.0, 2400.0, 1600.0
    for pairs in records:
        if _get_kv(pairs, "RECORD") == "Board":
            if _get_kv(pairs, "SHEETX"):
                board_x = _parse_mil(_get_kv(pairs, "SHEETX"))
            if _get_kv(pairs, "SHEETY"):
                board_y = _parse_mil(_get_kv(pairs, "SHEETY"))
            if _get_kv(pairs, "SHEETWIDTH"):
                board_w = _parse_mil(_get_kv(pairs, "SHEETWIDTH"))
            if _get_kv(pairs, "SHEETHEIGHT"):
                board_h = _parse_mil(_get_kv(pairs, "SHEETHEIGHT"))
            break

    bounds = (board_x + margin, board_y + margin, board_x + board_w - margin, board_y + board_h - margin)
    placed_boxes: list[tuple[float, float, float, float]] = []
    comp_deltas: dict[str, tuple[float, float, float, float]] = {}  # comp_id -> (dx, dy, new_x, new_y)
    overlaps_resolved = 0
    moved_count = 0
    comp_seq = 0

    for idx, pairs in enumerate(records):
        if _get_kv(pairs, "RECORD") != "Component":
            continue
        # Protel 99 SE ASCII .PCB references components by ID, INDEXFORSAVE, or 0-based component sequence.
        cid = _get_kv(pairs, "ID") or _get_kv(pairs, "INDEXFORSAVE") or str(comp_seq)
        comp_seq += 1
        ox = _parse_mil(_get_kv(pairs, "X", "1000mil"))
        oy = _parse_mil(_get_kv(pairs, "Y", "1000mil"))
        fp = _get_kv(pairs, "PATTERN", "")
        fw, fh = estimate_footprint_size_mil(fp)
        hw, hh = (fw + gap) / 2.0, (fh + gap) / 2.0

        nx, ny, pushed = _find_non_overlapping_spot(ox, oy, hw, hh, placed_boxes, bounds, grid)
        placed_boxes.append((nx - hw, ny - hh, nx + hw, ny + hh))
        dx, dy = nx - ox, ny - oy
        comp_deltas[cid] = (dx, dy, nx, ny)
        if pushed:
            overlaps_resolved += 1
        if abs(dx) > 1e-3 or abs(dy) > 1e-3:
            moved_count += 1
            pairs = _set_kv(pairs, "X", _fmt_mil(nx))
            pairs = _set_kv(pairs, "Y", _fmt_mil(ny))
            records[idx] = pairs

    # Shift ALL primitives belonging to moved components (Pad, Track, Arc, Fill, Via, Text)
    for idx, pairs in enumerate(records):
        rtype = _get_kv(pairs, "RECORD")
        cid = _get_kv(pairs, "COMPONENT")
        if cid not in comp_deltas:
            continue
        dx, dy, nx, ny = comp_deltas[cid]
        if rtype in ("Pad", "Via"):
            px = _parse_mil(_get_kv(pairs, "X", "0mil")) + dx
            py = _parse_mil(_get_kv(pairs, "Y", "0mil")) + dy
            pairs = _set_kv(pairs, "X", _fmt_mil(px))
            pairs = _set_kv(pairs, "Y", _fmt_mil(py))
            records[idx] = pairs
        elif rtype in ("Track", "Fill"):
            for xk, yk in (("X1", "Y1"), ("X2", "Y2")):
                if _get_kv(pairs, xk):
                    pairs = _set_kv(pairs, xk, _fmt_mil(_parse_mil(_get_kv(pairs, xk)) + dx))
                if _get_kv(pairs, yk):
                    pairs = _set_kv(pairs, yk, _fmt_mil(_parse_mil(_get_kv(pairs, yk)) + dy))
            records[idx] = pairs
        elif rtype == "Arc":
            for xk, yk in (("LOCATION.X", "LOCATION.Y"), ("X", "Y")):
                if _get_kv(pairs, xk):
                    pairs = _set_kv(pairs, xk, _fmt_mil(_parse_mil(_get_kv(pairs, xk)) + dx))
                if _get_kv(pairs, yk):
                    pairs = _set_kv(pairs, yk, _fmt_mil(_parse_mil(_get_kv(pairs, yk)) + dy))
            records[idx] = pairs
        elif rtype == "Text":
            if _get_kv(pairs, "DESIGNATOR").upper() == "TRUE":
                pairs = _set_kv(pairs, "X", _fmt_mil(nx))
                pairs = _set_kv(pairs, "Y", _fmt_mil(ny + 80.0))
            elif _get_kv(pairs, "COMMENT").upper() == "TRUE":
                pairs = _set_kv(pairs, "X", _fmt_mil(nx))
                pairs = _set_kv(pairs, "Y", _fmt_mil(ny - 80.0))
            else:
                tx = _parse_mil(_get_kv(pairs, "X", "0mil")) + dx
                ty = _parse_mil(_get_kv(pairs, "Y", "0mil")) + dy
                pairs = _set_kv(pairs, "X", _fmt_mil(tx))
                pairs = _set_kv(pairs, "Y", _fmt_mil(ty))
            records[idx] = pairs

    out_text = "\n".join(_format_line_pairs(r) for r in records) + "\n"
    drc = check_pcb_basic_drc(
        parse_pcb_records(out_text),
        min_track_width_mil=float(pcb_cfg.get("min_track_width_mil", 6.0)),
        min_via_hole_mil=float(pcb_cfg.get("min_via_hole_mil", 10.0)),
        min_annular_ring_mil=float(pcb_cfg.get("min_annular_ring_mil", 4.0)),
    )
    return {
        "profile": profile.get("name", profile_name),
        "component_count": len(comp_deltas),
        "components_moved": moved_count,
        "overlaps_resolved": overlaps_resolved,
        "drc": drc,
        "text": out_text,
    }


# ===========================================================================
# 3. Schematic-Guided PCB Placement (SCH + optional NET -> pre-placed PCB)
# ===========================================================================


def _build_default_pads(
    footprint: str,
    cx: float,
    cy: float,
    pin_names: list[str],
    pin_net_map: dict[str, str],
) -> list[PcbPad]:
    """Generate clean standard pads for a footprint centered at (cx, cy)."""
    fp = (footprint or "").upper()
    names = pin_names if pin_names else ["1", "2"]
    is_smd = any(fp.startswith(k) for k in ("0402", "0603", "0805", "1206", "SOP", "SOIC", "SOT", "SOD", "SMA", "TAN", "SMD", "LQFP"))
    layer = "TOP" if is_smd else "MULTILAYER"
    hole = 0.0 if is_smd else 32.0

    # Two-pin axial / radial / SMD chip
    if len(names) == 2:
        pitch = 400.0 if "AXIAL0.4" in fp or "DIODE0.4" in fp else (200.0 if "RAD" in fp or "RB." in fp or "HDR" in fp else (80.0 if is_smd else 300.0))
        sz = (40.0, 45.0) if is_smd else (60.0, 60.0)
        return [
            PcbPad(names[0], cx - pitch / 2.0, cy, pin_net_map.get(names[0], ""), sz[0], sz[1], hole, layer, "RECTANGLE"),
            PcbPad(names[1], cx + pitch / 2.0, cy, pin_net_map.get(names[1], ""), sz[0], sz[1], hole, layer, "ROUND"),
        ]

    # Header / single row connector
    if fp.startswith("HDR1X") or len(names) == 3:
        pitch = 100.0 if not is_smd else 50.0
        start_x = cx - ((len(names) - 1) * pitch) / 2.0
        return [
            PcbPad(
                p,
                start_x + i * pitch,
                cy,
                pin_net_map.get(p, ""),
                55.0 if not is_smd else 35.0,
                55.0 if not is_smd else 45.0,
                hole,
                layer,
                "RECTANGLE" if i == 0 else "ROUND",
            )
            for i, p in enumerate(names)
        ]

    # Quad flat package (LQFP / QFN / LGA or >= 24 pins)
    if any(fp.startswith(k) for k in ("LQFP", "QFP", "QFN", "LGA")) or len(names) >= 24:
        per_side = max(1, math.ceil(len(names) / 4))
        pitch = 20.0 if len(names) >= 64 else (25.0 if len(names) >= 32 else 35.0)
        span = (per_side - 1) * pitch
        offset = span / 2.0 + 70.0
        pads: list[PcbPad] = []
        for idx, p in enumerate(names):
            side = idx // per_side
            pos_i = idx % per_side
            t = -span / 2.0 + pos_i * pitch
            if side == 0:  # Left edge top->bottom
                px, py, sx, sy = cx - offset, cy + span / 2.0 - pos_i * pitch, 45.0, 14.0
            elif side == 1:  # Bottom edge left->right
                px, py, sx, sy = cx + t, cy - offset, 14.0, 45.0
            elif side == 2:  # Right edge bottom->top
                px, py, sx, sy = cx + offset, cy - span / 2.0 + pos_i * pitch, 45.0, 14.0
            else:  # Top edge right->left
                px, py, sx, sy = cx + span / 2.0 - pos_i * pitch, cy + offset, 14.0, 45.0
            pads.append(PcbPad(p, px, py, pin_net_map.get(p, ""), sx, sy, 0.0, "TOP", "RECTANGLE"))
        return pads

    # Dual-in-line (DIP / SOP / SOIC)
    half = math.ceil(len(names) / 2)
    pitch = 50.0 if is_smd else 100.0
    row_span = 220.0 if is_smd else 300.0
    start_x = cx - ((half - 1) * pitch) / 2.0
    pads: list[PcbPad] = []
    for idx, p in enumerate(names):
        if idx < half:
            px, py = start_x + idx * pitch, cy - row_span / 2.0
        else:
            # Counter-clockwise IC pin numbering
            px, py = start_x + (len(names) - 1 - idx) * pitch, cy + row_span / 2.0
        pads.append(
            PcbPad(
                p,
                px,
                py,
                pin_net_map.get(p, ""),
                30.0 if is_smd else 58.0,
                60.0 if is_smd else 58.0,
                hole,
                layer,
                "RECTANGLE" if idx == 0 else "ROUND",
            )
        )
    return pads


def _compute_hpwl(
    positions: dict[str, tuple[float, float]],
    net_members: list[list[str]],
) -> float:
    """Compute total Half-Perimeter Wire Length (HPWL) in mil across signal nets."""
    total = 0.0
    for members in net_members:
        pts = [positions[m] for m in members if m in positions]
        if len(pts) < 2:
            continue
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        total += (max(xs) - min(xs)) + (max(ys) - min(ys))
    return total


def place_pcb_from_schematic(
    sch_text: str,
    netlist_text: str = "",
    profile_name: str = "tht_standard",
    board_width_mil: float | None = None,
    board_height_mil: float | None = None,
    filename: str = "preplaced.PCB",
    proximity_groups: list[dict[str, Any]] | None = None,
    optimize_hpwl: bool = True,
) -> dict[str, Any]:
    """Generate a pre-placed Protel 99 SE ASCII .PCB guided by schematic topology,
    netlist affinity, proximity constraints (decoupling caps / crystals near ICs), and HPWL optimization.
    """
    profile = load_profile(profile_name)
    pcb_cfg = profile.get("pcb", {})
    default_fps = profile.get("default_footprints", {})

    ox = float(pcb_cfg.get("origin_x_mil", 1000.0))
    oy = float(pcb_cfg.get("origin_y_mil", 1000.0))
    bw = float(board_width_mil or pcb_cfg.get("default_width_mil", 3000.0))
    bh = float(board_height_mil or pcb_cfg.get("default_height_mil", 2000.0))
    margin = float(pcb_cfg.get("edge_margin_mil", 150.0))
    grid = float(pcb_cfg.get("placement_grid_mil", 50.0))
    gap = float(pcb_cfg.get("courtyard_gap_mil", 60.0))
    snap_conn = bool(pcb_cfg.get("snap_connectors_to_edge", True))

    parsed_sch = parse_sch_ascii(sch_text)
    sch_comps = parsed_sch.get("components", [])
    if not sch_comps:
        raise ValueError("Schematic contains no components to place")

    # Build netlist affinity graph, signal net member lists (for HPWL), & pin-to-net lookup
    pin_nets: dict[str, dict[str, str]] = {}  # designator -> {pin: net}
    adjacency: dict[str, dict[str, int]] = {}  # des_a -> {des_b: weight}
    signal_net_members: list[list[str]] = []
    all_net_names: list[str] = []
    if netlist_text.strip():
        nl = parse_protel_netlist(netlist_text)
        for net in nl.nets:
            all_net_names.append(net.name)
            is_power = bool(_POWER_NET_RE.match(net.name.strip()))
            members: list[str] = []
            for node in net.nodes:
                if "-" in node:
                    des, pin = node.split("-", 1)
                    pin_nets.setdefault(des, {})[pin] = net.name
                    if des not in members:
                        members.append(des)
            # Signal nets carry strong attraction & drive HPWL optimization
            if not is_power and 2 <= len(members) <= 10:
                signal_net_members.append(members)
                for a in members:
                    for b in members:
                        if a != b:
                            adjacency.setdefault(a, {})[b] = adjacency.get(a, {}).get(b, 0) + 1

    # Step 1: Normalize schematic coordinates into PCB usable interior
    xs = [c["x"] for c in sch_comps]
    ys = [c["y"] for c in sch_comps]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    span_x = max(1.0, float(max_x - min_x))
    span_y = max(1.0, float(max_y - min_y))

    inner_x0, inner_y0 = ox + margin, oy + margin
    inner_w, inner_h = max(400.0, bw - 2 * margin), max(400.0, bh - 2 * margin)

    coords: dict[str, list[float]] = {}
    comp_meta: dict[str, dict[str, Any]] = {}
    for c in sch_comps:
        des = c["designator"] or f"U{c['index']}"
        ux = 0.5 if max_x == min_x else (c["x"] - min_x) / span_x
        uy = 0.5 if max_y == min_y else (c["y"] - min_y) / span_y
        tx = inner_x0 + ux * inner_w
        ty = inner_y0 + uy * inner_h
        fp = c.get("footprint") or default_fps.get(_prefix_of(des), "AXIAL0.4")
        coords[des] = [tx, ty]
        comp_meta[des] = {
            "designator": des,
            "footprint": fp,
            "comment": c.get("value", ""),
            "pins": [p["designator"] for p in c.get("pins", [])],
            "is_connector": _prefix_of(des) in ("J", "P", "CON", "CN", "JP"),
            "is_ic": _prefix_of(des) in ("U", "IC"),
            "prefix": _prefix_of(des),
        }

    # Build explicit + inferred satellite->anchor map (crystals & decoupling caps pulled to their anchor IC)
    satellite_anchor: dict[str, str] = {}
    for grp in proximity_groups or []:
        anchor = str(grp.get("anchor", "")).strip()
        if anchor in comp_meta:
            for sat in grp.get("satellites", []):
                s = str(sat).strip()
                if s in comp_meta and s != anchor:
                    satellite_anchor[s] = anchor
    # Auto-infer crystal (Y/X) -> connected IC anchor
    for des, meta in comp_meta.items():
        if des in satellite_anchor:
            continue
        if meta["prefix"] in ("Y", "X", "XTAL"):
            nbs = adjacency.get(des, {})
            ic_nbs = [(nb, w) for nb, w in nbs.items() if nb in comp_meta and comp_meta[nb]["is_ic"]]
            if ic_nbs:
                satellite_anchor[des] = max(ic_nbs, key=lambda x: x[1])[0]

    # Step 2: Gentle netlist-affinity attraction (3 iterations) so coupled passives pull toward their IC
    for _ in range(3):
        new_coords: dict[str, list[float]] = {}
        for des, (cx, cy) in coords.items():
            if comp_meta[des]["is_connector"]:
                new_coords[des] = [cx, cy]
                continue
            neighbors = adjacency.get(des, {})
            if not neighbors:
                new_coords[des] = [cx, cy]
                continue
            wsum = sum(neighbors.values())
            avg_x = sum(coords[nb][0] * w for nb, w in neighbors.items() if nb in coords) / wsum
            avg_y = sum(coords[nb][1] * w for nb, w in neighbors.items() if nb in coords) / wsum
            new_coords[des] = [cx * 0.65 + avg_x * 0.35, cy * 0.65 + avg_y * 0.35]
        coords = new_coords

    # Step 3: Snap connectors to nearest board edge if enabled
    if snap_conn:
        for des, meta in comp_meta.items():
            if not meta["is_connector"]:
                continue
            cx, cy = coords[des]
            d_left = abs(cx - inner_x0)
            d_right = abs((inner_x0 + inner_w) - cx)
            d_bottom = abs(cy - inner_y0)
            d_top = abs((inner_y0 + inner_h) - cy)
            m = min(d_left, d_right, d_bottom, d_top)
            if m == d_left:
                coords[des][0] = inner_x0
            elif m == d_right:
                coords[des][0] = inner_x0 + inner_w
            elif m == d_bottom:
                coords[des][1] = inner_y0
            else:
                coords[des][1] = inner_y0 + inner_h

    # Step 4: Place connectors & anchor ICs first, then satellites right next to their anchor, then rest
    order = sorted(
        comp_meta.keys(),
        key=lambda d: (
            0 if comp_meta[d]["is_connector"] else (1 if comp_meta[d]["is_ic"] else (2 if d in satellite_anchor else 3)),
            -(estimate_footprint_size_mil(comp_meta[d]["footprint"])[0] * estimate_footprint_size_mil(comp_meta[d]["footprint"])[1]),
            d,
        ),
    )

    bounds = (inner_x0, inner_y0, inner_x0 + inner_w, inner_y0 + inner_h)
    placed_boxes_map: dict[str, tuple[float, float, float, float]] = {}
    placed_pos: dict[str, tuple[float, float]] = {}
    half_sizes: dict[str, tuple[float, float]] = {}
    overlaps_resolved = 0

    for des in order:
        meta = comp_meta[des]
        fw, fh = estimate_footprint_size_mil(meta["footprint"])
        hw, hh = (fw + gap) / 2.0, (fh + gap) / 2.0
        half_sizes[des] = (hw, hh)
        tx, ty = coords[des]
        # Pull satellite tightly toward already-placed anchor IC
        if des in satellite_anchor and satellite_anchor[des] in placed_pos:
            ax, ay = placed_pos[satellite_anchor[des]]
            tx, ty = ax, ay
        nx, ny, pushed = _find_non_overlapping_spot(
            tx, ty, hw, hh, list(placed_boxes_map.values()), bounds, grid
        )
        placed_boxes_map[des] = (nx - hw, ny - hh, nx + hw, ny + hh)
        placed_pos[des] = (nx, ny)
        if pushed:
            overlaps_resolved += 1

    # Step 5: HPWL (Half-Perimeter Wire Length) local greedy optimization (non-connector shifts & swaps)
    hpwl_before = _compute_hpwl(placed_pos, signal_net_members)
    if optimize_hpwl and signal_net_members and len(placed_pos) >= 2:
        movable = [d for d in order if not comp_meta[d]["is_connector"]]
        for _pass in range(3):
            improved = False
            for des in movable:
                nbs = adjacency.get(des, {})
                if not nbs:
                    continue
                wsum = sum(nbs.values())
                target_x = sum(placed_pos[nb][0] * w for nb, w in nbs.items() if nb in placed_pos) / wsum
                target_y = sum(placed_pos[nb][1] * w for nb, w in nbs.items() if nb in placed_pos) / wsum
                if des in satellite_anchor and satellite_anchor[des] in placed_pos:
                    ax, ay = placed_pos[satellite_anchor[des]]
                    target_x = 0.5 * target_x + 0.5 * ax
                    target_y = 0.5 * target_y + 0.5 * ay
                hw, hh = half_sizes[des]
                others = [b for k, b in placed_boxes_map.items() if k != des]
                cand_x, cand_y, _ = _find_non_overlapping_spot(target_x, target_y, hw, hh, others, bounds, grid)
                old_pos = placed_pos[des]
                if abs(cand_x - old_pos[0]) < 1e-3 and abs(cand_y - old_pos[1]) < 1e-3:
                    continue
                cur_hpwl = _compute_hpwl(placed_pos, signal_net_members)
                placed_pos[des] = (cand_x, cand_y)
                new_hpwl = _compute_hpwl(placed_pos, signal_net_members)
                if new_hpwl + 1e-3 < cur_hpwl:
                    placed_boxes_map[des] = (cand_x - hw, cand_y - hh, cand_x + hw, cand_y + hh)
                    improved = True
                else:
                    placed_pos[des] = old_pos
            if not improved:
                break
    hpwl_after = _compute_hpwl(placed_pos, signal_net_members)
    hpwl_reduction = round(((hpwl_before - hpwl_after) / hpwl_before * 100.0), 1) if hpwl_before > 0 else 0.0

    pcb_components: list[PcbComponent] = []
    for des in order:
        meta = comp_meta[des]
        nx, ny = placed_pos[des]
        pads = _build_default_pads(meta["footprint"], nx, ny, meta["pins"], pin_nets.get(des, {}))
        pcb_components.append(
            PcbComponent(
                designator=des,
                footprint=meta["footprint"],
                comment=meta["comment"],
                x_mil=nx,
                y_mil=ny,
                layer="TOP",
                pads=pads,
            )
        )

    spec = PcbBoardSpec(
        filename=filename,
        origin_x_mil=ox,
        origin_y_mil=oy,
        width_mil=bw,
        height_mil=bh,
        nets=all_net_names,
        components=pcb_components,
    )
    pcb_text = build_pcb_ascii(spec)
    drc = check_pcb_basic_drc(
        parse_pcb_records(pcb_text),
        min_track_width_mil=float(pcb_cfg.get("min_track_width_mil", 6.0)),
        min_via_hole_mil=float(pcb_cfg.get("min_via_hole_mil", 10.0)),
        min_annular_ring_mil=float(pcb_cfg.get("min_annular_ring_mil", 4.0)),
    )
    return {
        "profile": profile.get("name", profile_name),
        "board_size_mil": {"width": bw, "height": bh, "origin_x": ox, "origin_y": oy},
        "component_count": len(pcb_components),
        "overlaps_resolved": overlaps_resolved,
        "proximity_bindings": satellite_anchor,
        "hpwl_before_mil": round(hpwl_before, 1),
        "hpwl_after_mil": round(hpwl_after, 1),
        "hpwl_reduction_pct": hpwl_reduction,
        "placements": [
            {"designator": c.designator, "footprint": c.footprint, "x_mil": c.x_mil, "y_mil": c.y_mil}
            for c in pcb_components
        ],
        "drc": drc,
        "text": pcb_text,
    }
