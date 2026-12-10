"""FastMCP stdio server exposing Protel 99 SE Layer A, B, and C capabilities."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, TypedDict

try:
    from mcp.server.mcpserver import MCPServer as _MCPServer
except ImportError:  # mcp 1.x fallback
    from mcp.server.fastmcp import FastMCP as _MCPServer

from .config import detect_protel_config
from .layer_a import (
    Netlist,
    NetlistComponent,
    NetlistNet,
    PcbBoardSpec,
    PcbComponent,
    PcbPad,
    PcbTrack,
    PcbVia,
    SchComponent,
    SchNetLabel,
    SchPin,
    SchPowerPort,
    SchSheet,
    SchWire,
    autoroute_pcb_ascii,
    build_pcb_ascii,
    build_sch_ascii,
    check_pcb_basic_drc,
    export_bom_csv,
    extract_ddb_documents,
    format_protel_netlist,
    inspect_ddb,
    list_profiles,
    load_profile,
    match_ddb_sch_pcb,
    match_sch_pcb_files,
    parse_pcb_records,
    parse_protel_netlist,
    parse_sch_ascii,
    place_pcb_from_schematic,
    render_pcb_svg,
    render_sch_svg,
    save_profile,
    search_ins_commands,
    tidy_pcb_ascii,
    tidy_sch_ascii,
    validate_netlist,
)
from .layer_b import (
    MacroStep,
    PRESET_WORKFLOWS,
    build_clientbasic_macro,
    build_preset_macro,
    get_protel_process_status,
    open_in_protel,
    validate_clientbasic_macro,
)
from .layer_c import attach_bridge, ping_bridge, probe_layer_c_readiness, send_bridge_command

mcp = _MCPServer("protel99se-mcp")


def _dump(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# Structured Tool Input Schemas (TypedDict for MCP JSON Schema + dict compat)
# ---------------------------------------------------------------------------


class NetlistComponentInput(TypedDict, total=False):
    designator: str
    footprint: str
    value: str
    comment: str
    extra_fields: list[str]


class NetlistNetInput(TypedDict, total=False):
    name: str
    nodes: list[str]


class SchPinInput(TypedDict, total=False):
    designator: str
    number: str
    name: str
    x: int
    y: int
    side: str
    length: int
    orientation: int
    electrical: int


class SchComponentInput(TypedDict, total=False):
    designator: str
    lib_reference: str
    value: str
    comment: str
    footprint: str
    x: int
    y: int
    orientation: int
    pins: list[SchPinInput]


class SchWireInput(TypedDict):
    x1: int
    y1: int
    x2: int
    y2: int


class SchNetLabelInput(TypedDict, total=False):
    text: str
    x: int
    y: int
    orientation: int


class SchPowerPortInput(TypedDict, total=False):
    text: str
    x: int
    y: int
    style: int
    orientation: int


class PcbPadInput(TypedDict, total=False):
    name: str
    x_mil: float
    y_mil: float
    net: str
    size_x_mil: float
    size_y_mil: float
    hole_mil: float
    layer: str
    shape: str


class PcbComponentInput(TypedDict, total=False):
    designator: str
    footprint: str
    comment: str
    value: str
    x_mil: float
    y_mil: float
    rotation_deg: float
    layer: str
    pads: list[PcbPadInput]


class PcbTrackInput(TypedDict, total=False):
    x1_mil: float
    y1_mil: float
    x2_mil: float
    y2_mil: float
    width_mil: float
    layer: str
    net: str


class PcbViaInput(TypedDict, total=False):
    x_mil: float
    y_mil: float
    diameter_mil: float
    hole_mil: float
    net: str


def _build_sch_pins(raw_pins: list[SchPinInput], comp_x: int, comp_y: int) -> list[SchPin]:
    side_counts: dict[str, int] = {"right": 0, "top": 0, "left": 0, "bottom": 0}
    side_to_orient = {"right": 0, "top": 1, "left": 2, "bottom": 3}
    pins: list[SchPin] = []
    for idx, p in enumerate(raw_pins):
        des = str(p.get("designator") or p.get("number") or (idx + 1))
        name = str(p.get("name", des))
        if "x" in p and "y" in p:
            px, py = int(p["x"]), int(p["y"])
            orient = int(p.get("orientation", 0))
        else:
            side = str(p.get("side", "")).strip().lower()
            if side not in side_to_orient:
                side = "left" if idx % 2 == 0 else "right"
            k = side_counts[side]
            side_counts[side] += 1
            if side == "right":
                px, py = comp_x + 20, comp_y - 10 * k
            elif side == "left":
                px, py = comp_x - 20, comp_y - 10 * k
            elif side == "top":
                px, py = comp_x + 10 * k, comp_y + 20
            else:
                px, py = comp_x + 10 * k, comp_y - 20
            orient = int(p.get("orientation", side_to_orient[side]))
        pins.append(
            SchPin(
                designator=des,
                name=name,
                x=px,
                y=py,
                length=int(p.get("length", 20)),
                orientation=orient,
                electrical=int(p.get("electrical", 4)),
            )
        )
    return pins


# ---------------------------------------------------------------------------
# Diagnostics & Environment
# ---------------------------------------------------------------------------


@mcp.tool()
def protel_health_check(install_dir: str = "") -> str:
    """Check Protel 99 SE installation, running process, Layer A/B/C readiness."""
    cfg = detect_protel_config(install_dir or None)
    return _dump(
        {
            "config": cfg.to_dict(),
            "process": get_protel_process_status(),
            "layer_a": {"ready": True, "engine": "pure-python access-parser + ASCII SCH/PCB/NET"},
            "layer_b": {
                "ready": cfg.is_installed,
                "presets": sorted(PRESET_WORKFLOWS.keys()),
            },
            "layer_c": probe_layer_c_readiness(cfg),
        }
    )


# ---------------------------------------------------------------------------
# Layer A: Headless .DDB / .NET / .SCH / .PCB / .INS
# ---------------------------------------------------------------------------


@mcp.tool()
def protel_inspect_ddb(ddb_path: str, include_system: bool = False) -> str:
    """Inspect a Protel 99 SE .DDB design database without launching Protel."""
    return _dump(inspect_ddb(ddb_path, include_system=include_system).to_dict())


@mcp.tool()
def protel_extract_ddb(
    ddb_path: str,
    output_dir: str,
    name_filter: str = "",
    editor_filter: str = "",
) -> str:
    """Extract embedded documents (.sch, .pcb, .lib, .pld, .net, etc.) from a .DDB file."""
    items = extract_ddb_documents(
        ddb_path=ddb_path,
        output_dir=output_dir,
        name_filter=name_filter or None,
        editor_filter=editor_filter or None,
    )
    return _dump({"count": len(items), "output_dir": str(Path(output_dir).resolve()), "extracted": items})


@mcp.tool()
def protel_search_commands(query: str = "", server: str = "", limit: int = 40, install_dir: str = "") -> str:
    """Search official Protel 99 SE Server:Process commands from System/*.ins."""
    cfg = detect_protel_config(install_dir or None)
    hits = search_ins_commands(cfg.system_dir, query=query, server=server or None, limit=limit)
    return _dump({"count": len(hits), "system_dir": str(cfg.system_dir), "commands": hits})


@mcp.tool()
def protel_parse_netlist(netlist_path: str, run_erc: bool = True) -> str:
    """Parse a Protel Standard Netlist (.NET) and optionally run ERC-style checks."""
    text = Path(netlist_path).read_text(encoding="gb18030", errors="replace")
    nl = parse_protel_netlist(text)
    result: dict[str, Any] = {"path": str(Path(netlist_path).resolve()), "netlist": nl.to_dict()}
    if run_erc:
        result["validation"] = validate_netlist(nl)
    return _dump(result)


@mcp.tool()
def protel_create_netlist(
    output_path: str,
    components: list[NetlistComponentInput],
    nets: list[NetlistNetInput],
    bom_csv_path: str = "",
) -> str:
    """Generate a Protel 99 SE Standard Netlist (.NET), validate it, and optionally export BOM CSV.

    Component keys: designator (required), footprint, value (alias: comment), extra_fields.
    Net keys: name (required), nodes (list of 'REF-PIN' strings).
    """
    nl = Netlist(
        components=[
            NetlistComponent(
                designator=str(c["designator"]),
                footprint=str(c.get("footprint", "")),
                value=str(c.get("value") if c.get("value") is not None else c.get("comment", "")),
                extra_fields=list(c.get("extra_fields", [])),
            )
            for c in components
        ],
        nets=[NetlistNet(name=str(n["name"]), nodes=[str(x) for x in n.get("nodes", [])]) for n in nets],
    )
    validation = validate_netlist(nl)
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(format_protel_netlist(nl), encoding="ascii", errors="replace", newline="\r\n")

    resp: dict[str, Any] = {
        "output_path": str(dest.resolve()),
        "component_count": len(nl.components),
        "net_count": len(nl.nets),
        "validation": validation,
    }
    if bom_csv_path:
        _, rows = export_bom_csv(nl, output_path=bom_csv_path)
        resp["bom_csv_path"] = str(Path(bom_csv_path).resolve())
        resp["bom_rows"] = rows
    return _dump(resp)


@mcp.tool()
def protel_create_sch_ascii(
    output_path: str,
    title: str = "ProtelMCP Schematic",
    components: list[SchComponentInput] | None = None,
    wires: list[SchWireInput] | None = None,
    net_labels: list[SchNetLabelInput] | None = None,
    power_ports: list[SchPowerPortInput] | None = None,
) -> str:
    """Generate a Protel 99 SE native ASCII Schematic (.SCH) file.

    Component keys: designator (required), value (alias: comment), lib_reference, footprint, x, y, orientation, pins.
    Pin keys: designator (alias: number), name, x & y (or side='left'|'right'|'top'|'bottom'), length, orientation, electrical.
    """
    sch_comps: list[SchComponent] = []
    for c in components or []:
        cx = int(c.get("x", 200))
        cy = int(c.get("y", 200))
        val = str(c.get("value") if c.get("value") is not None else c.get("comment", ""))
        pins = _build_sch_pins(list(c.get("pins", [])), cx, cy)
        sch_comps.append(
            SchComponent(
                designator=str(c["designator"]),
                lib_reference=str(c.get("lib_reference") or val or "PART"),
                value=val,
                footprint=str(c.get("footprint", "")),
                x=cx,
                y=cy,
                orientation=int(c.get("orientation", 0)),
                pins=pins,
            )
        )

    sheet = SchSheet(
        title=title,
        components=sch_comps,
        wires=[SchWire(int(w["x1"]), int(w["y1"]), int(w["x2"]), int(w["y2"])) for w in (wires or [])],
        net_labels=[
            SchNetLabel(str(n["text"]), int(n["x"]), int(n["y"]), int(n.get("orientation", 0)))
            for n in (net_labels or [])
        ],
        power_ports=[
            SchPowerPort(
                str(p["text"]),
                int(p["x"]),
                int(p["y"]),
                int(p.get("style", 1)),
                int(p.get("orientation", 1)),
            )
            for p in (power_ports or [])
        ],
    )
    text = build_sch_ascii(sheet)
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="gb18030", errors="replace", newline="\r\n")
    parsed = parse_sch_ascii(text)
    return _dump(
        {
            "output_path": str(dest.resolve()),
            "bytes": dest.stat().st_size,
            "summary": {
                "components": len(parsed["components"]),
                "wires": len(parsed["wires"]),
                "net_labels": len(parsed["net_labels"]),
                "power_ports": len(parsed["power_ports"]),
            },
        }
    )


@mcp.tool()
def protel_parse_sch_ascii(sch_path: str) -> str:
    """Parse a Protel 99 SE ASCII Schematic (.SCH) file."""
    text = Path(sch_path).read_text(encoding="gb18030", errors="replace")
    return _dump(parse_sch_ascii(text))


@mcp.tool()
def protel_create_pcb_ascii(
    output_path: str,
    width_mil: float = 2000.0,
    height_mil: float = 1500.0,
    origin_x_mil: float = 1000.0,
    origin_y_mil: float = 1000.0,
    nets: list[str] | None = None,
    components: list[PcbComponentInput] | None = None,
    tracks: list[PcbTrackInput] | None = None,
    vias: list[PcbViaInput] | None = None,
    run_basic_drc: bool = True,
) -> str:
    """Generate a Protel 99 SE PCB 4.0 ASCII (.PCB) file and run basic DRC checks."""
    dest = Path(output_path)
    pcb_comps: list[PcbComponent] = []
    for c in components or []:
        pads = [
            PcbPad(
                name=str(p["name"]),
                x_mil=float(p["x_mil"]),
                y_mil=float(p["y_mil"]),
                net=str(p.get("net", "")),
                size_x_mil=float(p.get("size_x_mil", 60.0)),
                size_y_mil=float(p.get("size_y_mil", 60.0)),
                hole_mil=float(p.get("hole_mil", 32.0)),
                layer=str(p.get("layer", "MULTILAYER")),
                shape=str(p.get("shape", "ROUND")),
            )
            for p in c.get("pads", [])
        ]
        pcb_comps.append(
            PcbComponent(
                designator=str(c["designator"]),
                footprint=str(c.get("footprint", "AXIAL0.4")),
                comment=str(c.get("comment") if c.get("comment") is not None else c.get("value", "")),
                x_mil=float(c.get("x_mil", origin_x_mil + 300)),
                y_mil=float(c.get("y_mil", origin_y_mil + 300)),
                rotation_deg=float(c.get("rotation_deg", 0.0)),
                layer=str(c.get("layer", "TOP")),
                pads=pads,
            )
        )

    spec = PcbBoardSpec(
        filename=dest.name,
        origin_x_mil=origin_x_mil,
        origin_y_mil=origin_y_mil,
        width_mil=width_mil,
        height_mil=height_mil,
        nets=list(nets or []),
        components=pcb_comps,
        tracks=[
            PcbTrack(
                x1_mil=float(t["x1_mil"]),
                y1_mil=float(t["y1_mil"]),
                x2_mil=float(t["x2_mil"]),
                y2_mil=float(t["y2_mil"]),
                width_mil=float(t.get("width_mil", 10.0)),
                layer=str(t.get("layer", "TOP")),
                net=str(t.get("net", "")),
            )
            for t in (tracks or [])
        ],
        vias=[
            PcbVia(
                x_mil=float(v["x_mil"]),
                y_mil=float(v["y_mil"]),
                diameter_mil=float(v.get("diameter_mil", 28.0)),
                hole_mil=float(v.get("hole_mil", 14.0)),
                net=str(v.get("net", "")),
            )
            for v in (vias or [])
        ],
    )
    text = build_pcb_ascii(spec)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="ascii", errors="replace", newline="\r\n")

    parsed = parse_pcb_records(text)
    resp: dict[str, Any] = {
        "output_path": str(dest.resolve()),
        "bytes": dest.stat().st_size,
        "record_counts": parsed["record_counts"],
    }
    if run_basic_drc:
        resp["drc"] = check_pcb_basic_drc(parsed)
    return _dump(resp)


@mcp.tool()
def protel_inspect_pcb(pcb_path: str, run_basic_drc: bool = True) -> str:
    """Inspect a Protel 99 SE PCB file (ASCII or Binary 4.0) and run basic DRC checks."""
    raw = Path(pcb_path).read_bytes()
    parsed = parse_pcb_records(raw)
    result: dict[str, Any] = {"path": str(Path(pcb_path).resolve()), "pcb": parsed}
    if run_basic_drc:
        result["drc"] = check_pcb_basic_drc(parsed)
    return _dump(result)


# ---------------------------------------------------------------------------
# Layer A+: Design Profiles, Auto-Tidy, Schematic-Guided Placement & Preview
# ---------------------------------------------------------------------------


@mcp.tool()
def protel_list_profiles() -> str:
    """List available Protel 99 SE design specification profiles (THT, SMD 0603, SMD 0805, custom)."""
    profiles = list_profiles()
    return _dump({"count": len(profiles), "profiles": profiles})


@mcp.tool()
def protel_save_profile(profile_json: dict[str, Any]) -> str:
    """Save a custom design specification profile JSON (name, schematic, pcb, default_footprints)."""
    saved_path = save_profile(profile_json)
    return _dump({"ok": True, "name": profile_json.get("name"), "path": saved_path})


@mcp.tool()
def protel_match_ddb_sch_pcb(
    ddb_path: str = "",
    sch_paths: list[str] | None = None,
    pcb_path: str = "",
) -> str:
    """Analyze whether PCB(s) match Schematic(s) inside a .DDB database or across standalone .SCH/.PCB files.

    Supports both ASCII and Binary Protel 99 SE .SCH/.PCB formats.
    Provide either ddb_path, OR both sch_paths and pcb_path.
    """
    if ddb_path:
        return _dump(match_ddb_sch_pcb(ddb_path))
    if sch_paths and pcb_path:
        return _dump(match_sch_pcb_files(sch_paths, pcb_path))
    raise ValueError("请提供 ddb_path，或同时提供 sch_paths 与 pcb_path。")


@mcp.tool()
def protel_tidy_schematic(
    sch_path: str,
    output_path: str = "",
    profile: str = "tht_standard",
    mode: str = "preserve_relative",
    preview_svg_path: str = "",
) -> str:
    """Tidy a Protel 99 SE ASCII .SCH: snap grid, resolve overlaps, align labels (preserve_relative or regroup_modules)."""
    src = Path(sch_path).resolve()
    raw = src.read_bytes()
    if b"\x00" in raw[:256] or b"Schematic Capture Binary File" in raw[:120]:
        raise ValueError(
            "检测到 Binary .SCH 二进制文件，当前自动整理仅支持 ASCII .SCH；"
            "请先在 Protel 99 SE 中另存为 ASCII .SCH 后再整理，避免丢失图形。"
        )
    text = raw.decode("gb18030", errors="replace")
    res = tidy_sch_ascii(text, profile_name=profile, mode=mode)
    dest = Path(output_path).resolve() if output_path else src.with_name(f"{src.stem}_tidy{src.suffix}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(res["text"], encoding="gb18030", errors="replace", newline="\r\n")

    resp: dict[str, Any] = {
        "source_path": str(src),
        "output_path": str(dest),
        "mode": res["mode"],
        "profile": res["profile"],
        "grid": res["grid"],
        "component_count": res["component_count"],
        "components_adjusted": res["components_adjusted"],
        "overlaps_resolved": res["overlaps_resolved"],
    }
    if preview_svg_path:
        resp["preview"] = render_sch_svg(res["text"], preview_svg_path)
    return _dump(resp)


@mcp.tool()
def protel_tidy_pcb(
    pcb_path: str,
    output_path: str = "",
    profile: str = "tht_standard",
    preview_svg_path: str = "",
) -> str:
    """Tidy an ASCII .PCB: pull out-of-bounds parts inside board, push apart overlaps, snap grid, align silkscreen."""
    src = Path(pcb_path).resolve()
    raw = src.read_bytes()
    if b"PCB 4.0 Binary File" in raw[:64] or b"PCB 3.0 Binary File" in raw[:64] or b"\x00" in raw[:256]:
        raise ValueError(
            "检测到 Binary PCB 二进制文件，当前自动整理仅支持 ASCII .PCB；"
            "请先在 Protel 99 SE 中另存为 PCB 4.0 ASCII (.PCB) 后再整理，避免丢失二进制图形。"
        )
    text = raw.decode("ascii", errors="replace")
    res = tidy_pcb_ascii(text, profile_name=profile)
    dest = Path(output_path).resolve() if output_path else src.with_name(f"{src.stem}_tidy{src.suffix}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(res["text"], encoding="ascii", errors="replace", newline="\r\n")

    resp: dict[str, Any] = {
        "source_path": str(src),
        "output_path": str(dest),
        "profile": res["profile"],
        "component_count": res["component_count"],
        "components_moved": res["components_moved"],
        "overlaps_resolved": res["overlaps_resolved"],
        "drc": res["drc"],
    }
    if preview_svg_path:
        resp["preview"] = render_pcb_svg(res["text"], preview_svg_path)
    return _dump(resp)


@mcp.tool()
def protel_place_pcb_from_sch(
    sch_path: str,
    output_pcb_path: str,
    netlist_path: str = "",
    profile: str = "tht_standard",
    board_width_mil: float = 0.0,
    board_height_mil: float = 0.0,
    proximity_groups: list[dict[str, Any]] | None = None,
    optimize_hpwl: bool = True,
    preview_svg_path: str = "",
) -> str:
    """Generate a pre-placed ASCII .PCB guided by schematic topology, netlist affinity,
    proximity constraints (e.g. decoupling caps / crystals near ICs), and HPWL wirelength optimization.
    """
    sch_text = Path(sch_path).read_text(encoding="gb18030", errors="replace")
    net_text = Path(netlist_path).read_text(encoding="gb18030", errors="replace") if netlist_path else ""
    dest = Path(output_pcb_path).resolve()
    res = place_pcb_from_schematic(
        sch_text=sch_text,
        netlist_text=net_text,
        profile_name=profile,
        board_width_mil=board_width_mil if board_width_mil > 0 else None,
        board_height_mil=board_height_mil if board_height_mil > 0 else None,
        filename=dest.name,
        proximity_groups=proximity_groups,
        optimize_hpwl=optimize_hpwl,
    )
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(res["text"], encoding="ascii", errors="replace", newline="\r\n")

    resp: dict[str, Any] = {
        "output_path": str(dest),
        "profile": res["profile"],
        "board_size_mil": res["board_size_mil"],
        "component_count": res["component_count"],
        "overlaps_resolved": res["overlaps_resolved"],
        "proximity_bindings": res["proximity_bindings"],
        "hpwl_before_mil": res["hpwl_before_mil"],
        "hpwl_after_mil": res["hpwl_after_mil"],
        "hpwl_reduction_pct": res["hpwl_reduction_pct"],
        "placements": res["placements"],
        "drc": res["drc"],
    }
    if preview_svg_path:
        resp["preview"] = render_pcb_svg(res["text"], preview_svg_path)
    return _dump(resp)


@mcp.tool()
def protel_autoroute_pcb(
    pcb_path: str,
    output_pcb_path: str = "",
    profile: str = "tht_standard",
    grid_mil: float = 25.0,
    signal_width_mil: float = 0.0,
    power_width_mil: float = 0.0,
    clear_existing_copper: bool = False,
    preview_svg_path: str = "",
) -> str:
    """Run headless 2-layer A* obstacle-avoiding autorouting (TOP horizontal / BOTTOM vertical + vias) on an ASCII .PCB."""
    src = Path(pcb_path).resolve()
    text = src.read_text(encoding="ascii", errors="replace")
    res = autoroute_pcb_ascii(
        pcb_text=text,
        profile_name=profile,
        grid_mil=grid_mil,
        signal_width_mil=signal_width_mil if signal_width_mil > 0 else None,
        power_width_mil=power_width_mil if power_width_mil > 0 else None,
        clear_existing_copper=clear_existing_copper,
    )
    dest = Path(output_pcb_path).resolve() if output_pcb_path else src.with_name(f"{src.stem}_routed{src.suffix}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(res["text"], encoding="ascii", errors="replace", newline="\r\n")

    resp: dict[str, Any] = {
        "source_path": str(src),
        "output_path": str(dest),
        "profile": res["profile"],
        "grid_mil": res["grid_mil"],
        "total_connections": res["total_connections"],
        "routed_connections": res["routed_connections"],
        "completion_pct": res["completion_pct"],
        "track_segments": res["track_segments"],
        "via_count": res["via_count"],
        "total_track_length_mil": res["total_track_length_mil"],
        "unrouted": res["unrouted"],
        "drc": res["drc"],
    }
    if preview_svg_path:
        resp["preview"] = render_pcb_svg(res["text"], preview_svg_path)
    return _dump(resp)


@mcp.tool()
def protel_render_preview(input_path: str, output_svg_path: str) -> str:
    """Render a Protel 99 SE .SCH (ASCII) or .PCB (ASCII/Binary 4.0) file into an SVG layout preview."""
    src = Path(input_path).resolve()
    suffix = src.suffix.lower()
    if suffix == ".sch":
        res = render_sch_svg(src.read_text(encoding="gb18030", errors="replace"), output_svg_path)
    elif suffix == ".pcb":
        res = render_pcb_svg(src.read_bytes(), output_svg_path)
    else:
        raise ValueError(f"Unsupported preview file extension: {suffix} (expected .sch or .pcb)")
    return _dump(res)


# ---------------------------------------------------------------------------
# Layer B: ClientBasic Macro Orchestrator & Launcher
# ---------------------------------------------------------------------------


@mcp.tool()
def protel_generate_macro(
    output_path: str = "",
    preset: str = "",
    steps: list[dict[str, Any]] | None = None,
    title: str = "ProtelMCP Macro",
    install_dir: str = "",
) -> str:
    """Generate and validate a Protel 99 SE ClientBasic (.bas) macro from a preset or custom steps."""
    cfg = detect_protel_config(install_dir or None)
    sys_dir = cfg.system_dir if cfg.system_dir.is_dir() else None
    if preset:
        res = build_preset_macro(preset, output_path=output_path or None, system_dir=sys_dir)
    else:
        macro_steps = [
            MacroStep(
                process=str(s["process"]),
                parameters=dict(s.get("parameters", {})),
                comment=str(s.get("comment", "")),
            )
            for s in (steps or [])
        ]
        res = build_clientbasic_macro(
            steps=macro_steps,
            title=title,
            output_path=output_path or None,
            system_dir=sys_dir,
        )
    return _dump(res)


@mcp.tool()
def protel_validate_macro(macro_path: str) -> str:
    """Run static syntax validation on a ClientBasic (.bas) macro file."""
    text = Path(macro_path).read_text(encoding="gb18030", errors="replace")
    return _dump(validate_clientbasic_macro(text))


@mcp.tool()
def protel_open_file(file_path: str, dry_run: bool = False, install_dir: str = "") -> str:
    """Open a .ddb / .sch / .pcb / .net / .bas file in Protel 99 SE (CLIENT99SE.exe)."""
    cfg = detect_protel_config(install_dir or None)
    return _dump(open_in_protel(file_path, config=cfg, dry_run=dry_run))


# ---------------------------------------------------------------------------
# Layer C: 32-bit In-Process Plugin Bridge (Safe Probe & Ping)
# ---------------------------------------------------------------------------


@mcp.tool()
def protel_bridge_status(install_dir: str = "") -> str:
    """Inspect Layer C 32-bit plugin bridge readiness and ping the Named Pipe if running."""
    cfg = detect_protel_config(install_dir or None)
    return _dump(
        {
            "readiness": probe_layer_c_readiness(cfg),
            "ping": ping_bridge(cfg),
        }
    )


@mcp.tool()
def protel_bridge_attach(launch_if_needed: bool = False, install_dir: str = "") -> str:
    """Attach the 32-bit ProtelMcpBridge.dll into a running CLIENT99SE.exe (optionally launching Protel first)."""
    cfg = detect_protel_config(install_dir or None)
    return _dump(attach_bridge(cfg, launch_if_needed=launch_if_needed))


@mcp.tool()
def protel_bridge_call(
    action: str,
    params: dict[str, Any] | None = None,
    install_dir: str = "",
) -> str:
    """Send a live in-process command to Protel 99 SE via Layer C Named Pipe.

    Supported actions: ping, get_state, list_exports, focus_window, capture_window (requires output_path), shutdown.
    """
    cfg = detect_protel_config(install_dir or None)
    return _dump(send_bridge_command(action, params=params, config=cfg).to_dict())


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
