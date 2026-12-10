"""Pure-Python SVG (and optional PNG via Pillow) preview renderer for Protel 99 SE .SCH and .PCB files."""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any

from .pcb_ascii import parse_pcb_records
from .profiles import estimate_footprint_size_mil
from .sch_ascii import parse_sch_ascii


def _esc(text: str) -> str:
    return html.escape(str(text or ""), quote=True)


def render_sch_svg(sch_text: str, output_svg: str | Path, width_px: int = 1100, height_px: int = 760) -> dict[str, Any]:
    """Render an ASCII .SCH file into a clean vector SVG for visual layout inspection."""
    parsed = parse_sch_ascii(sch_text)
    comps = parsed.get("components", [])
    wires = parsed.get("wires", [])
    labels = parsed.get("net_labels", [])
    pwrs = parsed.get("power_ports", [])

    xs: list[float] = []
    ys: list[float] = []
    for c in comps:
        xs.extend([c["x"] - 50, c["x"] + 50])
        ys.extend([c["y"] - 50, c["y"] + 50])
    for w in wires:
        xs.extend([w["x1"], w["x2"]])
        ys.extend([w["y1"], w["y2"]])
    for lb in labels + pwrs:
        xs.append(lb["x"])
        ys.append(lb["y"])

    if not xs:
        xs, ys = [0, 500], [0, 400]
    min_x, max_x = min(xs) - 40, max(xs) + 40
    min_y, max_y = min(ys) - 40, max(ys) + 40
    span_x = max(100.0, max_x - min_x)
    span_y = max(100.0, max_y - min_y)

    pad = 40.0
    scale = min((width_px - 2 * pad) / span_x, (height_px - 2 * pad) / span_y)

    def sx(x: float) -> float:
        return pad + (x - min_x) * scale

    def sy(y: float) -> float:
        # Protel Y increases upward; SVG Y increases downward
        return height_px - pad - (y - min_y) * scale

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width_px}" height="{height_px}" viewBox="0 0 {width_px} {height_px}">',
        f'<rect width="100%" height="100%" fill="#FDFBF5"/>',
        f'<text x="16" y="24" font-family="Consolas,monospace" font-size="14" fill="#334155">Protel 99 SE Schematic Preview ({len(comps)} parts, {len(wires)} wires)</text>',
    ]

    # Wires
    for w in wires:
        parts.append(
            f'<line x1="{sx(w["x1"]):.1f}" y1="{sy(w["y1"]):.1f}" x2="{sx(w["x2"]):.1f}" y2="{sy(w["y2"]):.1f}" '
            f'stroke="#1D4ED8" stroke-width="2" stroke-linecap="round"/>'
        )

    # Components
    for c in comps:
        cx, cy = sx(c["x"]), sy(c["y"])
        bw, bh = 40 * scale, 30 * scale
        parts.append(
            f'<rect x="{cx - bw / 2:.1f}" y="{cy - bh / 2:.1f}" width="{bw:.1f}" height="{bh:.1f}" '
            f'fill="#FEF3C7" stroke="#991B1B" stroke-width="1.8" rx="3"/>'
        )
        for p in c.get("pins", []):
            px, py = sx(p["x"]), sy(p["y"])
            parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="3.2" fill="#DC2626"/>')
            parts.append(
                f'<text x="{px + 4:.1f}" y="{py - 4:.1f}" font-family="Consolas,monospace" font-size="10" fill="#7F1D1D">{_esc(p["designator"])}</text>'
            )
        parts.append(
            f'<text x="{cx:.1f}" y="{cy - bh / 2 - 6:.1f}" text-anchor="middle" font-family="Consolas,monospace" '
            f'font-size="12" font-weight="bold" fill="#0F172A">{_esc(c["designator"])}</text>'
        )
        val_txt = c.get("value") or c.get("footprint") or ""
        if val_txt:
            parts.append(
                f'<text x="{cx:.1f}" y="{cy + bh / 2 + 13:.1f}" text-anchor="middle" font-family="Consolas,monospace" '
                f'font-size="11" fill="#475569">{_esc(val_txt)}</text>'
            )

    # Net labels & Power ports
    for lb in labels:
        parts.append(
            f'<text x="{sx(lb["x"]):.1f}" y="{sy(lb["y"]) - 4:.1f}" font-family="Consolas,monospace" '
            f'font-size="11" font-weight="bold" fill="#047857">{_esc(lb["text"])}</text>'
        )
    for pw in pwrs:
        px, py = sx(pw["x"]), sy(pw["y"])
        parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="4" fill="#B91C1C"/>')
        parts.append(
            f'<text x="{px + 6:.1f}" y="{py + 4:.1f}" font-family="Consolas,monospace" '
            f'font-size="11" font-weight="bold" fill="#B91C1C">{_esc(pw["text"])}</text>'
        )

    parts.append("</svg>")
    dest = Path(output_svg)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text("\n".join(parts) + "\n", encoding="utf-8")
    return {"format": "svg", "kind": "schematic", "output_path": str(dest.resolve()), "components": len(comps)}


def render_pcb_svg(pcb_data: bytes | str, output_svg: str | Path, width_px: int = 1100, height_px: int = 760) -> dict[str, Any]:
    """Render an ASCII (or Binary 4.0 record-extracted) .PCB into a clean dark-theme SVG preview."""
    parsed = parse_pcb_records(pcb_data)
    bounds = parsed.get("board_bounds_mil", {})
    comps = parsed.get("components", [])
    pads = parsed.get("pads", [])
    tracks = parsed.get("tracks", [])
    vias = parsed.get("vias", [])

    xs: list[float] = []
    ys: list[float] = []
    bx, by, bw, bh = bounds.get("x"), bounds.get("y"), bounds.get("width"), bounds.get("height")
    if all(v is not None for v in (bx, by, bw, bh)):
        xs.extend([bx, bx + bw])
        ys.extend([by, by + bh])
    for c in comps:
        if c["x_mil"] is not None and c["y_mil"] is not None:
            xs.append(c["x_mil"])
            ys.append(c["y_mil"])
    for p in pads:
        if p["x_mil"] is not None and p["y_mil"] is not None:
            xs.append(p["x_mil"])
            ys.append(p["y_mil"])

    if not xs:
        xs, ys = [1000.0, 3000.0], [1000.0, 2500.0]
    min_x, max_x = min(xs) - 180.0, max(xs) + 180.0
    min_y, max_y = min(ys) - 180.0, max(ys) + 180.0
    span_x = max(200.0, max_x - min_x)
    span_y = max(200.0, max_y - min_y)

    pad_px = 45.0
    scale = min((width_px - 2 * pad_px) / span_x, (height_px - 2 * pad_px) / span_y)

    def sx(x: float) -> float:
        return pad_px + (x - min_x) * scale

    def sy(y: float) -> float:
        return height_px - pad_px - (y - min_y) * scale

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width_px}" height="{height_px}" viewBox="0 0 {width_px} {height_px}">',
        '<rect width="100%" height="100%" fill="#0B1220"/>',
        f'<text x="16" y="24" font-family="Consolas,monospace" font-size="14" fill="#E2E8F0">Protel 99 SE PCB Preview ({len(comps)} parts, {len(pads)} pads, {len(tracks)} tracks)</text>',
    ]

    # Board outline
    if all(v is not None for v in (bx, by, bw, bh)):
        parts.append(
            f'<rect x="{sx(bx):.1f}" y="{sy(by + bh):.1f}" width="{bw * scale:.1f}" height="{bh * scale:.1f}" '
            f'fill="#111C2E" stroke="#E879F9" stroke-width="2.2"/>'
        )

    # Tracks
    for t in tracks:
        if None in (t["x1_mil"], t["y1_mil"], t["x2_mil"], t["y2_mil"]):
            continue
        layer = (t.get("layer") or "").upper()
        color = "#E879F9" if layer == "KEEPOUT" else ("#EF4444" if layer == "TOP" else "#3B82F6")
        sw = max(1.5, (t.get("width_mil") or 10.0) * scale)
        parts.append(
            f'<line x1="{sx(t["x1_mil"]):.1f}" y1="{sy(t["y1_mil"]):.1f}" x2="{sx(t["x2_mil"]):.1f}" y2="{sy(t["y2_mil"]):.1f}" '
            f'stroke="{color}" stroke-width="{sw:.1f}" stroke-linecap="round"/>'
        )

    # Component courtyards + silkscreen designators
    for c in comps:
        if c["x_mil"] is None or c["y_mil"] is None:
            continue
        fw, fh = estimate_footprint_size_mil(c.get("footprint", ""))
        cx, cy = sx(c["x_mil"]), sy(c["y_mil"])
        rw, rh = fw * scale, fh * scale
        parts.append(
            f'<rect x="{cx - rw / 2:.1f}" y="{cy - rh / 2:.1f}" width="{rw:.1f}" height="{rh:.1f}" '
            f'fill="#1E293B" fill-opacity="0.55" stroke="#FACC15" stroke-width="1.4" rx="2"/>'
        )
        parts.append(
            f'<text x="{cx:.1f}" y="{cy - rh / 2 - 4:.1f}" text-anchor="middle" font-family="Consolas,monospace" '
            f'font-size="11" font-weight="bold" fill="#FEF08A">{_esc(c["designator"])}</text>'
        )
        if c.get("footprint"):
            parts.append(
                f'<text x="{cx:.1f}" y="{cy + 4:.1f}" text-anchor="middle" font-family="Consolas,monospace" '
                f'font-size="9" fill="#94A3B8">{_esc(c["footprint"])}</text>'
            )

    # Pads
    for p in pads:
        if p["x_mil"] is None or p["y_mil"] is None:
            continue
        px, py = sx(p["x_mil"]), sy(p["y_mil"])
        r = max(3.5, 28.0 * scale)
        color = "#D97706" if (p.get("layer") or "").upper() == "MULTILAYER" else "#F87171"
        parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="{r:.1f}" fill="{color}" stroke="#FDE68A" stroke-width="0.8"/>')
        if (p.get("hole_mil") or 0) > 0:
            parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="{max(1.5, r * 0.45):.1f}" fill="#0B1220"/>')

    # Vias
    for v in vias:
        if v["x_mil"] is None or v["y_mil"] is None:
            continue
        vx, vy = sx(v["x_mil"]), sy(v["y_mil"])
        r = max(3.0, ((v.get("diameter_mil") or 28.0) / 2.0) * scale)
        parts.append(f'<circle cx="{vx:.1f}" cy="{vy:.1f}" r="{r:.1f}" fill="#22C55E"/>')
        parts.append(f'<circle cx="{vx:.1f}" cy="{vy:.1f}" r="{max(1.2, r * 0.45):.1f}" fill="#0B1220"/>')

    parts.append("</svg>")
    dest = Path(output_svg)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text("\n".join(parts) + "\n", encoding="utf-8")
    return {"format": "svg", "kind": "pcb", "output_path": str(dest.resolve()), "components": len(comps)}
