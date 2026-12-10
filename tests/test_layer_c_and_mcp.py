"""Tests for Layer C readiness probe and graceful degradation, plus MCP server tool wiring."""

import json
from pathlib import Path

from protel_mcp.layer_c import ping_bridge, probe_layer_c_readiness
from protel_mcp.server import (
    protel_bridge_status,
    protel_create_netlist,
    protel_create_pcb_ascii,
    protel_create_sch_ascii,
    protel_generate_macro,
    protel_health_check,
    protel_inspect_pcb,
    protel_parse_netlist,
    protel_parse_sch_ascii,
    protel_search_commands,
)


def test_layer_c_probe_and_graceful_ping():
    info = probe_layer_c_readiness()
    assert info["status"] in ("deployed_in_system", "built_ready_to_attach", "scaffold_ready_not_built")
    if info["protel_installed"]:
        assert info["client_arch"] == "x86"
        assert info["client_api_export_count"] > 20

    pong = ping_bridge()
    assert "status" in pong
    if not pong["ok"]:
        assert pong["status"] == "bridge_not_running"


def test_mcp_tools_end_to_end(tmp_path: Path):
    health = json.loads(protel_health_check())
    assert health["layer_a"]["ready"] is True

    # Netlist + BOM
    net_path = tmp_path / "demo.NET"
    bom_path = tmp_path / "demo_bom.csv"
    nl_res = json.loads(
        protel_create_netlist(
            output_path=str(net_path),
            components=[
                {"designator": "R1", "footprint": "AXIAL0.4", "value": "330R"},
                {"designator": "D1", "footprint": "RB.2/.4", "value": "LED"},
            ],
            nets=[
                {"name": "VCC", "nodes": ["R1-1", "D1-1"]},
                {"name": "GND", "nodes": ["R1-2", "D1-2"]},
            ],
            bom_csv_path=str(bom_path),
        )
    )
    assert nl_res["validation"]["ok"] is True
    assert bom_path.is_file()

    parsed_nl = json.loads(protel_parse_netlist(str(net_path)))
    assert parsed_nl["netlist"]["component_count"] == 2

    # SCH ASCII
    sch_path = tmp_path / "demo.SCH"
    sch_res = json.loads(
        protel_create_sch_ascii(
            output_path=str(sch_path),
            components=[{"designator": "R1", "lib_reference": "RES2", "value": "330R", "footprint": "AXIAL0.4"}],
            wires=[{"x1": 160, "y1": 200, "x2": 180, "y2": 200}],
        )
    )
    assert sch_res["summary"]["components"] == 1
    parsed_sch = json.loads(protel_parse_sch_ascii(str(sch_path)))
    assert parsed_sch["components"][0]["designator"] == "R1"

    # PCB ASCII + DRC
    pcb_path = tmp_path / "demo.PCB"
    pcb_res = json.loads(
        protel_create_pcb_ascii(
            output_path=str(pcb_path),
            nets=["VCC", "GND"],
            components=[
                {
                    "designator": "R1",
                    "footprint": "AXIAL0.4",
                    "x_mil": 1400,
                    "y_mil": 1400,
                    "pads": [
                        {"name": "1", "x_mil": 1200, "y_mil": 1400, "net": "VCC"},
                        {"name": "2", "x_mil": 1600, "y_mil": 1400, "net": "GND"},
                    ],
                }
            ],
            tracks=[{"x1_mil": 1200, "y1_mil": 1400, "x2_mil": 1600, "y2_mil": 1400, "width_mil": 12, "net": "VCC"}],
        )
    )
    assert pcb_res["drc"]["ok"] is True
    inspected = json.loads(protel_inspect_pcb(str(pcb_path)))
    assert inspected["drc"]["ok"] is True

    # Macro + Commands + Bridge Status
    macro_path = tmp_path / "save.bas"
    macro_res = json.loads(protel_generate_macro(output_path=str(macro_path), preset="save_all"))
    assert macro_res["ok"] is True
    cmds = json.loads(protel_search_commands(query="Save", limit=5))
    assert cmds["count"] >= 1
    bridge = json.loads(protel_bridge_status())
    assert "readiness" in bridge


def test_mcp_aliases_and_ins_gb18030_mixed_encoding(tmp_path: Path):
    # 1. Alias support: comment -> value, pin number + side -> auto coordinates
    net_path = tmp_path / "alias.NET"
    bom_path = tmp_path / "alias_bom.csv"
    nl_res = json.loads(
        protel_create_netlist(
            output_path=str(net_path),
            components=[{"designator": "R1", "footprint": "AXIAL0.4", "comment": "10K"}],
            nets=[{"name": "VCC", "nodes": ["R1-1", "R1-2"]}],
            bom_csv_path=str(bom_path),
        )
    )
    assert nl_res["bom_rows"][0]["value"] == "10K"

    sch_path = tmp_path / "alias.SCH"
    sch_res = json.loads(
        protel_create_sch_ascii(
            output_path=str(sch_path),
            components=[
                {
                    "designator": "J1",
                    "comment": "5V_IN",
                    "footprint": "HDR1X2",
                    "x": 200,
                    "y": 400,
                    "pins": [
                        {"number": "1", "name": "VCC", "side": "right"},
                        {"number": "2", "name": "GND", "side": "right"},
                    ],
                }
            ],
        )
    )
    assert sch_res["summary"]["components"] == 1
    parsed_sch = json.loads(protel_parse_sch_ascii(str(sch_path)))
    assert parsed_sch["components"][0]["value"] == "5V_IN"
    assert len(parsed_sch["components"][0]["pins"]) == 2

    # 2. Mixed GBK Chinese + 0xA9 copyright byte in .ins file decodes cleanly
    from protel_mcp.layer_a.ins_catalog import search_ins_commands

    ins_dir = tmp_path / "System"
    ins_dir.mkdir()
    ins_bytes = (
        b"EditorName 'CAMGerber'\r\n"
        b"Copyright \xa9 Protel International\r\n"
        b"EditorCommand 'PCBOutputs_Generate' 'PCBOutputs_Generate' '"
        + "管理和定制输出文档".encode("gb18030")
        + b"'\r\n"
    )
    (ins_dir / "CAMGerber.ins").write_bytes(ins_bytes)
    hits = search_ins_commands(ins_dir, query="Gerber")
    assert len(hits) == 1
    assert hits[0]["description"] == "管理和定制输出文档"
