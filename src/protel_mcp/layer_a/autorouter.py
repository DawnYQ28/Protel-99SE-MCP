"""Pure-Python 2-layer A* grid autorouter for Protel 99 SE ASCII .PCB files.

Features:
- Prim MST decomposition of multi-pad nets into shortest point-to-point connections
- 2-layer orthogonal-bias A* (TOP prefers horizontal, BOTTOM prefers vertical) with automatic via insertion
- Pad clearance inflation and inter-net collision avoidance (same-net sharing enabled for clean T-branches)
- Collinear segment merging and differentiated power vs. signal track widths
"""

from __future__ import annotations

import heapq
import math
import re
from typing import Any

from .pcb_ascii import check_pcb_basic_drc, parse_pcb_records
from .profiles import load_profile

_POWER_NET_RE = re.compile(r"^(GND|AGND|DGND|PGND|VSS|VCC|VDD|VEE|VBAT|VBUS|\+?3V3|\+?5V|\+?12V|\+?24V|3\.3V)$", re.I)


def _parse_kv(line: str) -> dict[str, str]:
    kv: dict[str, str] = {}
    for tok in line.strip().split("|"):
        if "=" in tok:
            k, v = tok.split("=", 1)
            kv[k.strip().upper()] = v.strip()
    return kv


def _parse_mil(raw: str | None, default: float = 0.0) -> float:
    if not raw:
        return default
    s = raw.strip().lower()
    if s.endswith("mil"):
        return float(s[:-3])
    if s.endswith("mm"):
        return float(s[:-2]) * 39.37007874
    return float(s)


def _rec(pairs: list[tuple[str, Any]]) -> str:
    return "|" + "|".join(f"{k}={v}" for k, v in pairs)


def _prim_mst_edges(points: list[tuple[int, int, str]]) -> list[tuple[tuple[int, int, str], tuple[int, int, str]]]:
    """Decompose a multi-pin net into minimum spanning tree point-to-point pairs."""
    n = len(points)
    if n < 2:
        return []
    in_tree = [False] * n
    in_tree[0] = True
    edges: list[tuple[tuple[int, int, str], tuple[int, int, str]]] = []
    for _ in range(n - 1):
        best_dist = 1e18
        best_u, best_v = -1, -1
        for u in range(n):
            if not in_tree[u]:
                continue
            for v in range(n):
                if in_tree[v]:
                    continue
                d = abs(points[u][0] - points[v][0]) + abs(points[u][1] - points[v][1])
                if d < best_dist:
                    best_dist = d
                    best_u, best_v = u, v
        if best_v < 0:
            break
        in_tree[best_v] = True
        edges.append((points[best_u], points[best_v]))
    return edges


def _allowed_layers(pad_layer: str) -> tuple[int, ...]:
    lu = (pad_layer or "MULTILAYER").upper()
    if lu == "TOP":
        return (0,)
    if lu == "BOTTOM":
        return (1,)
    return (0, 1)


def _astar_route(
    start: tuple[int, int, str],
    goal: tuple[int, int, str],
    net_id: int,
    cols: int,
    rows: int,
    occ: list[list[list[int]]],  # occ[layer][gy][gx] = -1 free, else net_id
    pad_clearance: list[list[list[set[int]]]],  # blocked by foreign pads
    via_cost: float = 8.0,
    max_expansions: int = 25000,
) -> list[tuple[int, int, int]] | None:
    """Find a collision-free 2-layer grid path from start to goal."""
    sx, sy, slayer = start
    gx, gy, glayer = goal
    goal_layers = set(_allowed_layers(glayer))

    def cell_free(x: int, y: int, layer: int) -> bool:
        if not (0 <= x < cols and 0 <= y < rows):
            return False
        if (x == sx and y == sy) or (x == gx and y == gy):
            return True
        owner = occ[layer][y][x]
        if owner != -1 and owner != net_id:
            return False
        blk = pad_clearance[layer][y][x]
        if blk and not (len(blk) == 1 and net_id in blk):
            return False
        return True

    def h(x: int, y: int) -> float:
        return float(abs(x - gx) + abs(y - gy))

    pq: list[tuple[float, float, int, int, int]] = []
    g_score: dict[tuple[int, int, int], float] = {}
    came_from: dict[tuple[int, int, int], tuple[int, int, int]] = {}

    for sl in _allowed_layers(slayer):
        state = (sx, sy, sl)
        g_score[state] = 0.0
        heapq.heappush(pq, (h(sx, sy), 0.0, sx, sy, sl))

    expansions = 0
    # 4-way orthogonal moves with layer preference (TOP=horizontal, BOTTOM=vertical)
    dirs = ((1, 0), (-1, 0), (0, 1), (0, -1))

    while pq and expansions < max_expansions:
        _f, g, x, y, layer = heapq.heappop(pq)
        if g > g_score.get((x, y, layer), 1e18) + 1e-6:
            continue
        if x == gx and y == gy and layer in goal_layers:
            path = [(x, y, layer)]
            cur = (x, y, layer)
            while cur in came_from:
                cur = came_from[cur]
                path.append(cur)
            path.reverse()
            return path
        expansions += 1

        # Planar moves
        for dx, dy in dirs:
            nx, ny = x + dx, y + dy
            if not cell_free(nx, ny, layer):
                continue
            # Slight preferred-direction bias: TOP prefers horizontal (dy==0), BOTTOM prefers vertical (dx==0)
            step_cost = 1.0 if ((layer == 0 and dy == 0) or (layer == 1 and dx == 0)) else 1.35
            if occ[layer][ny][nx] == net_id:
                step_cost *= 0.6  # encourage sharing existing same-net copper
            ng = g + step_cost
            nxt = (nx, ny, layer)
            if ng < g_score.get(nxt, 1e18):
                g_score[nxt] = ng
                came_from[nxt] = (x, y, layer)
                heapq.heappush(pq, (ng + h(nx, ny), ng, nx, ny, layer))

        # Via transition to other layer (disallowed directly on foreign pad clearance)
        other = 1 - layer
        if not (x == sx and y == sy) and not (x == gx and y == gy):
            if cell_free(x, y, other):
                ng = g + via_cost
                nxt = (x, y, other)
                if ng < g_score.get(nxt, 1e18):
                    g_score[nxt] = ng
                    came_from[nxt] = (x, y, layer)
                    heapq.heappush(pq, (ng + h(x, y), ng, x, y, other))

    return None


def autoroute_pcb_ascii(
    pcb_text: str,
    profile_name: str = "tht_standard",
    grid_mil: float = 25.0,
    signal_width_mil: float | None = None,
    power_width_mil: float | None = None,
    via_diameter_mil: float = 28.0,
    via_hole_mil: float | None = None,
    clear_existing_copper: bool = False,
) -> dict[str, Any]:
    """Run 2-layer A* autorouting on a Protel 99 SE ASCII .PCB file."""
    profile = load_profile(profile_name)
    pcb_cfg = profile.get("pcb", {})
    sig_w = float(signal_width_mil or max(8.0, float(pcb_cfg.get("min_track_width_mil", 10.0))))
    pwr_w = float(power_width_mil or max(sig_w, float(pcb_cfg.get("power_track_width_mil", 20.0))))
    v_hole = float(via_hole_mil or max(12.0, float(pcb_cfg.get("min_via_hole_mil", 14.0))))
    v_diam = max(via_diameter_mil, v_hole + 2.0 * float(pcb_cfg.get("min_annular_ring_mil", 5.0)) + 2.0)

    raw_lines = [ln.strip() for ln in pcb_text.replace("\r\n", "\n").replace("\r", "\n").split("\n") if "|RECORD=" in ln]
    if not raw_lines:
        raise ValueError("No |RECORD=...| lines found in PCB ASCII text")

    ox, oy, bw, bh = 1000.0, 1000.0, 2400.0, 1600.0
    net_id_to_name: dict[int, str] = {}
    pads_by_net: dict[int, list[tuple[float, float, str]]] = {}
    kept_lines: list[str] = []

    for ln in raw_lines:
        kv = _parse_kv(ln)
        rtype = kv.get("RECORD", "")
        if rtype == "Board":
            ox = _parse_mil(kv.get("SHEETX"), ox)
            oy = _parse_mil(kv.get("SHEETY"), oy)
            bw = _parse_mil(kv.get("SHEETWIDTH"), bw)
            bh = _parse_mil(kv.get("SHEETHEIGHT"), bh)
            kept_lines.append(ln)
        elif rtype == "Net":
            if "ID" in kv and "NAME" in kv:
                net_id_to_name[int(kv["ID"])] = kv["NAME"]
            kept_lines.append(ln)
        elif rtype == "Pad":
            if "NET" in kv and kv["NET"].lstrip("-").isdigit():
                nid = int(kv["NET"])
                if nid >= 0:
                    pads_by_net.setdefault(nid, []).append(
                        (_parse_mil(kv.get("X")), _parse_mil(kv.get("Y")), kv.get("LAYER", "MULTILAYER"))
                    )
            kept_lines.append(ln)
        elif rtype in ("Track", "Via"):
            layer = kv.get("LAYER", "").upper()
            if clear_existing_copper and layer != "KEEPOUT":
                continue
            kept_lines.append(ln)
        else:
            kept_lines.append(ln)

    step = max(10.0, float(grid_mil))
    cols = max(10, int(round(bw / step)) + 1)
    rows = max(10, int(round(bh / step)) + 1)

    def to_grid(x_mil: float, y_mil: float) -> tuple[int, int]:
        gx = max(0, min(cols - 1, int(round((x_mil - ox) / step))))
        gy = max(0, min(rows - 1, int(round((y_mil - oy) / step))))
        return gx, gy

    def to_mil(gx: int, gy: int) -> tuple[float, float]:
        return ox + gx * step, oy + gy * step

    # Initialize 2-layer occupancy & pad clearance grids
    occ: list[list[list[int]]] = [[[-1] * cols for _ in range(rows)] for _ in range(2)]
    pad_clearance: list[list[list[set[int]]]] = [[[set() for _ in range(cols)] for _ in range(rows)] for _ in range(2)]

    # Mark all pads and 1-cell clearance halo around them
    net_grid_pads: dict[int, list[tuple[int, int, str]]] = {}
    for nid, plist in pads_by_net.items():
        glist: list[tuple[int, int, str]] = []
        for px, py, player in plist:
            gx, gy = to_grid(px, py)
            glist.append((gx, gy, player))
            for layer in _allowed_layers(player):
                for dx in (-1, 0, 1):
                    for dy in (-1, 0, 1):
                        nx, ny = gx + dx, gy + dy
                        if 0 <= nx < cols and 0 <= ny < rows:
                            pad_clearance[layer][ny][nx].add(nid)
        net_grid_pads[nid] = glist

    # Build MST connections across all nets; sort short signal nets first, power nets later
    tasks: list[tuple[int, int, int, tuple[int, int, str], tuple[int, int, str]]] = []
    for nid, gpts in net_grid_pads.items():
        if len(gpts) < 2:
            continue
        nname = net_id_to_name.get(nid, f"NET{nid}")
        is_pwr = 1 if _POWER_NET_RE.match(nname) else 0
        for u, v in _prim_mst_edges(gpts):
            dist = abs(u[0] - v[0]) + abs(u[1] - v[1])
            tasks.append((is_pwr, dist, nid, u, v))
    tasks.sort(key=lambda t: (t[0], t[1], t[2]))

    new_track_lines: list[str] = []
    new_via_lines: list[str] = []
    routed_conns = 0
    unrouted: list[dict[str, Any]] = []
    total_length_mil = 0.0
    via_count = 0

    for is_pwr, _dist, nid, u, v in tasks:
        nname = net_id_to_name.get(nid, f"NET{nid}")
        width = pwr_w if is_pwr else sig_w
        path = _astar_route(u, v, nid, cols, rows, occ, pad_clearance)
        if path is None:
            unrouted.append({"net": nname, "from": [u[0], u[1]], "to": [v[0], v[1]]})
            continue
        routed_conns += 1

        # Reserve routed cells in occupancy grid
        for gx, gy, layer in path:
            occ[layer][gy][gx] = nid

        # Emit vias & merged collinear tracks
        seg_start = path[0]
        seg_dir: tuple[int, int] | None = None
        for idx in range(1, len(path)):
            prev = path[idx - 1]
            cur = path[idx]
            if cur[2] != prev[2]:
                # Flush pending planar segment before layer change
                if seg_start != prev:
                    x1, y1 = to_mil(seg_start[0], seg_start[1])
                    x2, y2 = to_mil(prev[0], prev[1])
                    total_length_mil += math.hypot(x2 - x1, y2 - y1)
                    new_track_lines.append(
                        _rec(
                            [
                                ("RECORD", "Track"),
                                ("LAYER", "TOP" if seg_start[2] == 0 else "BOTTOM"),
                                ("X1", f"{x1:.2f}mil"),
                                ("Y1", f"{y1:.2f}mil"),
                                ("X2", f"{x2:.2f}mil"),
                                ("Y2", f"{y2:.2f}mil"),
                                ("WIDTH", f"{width:.2f}mil"),
                                ("NET", nid),
                            ]
                        )
                    )
                vx, vy = to_mil(cur[0], cur[1])
                via_count += 1
                new_via_lines.append(
                    _rec(
                        [
                            ("RECORD", "Via"),
                            ("LAYER", "MULTILAYER"),
                            ("X", f"{vx:.2f}mil"),
                            ("Y", f"{vy:.2f}mil"),
                            ("DIAMETER", f"{v_diam:.2f}mil"),
                            ("HOLESIZE", f"{v_hole:.2f}mil"),
                            ("STARTLAYER", "TOP"),
                            ("ENDLAYER", "BOTTOM"),
                            ("NET", nid),
                        ]
                    )
                )
                seg_start = cur
                seg_dir = None
                continue

            cur_dir = (cur[0] - prev[0], cur[1] - prev[1])
            if seg_dir is not None and cur_dir != seg_dir:
                x1, y1 = to_mil(seg_start[0], seg_start[1])
                x2, y2 = to_mil(prev[0], prev[1])
                total_length_mil += math.hypot(x2 - x1, y2 - y1)
                new_track_lines.append(
                    _rec(
                        [
                            ("RECORD", "Track"),
                            ("LAYER", "TOP" if seg_start[2] == 0 else "BOTTOM"),
                            ("X1", f"{x1:.2f}mil"),
                            ("Y1", f"{y1:.2f}mil"),
                            ("X2", f"{x2:.2f}mil"),
                            ("Y2", f"{y2:.2f}mil"),
                            ("WIDTH", f"{width:.2f}mil"),
                            ("NET", nid),
                        ]
                    )
                )
                seg_start = prev
            seg_dir = cur_dir

        # Flush last segment
        if seg_start != path[-1]:
            x1, y1 = to_mil(seg_start[0], seg_start[1])
            x2, y2 = to_mil(path[-1][0], path[-1][1])
            total_length_mil += math.hypot(x2 - x1, y2 - y1)
            new_track_lines.append(
                _rec(
                    [
                        ("RECORD", "Track"),
                        ("LAYER", "TOP" if seg_start[2] == 0 else "BOTTOM"),
                        ("X1", f"{x1:.2f}mil"),
                        ("Y1", f"{y1:.2f}mil"),
                        ("X2", f"{x2:.2f}mil"),
                        ("Y2", f"{y2:.2f}mil"),
                        ("WIDTH", f"{width:.2f}mil"),
                        ("NET", nid),
                    ]
                )
            )

    out_text = "\n".join(kept_lines + new_track_lines + new_via_lines) + "\n"
    drc = check_pcb_basic_drc(
        parse_pcb_records(out_text),
        min_track_width_mil=float(pcb_cfg.get("min_track_width_mil", 6.0)),
        min_via_hole_mil=float(pcb_cfg.get("min_via_hole_mil", 10.0)),
        min_annular_ring_mil=float(pcb_cfg.get("min_annular_ring_mil", 4.0)),
    )
    total_conns = len(tasks)
    completion = round((routed_conns / total_conns * 100.0), 1) if total_conns else 100.0
    return {
        "profile": profile.get("name", profile_name),
        "grid_mil": step,
        "total_connections": total_conns,
        "routed_connections": routed_conns,
        "completion_pct": completion,
        "track_segments": len(new_track_lines),
        "via_count": via_count,
        "total_track_length_mil": round(total_length_mil, 1),
        "unrouted": unrouted,
        "drc": drc,
        "text": out_text,
    }
