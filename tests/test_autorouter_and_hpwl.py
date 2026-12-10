"""Tests for HPWL placement optimization, proximity constraints, and 2-layer A* autorouting."""

import json
import math
from pathlib import Path

from protel_mcp.layer_a import (
    Netlist,
    NetlistComponent,
    NetlistNet,
    SchComponent,
    SchPin,
    SchSheet,
    autoroute_pcb_ascii,
    build_sch_ascii,
    format_protel_netlist,
    place_pcb_from_schematic,
)
from protel_mcp.server import protel_autoroute_pcb, protel_place_pcb_from_sch


def _build_mcu_demo_inputs():
    """Build a realistic 7-component MCU + crystal + decoupling cap + LED + connectors circuit."""
    sch = SchSheet(
        title="MCU Minimal Demo",
        components=[
            SchComponent(
                "J1", "HEADER 2", "5V_IN", "HDR1X2", x=120, y=300,
                pins=[SchPin("1", "VCC", 140, 310), SchPin("2", "GND", 140, 290)],
            ),
            SchComponent(
                "U1", "MCU8", "ATtiny85", "DIP-8", x=420, y=300,
                pins=[SchPin(str(i), f"P{i}", 400, 300 + i * 10) for i in range(1, 9)],
            ),
            # Deliberately place decoupling cap C1 and crystal Y1 far away in schematic
            SchComponent("C1", "CAP", "100nF", "RAD0.2", x=900, y=600),
            SchComponent("Y1", "XTAL", "8MHz", "XTAL1", x=920, y=100),
            SchComponent("R1", "RES2", "330R", "AXIAL0.4", x=620, y=320),
            SchComponent("D1", "LED", "GREEN", "RB.2/.4", x=760, y=320),
            SchComponent(
                "J2", "HEADER 2", "OUT", "HDR1X2", x=900, y=300,
                pins=[SchPin("1", "SIG", 880, 310), SchPin("2", "GND", 880, 290)],
            ),
        ],
    )
    nl = Netlist(
        components=[
            NetlistComponent("J1", "HDR1X2", "5V_IN"),
            NetlistComponent("U1", "DIP-8", "ATtiny85"),
            NetlistComponent("C1", "RAD0.2", "100nF"),
            NetlistComponent("Y1", "XTAL1", "8MHz"),
            NetlistComponent("R1", "AXIAL0.4", "330R"),
            NetlistComponent("D1", "RB.2/.4", "GREEN"),
            NetlistComponent("J2", "HDR1X2", "OUT"),
        ],
        nets=[
            NetlistNet("VCC", ["J1-1", "U1-8", "C1-1"]),
            NetlistNet("GND", ["J1-2", "U1-4", "C1-2", "D1-2", "J2-2"]),
            NetlistNet("XTAL1", ["U1-2", "Y1-1"]),
            NetlistNet("XTAL2", ["U1-3", "Y1-2"]),
            NetlistNet("LED_DRV", ["U1-5", "R1-1"]),
            NetlistNet("LED_A", ["R1-2", "D1-1"]),
            NetlistNet("SIG_OUT", ["U1-6", "J2-1"]),
        ],
    )
    return build_sch_ascii(sch), format_protel_netlist(nl)


def test_proximity_constraints_and_hpwl_optimization():
    sch_text, net_text = _build_mcu_demo_inputs()
    placed = place_pcb_from_schematic(
        sch_text,
        net_text,
        profile_name="tht_standard",
        board_width_mil=3200.0,
        board_height_mil=2200.0,
        proximity_groups=[{"anchor": "U1", "satellites": ["C1"]}],
        optimize_hpwl=True,
    )
    assert placed["drc"]["ok"] is True
    # Y1 auto-inferred to U1, C1 explicitly bound to U1
    assert placed["proximity_bindings"].get("C1") == "U1"
    assert placed["proximity_bindings"].get("Y1") == "U1"
    assert placed["hpwl_after_mil"] <= placed["hpwl_before_mil"]

    pos = {p["designator"]: (p["x_mil"], p["y_mil"]) for p in placed["placements"]}
    # Verify C1 and Y1 are pulled close to U1 (not stuck far away at board edge)
    dist_c1 = math.hypot(pos["C1"][0] - pos["U1"][0], pos["C1"][1] - pos["U1"][1])
    dist_y1 = math.hypot(pos["Y1"][0] - pos["U1"][0], pos["Y1"][1] - pos["U1"][1])
    assert dist_c1 < 850.0, f"C1 too far from U1: {dist_c1}"
    assert dist_y1 < 850.0, f"Y1 too far from U1: {dist_y1}"


def test_two_layer_astar_autorouter_end_to_end(tmp_path: Path):
    sch_text, net_text = _build_mcu_demo_inputs()
    placed = place_pcb_from_schematic(
        sch_text,
        net_text,
        profile_name="tht_standard",
        board_width_mil=3200.0,
        board_height_mil=2200.0,
        proximity_groups=[{"anchor": "U1", "satellites": ["C1"]}],
    )
    routed = autoroute_pcb_ascii(placed["text"], profile_name="tht_standard", grid_mil=25.0)
    assert routed["total_connections"] >= 10
    assert routed["completion_pct"] >= 90.0, f"Low routing completion: {routed}"
    assert routed["track_segments"] >= routed["routed_connections"]
    assert routed["drc"]["ok"] is True

    # Also verify MCP tools end-to-end with SVG preview output
    sch_file = tmp_path / "mcu.SCH"
    net_file = tmp_path / "mcu.NET"
    pcb_file = tmp_path / "mcu_pre.PCB"
    routed_file = tmp_path / "mcu_routed.PCB"
    svg_file = tmp_path / "mcu_routed.svg"

    sch_file.write_text(sch_text, encoding="gb18030", newline="\r\n")
    net_file.write_text(net_text, encoding="ascii", newline="\r\n")

    p_res = json.loads(
        protel_place_pcb_from_sch(
            sch_path=str(sch_file),
            output_pcb_path=str(pcb_file),
            netlist_path=str(net_file),
            profile="tht_standard",
            board_width_mil=3200.0,
            board_height_mil=2200.0,
            proximity_groups=[{"anchor": "U1", "satellites": ["C1"]}],
        )
    )
    assert p_res["drc"]["ok"] is True

    r_res = json.loads(
        protel_autoroute_pcb(
            pcb_path=str(pcb_file),
            output_pcb_path=str(routed_file),
            profile="tht_standard",
            grid_mil=25.0,
            preview_svg_path=str(svg_file),
        )
    )
    assert r_res["completion_pct"] >= 90.0
    assert r_res["drc"]["ok"] is True
    assert routed_file.is_file()
    assert svg_file.is_file()
