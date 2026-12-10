"""Round-trip tests for Layer A Netlist, BOM, ASCII SCH, ASCII PCB, and basic DRC."""

from pathlib import Path

from protel_mcp.layer_a import (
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
    build_pcb_ascii,
    build_sch_ascii,
    check_pcb_basic_drc,
    export_bom_csv,
    format_protel_netlist,
    parse_pcb_records,
    parse_protel_netlist,
    parse_sch_ascii,
    validate_netlist,
)


def test_netlist_roundtrip_erc_and_bom(tmp_path: Path):
    nl = Netlist(
        components=[
            NetlistComponent("R1", "AXIAL0.4", "10K"),
            NetlistComponent("R2", "AXIAL0.4", "10K"),
            NetlistComponent("D1", "RB.2/.4", "LED"),
        ],
        nets=[
            NetlistNet("VCC", ["R1-1", "R2-1"]),
            NetlistNet("NET1", ["R1-2", "D1-1"]),
            NetlistNet("GND", ["R2-2", "D1-2"]),
        ],
    )
    text = format_protel_netlist(nl)
    parsed = parse_protel_netlist(text)
    assert len(parsed.components) == 3
    assert len(parsed.nets) == 3

    erc = validate_netlist(parsed)
    assert erc["ok"] is True
    assert erc["error_count"] == 0
    assert erc["warning_count"] == 0

    bom_path = tmp_path / "bom.csv"
    csv_text, rows = export_bom_csv(parsed, bom_path)
    assert bom_path.is_file()
    assert len(rows) == 2  # R1+R2 grouped together, D1 separate
    assert "R1, R2" in csv_text


def test_netlist_detects_errors_and_warnings():
    bad = Netlist(
        components=[
            NetlistComponent("R1", "", "1K"),
            NetlistComponent("R1", "AXIAL0.4", "1K"),  # duplicate
        ],
        nets=[
            NetlistNet("N1", ["R1-1", "U99-1"]),  # unknown component U99
            NetlistNet("N2", ["R1-1"]),  # single node + pin conflict
        ],
    )
    erc = validate_netlist(bad)
    assert erc["ok"] is False
    codes = {e["code"] for e in erc["errors"]}
    assert "DUPLICATE_DESIGNATOR" in codes
    assert "UNKNOWN_COMPONENT_IN_NET" in codes
    assert "PIN_MULTI_NET_CONFLICT" in codes
    warn_codes = {w["code"] for w in erc["warnings"]}
    assert "MISSING_FOOTPRINT" in warn_codes
    assert "SINGLE_NODE_NET" in warn_codes


def test_sch_ascii_roundtrip():
    sheet = SchSheet(
        title="Test SCH",
        components=[
            SchComponent(
                designator="R1",
                lib_reference="RES2",
                value="1K",
                footprint="AXIAL0.4",
                x=200,
                y=200,
                pins=[SchPin("1", "1", 180, 200, orientation=2), SchPin("2", "2", 220, 200, orientation=0)],
            )
        ],
        wires=[SchWire(160, 200, 180, 200)],
        net_labels=[SchNetLabel("SIG", 170, 200)],
        power_ports=[SchPowerPort("GND", 220, 200, style=4)],
    )
    text = build_sch_ascii(sheet)
    parsed = parse_sch_ascii(text)
    assert len(parsed["components"]) == 1
    assert parsed["components"][0]["designator"] == "R1"
    assert parsed["components"][0]["value"] == "1K"
    assert parsed["components"][0]["footprint"] == "AXIAL0.4"
    assert len(parsed["components"][0]["pins"]) == 2
    assert len(parsed["wires"]) == 1
    assert parsed["net_labels"][0]["text"] == "SIG"
    assert parsed["power_ports"][0]["text"] == "GND"


def test_pcb_ascii_roundtrip_and_drc():
    spec = PcbBoardSpec(
        filename="test.pcb",
        origin_x_mil=1000,
        origin_y_mil=1000,
        width_mil=1500,
        height_mil=1000,
        nets=["VCC", "GND"],
        components=[
            PcbComponent(
                "R1", "AXIAL0.4", "1K", 1400, 1500,
                pads=[PcbPad("1", 1200, 1500, "VCC"), PcbPad("2", 1600, 1500, "GND")],
            )
        ],
        tracks=[PcbTrack(1200, 1500, 1600, 1500, width_mil=12, layer="TOP", net="VCC")],
        vias=[PcbVia(1500, 1500, diameter_mil=28, hole_mil=14, net="VCC")],
    )
    text = build_pcb_ascii(spec)
    parsed = parse_pcb_records(text)
    assert parsed["is_binary"] is False
    assert len(parsed["components"]) == 1
    assert len(parsed["pads"]) == 2
    assert len(parsed["vias"]) == 1
    drc = check_pcb_basic_drc(parsed)
    assert drc["ok"] is True

    # Trigger DRC violations intentionally (tracks, vias, out-of-bounds & overlapping components)
    bad_spec = PcbBoardSpec(
        origin_x_mil=1000,
        origin_y_mil=1000,
        width_mil=500,
        height_mil=500,
        components=[
            PcbComponent("R1", "AXIAL0.4", "1K", 1200, 1200),
            PcbComponent("R2", "AXIAL0.4", "1K", 1210, 1205),  # overlaps R1
            PcbComponent("D1", "RB.2/.4", "LED", 3500, 1200),  # out of bounds
        ],
        tracks=[PcbTrack(1100, 1100, 2000, 1100, width_mil=3.0, layer="TOP")],
        vias=[PcbVia(1200, 1200, diameter_mil=12, hole_mil=10)],
    )
    bad_drc = check_pcb_basic_drc(parse_pcb_records(build_pcb_ascii(bad_spec)))
    assert bad_drc["ok"] is False
    rules = {v["rule"] for v in bad_drc["violations"]}
    assert "MIN_TRACK_WIDTH" in rules
    assert "MIN_ANNULAR_RING" in rules
    assert "OUT_OF_BOARD_BOUNDS" in rules
    assert "COMPONENT_OUT_OF_BOARD_BOUNDS" in rules
    assert "COMPONENT_OVERLAP" in rules
