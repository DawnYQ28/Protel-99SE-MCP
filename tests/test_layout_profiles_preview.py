"""Tests for Design Profiles, SCH/PCB Auto-Tidy, Schematic-Guided PCB Placement, and SVG Preview."""

import json
from pathlib import Path

from protel_mcp.layer_a import (
    Netlist,
    NetlistComponent,
    NetlistNet,
    PcbBoardSpec,
    PcbComponent,
    PcbPad,
    SchComponent,
    SchPin,
    SchSheet,
    build_pcb_ascii,
    build_sch_ascii,
    format_protel_netlist,
    list_profiles,
    load_profile,
    parse_pcb_records,
    parse_sch_ascii,
    place_pcb_from_schematic,
    render_pcb_svg,
    render_sch_svg,
    save_profile,
    tidy_pcb_ascii,
    tidy_sch_ascii,
)
from protel_mcp.server import (
    protel_list_profiles,
    protel_place_pcb_from_sch,
    protel_render_preview,
    protel_tidy_pcb,
    protel_tidy_schematic,
)


def test_builtin_and_custom_profiles(tmp_path: Path):
    profiles = list_profiles()
    names = {p["name"] for p in profiles}
    assert {"tht_standard", "smd_0603", "smd_0805"}.issubset(names)

    p_smd = load_profile("smd_0603")
    assert p_smd["default_footprints"]["C"] == "0603"

    custom = dict(p_smd, name="custom_test_spec", display_name="Test Spec")
    saved = save_profile(custom, profiles_dir=tmp_path)
    assert Path(saved).is_file()
    loaded = load_profile("custom_test_spec", profiles_dir=tmp_path)
    assert loaded["display_name"] == "Test Spec"


def test_tidy_messy_schematic_both_modes(tmp_path: Path):
    # Create a deliberately messy schematic with overlapping capacitors and off-grid coordinates
    messy_sheet = SchSheet(
        title="Messy Schematic",
        components=[
            SchComponent("J1", "HEADER 2", "5V_IN", "HDR1X2", x=103, y=107),
            SchComponent("U1", "MCU8", "ATtiny", "DIP-8", x=105, y=109),
            SchComponent("C1", "CAP", "100nF", "RAD0.2", x=104, y=108),
            SchComponent("C2", "CAP", "10uF", "RB.2/.4", x=104, y=108),
            SchComponent("R1", "RES2", "10K", "AXIAL0.4", x=106, y=111),
        ],
    )
    messy_text = build_sch_ascii(messy_sheet)

    # Mode 1: preserve_relative -> snaps to grid and pushes apart overlaps
    res1 = tidy_sch_ascii(messy_text, profile_name="tht_standard", mode="preserve_relative")
    assert res1["overlaps_resolved"] >= 3
    parsed1 = parse_sch_ascii(res1["text"])
    coords1 = [(c["x"], c["y"]) for c in parsed1["components"]]
    assert len(set(coords1)) == 5
    for x, y in coords1:
        assert x % 10 == 0 and y % 10 == 0

    # Mode 2: regroup_modules -> clean functional columns
    res2 = tidy_sch_ascii(messy_text, profile_name="tht_standard", mode="regroup_modules")
    parsed2 = parse_sch_ascii(res2["text"])
    by_des = {c["designator"]: (c["x"], c["y"]) for c in parsed2["components"]}
    # Connectors left, U1 middle-left, R1 middle-right, C1/C2 right column
    assert by_des["J1"][0] < by_des["U1"][0] < by_des["R1"][0] < by_des["C1"][0]
    assert by_des["C1"][0] == by_des["C2"][0]
    assert by_des["C1"][1] != by_des["C2"][1]

    svg_res = render_sch_svg(res2["text"], tmp_path / "tidy_sch.svg")
    assert Path(svg_res["output_path"]).is_file()


def test_tidy_messy_pcb_and_schematic_guided_placement(tmp_path: Path):
    # 1. Messy PCB with stacked parts & one out-of-bounds part
    messy_pcb = PcbBoardSpec(
        filename="messy.pcb",
        origin_x_mil=1000,
        origin_y_mil=1000,
        width_mil=2500,
        height_mil=1800,
        components=[
            PcbComponent("C1", "RAD0.2", "100nF", 1200, 1200, pads=[PcbPad("1", 1100, 1200), PcbPad("2", 1300, 1200)]),
            PcbComponent("C2", "RAD0.2", "100nF", 1200, 1200, pads=[PcbPad("1", 1100, 1200), PcbPad("2", 1300, 1200)]),
            PcbComponent("R1", "AXIAL0.4", "1K", 5000, 5000, pads=[PcbPad("1", 4800, 5000), PcbPad("2", 5200, 5000)]),
        ],
    )
    tidy_res = tidy_pcb_ascii(build_pcb_ascii(messy_pcb), profile_name="tht_standard")
    assert tidy_res["overlaps_resolved"] >= 1
    assert tidy_res["drc"]["ok"] is True
    parsed_tidy = parse_pcb_records(tidy_res["text"])
    for c in parsed_tidy["components"]:
        assert 1000.0 <= c["x_mil"] <= 3500.0
        assert 1000.0 <= c["y_mil"] <= 2800.0

    # 2. Schematic-guided PCB placement preserving left -> middle -> right flow
    sch = SchSheet(
        title="Guided Flow",
        components=[
            SchComponent("J1", "HEADER 2", "IN", "HDR1X2", x=100, y=300, pins=[SchPin("1", "1", 120, 310), SchPin("2", "2", 120, 290)]),
            SchComponent("U1", "MCU8", "MCU", "SOP-8", x=400, y=300, pins=[SchPin(str(i), str(i), 380, 300 + i * 10) for i in range(1, 9)]),
            SchComponent("C1", "CAP", "100nF", "", x=420, y=220),  # missing footprint -> auto-filled from smd_0603
            SchComponent("R1", "RES2", "1K", "", x=600, y=300),
            SchComponent("J2", "HEADER 2", "OUT", "HDR1X2", x=800, y=300),
        ],
    )
    nl = Netlist(
        components=[
            NetlistComponent("J1", "HDR1X2", "IN"),
            NetlistComponent("U1", "SOP-8", "MCU"),
            NetlistComponent("C1", "0603", "100nF"),
            NetlistComponent("R1", "0603", "1K"),
            NetlistComponent("J2", "HDR1X2", "OUT"),
        ],
        nets=[
            NetlistNet("VCC", ["J1-1", "U1-8", "C1-1"]),
            NetlistNet("GND", ["J1-2", "U1-4", "C1-2", "J2-2"]),
            NetlistNet("SIG_OUT", ["U1-1", "R1-1"]),
            NetlistNet("DRV_OUT", ["R1-2", "J2-1"]),
        ],
    )
    placed = place_pcb_from_schematic(
        build_sch_ascii(sch),
        format_protel_netlist(nl),
        profile_name="smd_0603",
    )
    assert placed["drc"]["ok"] is True
    by_des = {p["designator"]: p for p in placed["placements"]}
    # Missing footprints filled from smd_0603 profile
    assert by_des["C1"]["footprint"] == "0603"
    assert by_des["R1"]["footprint"] == "0603"
    # Left-to-right flow preserved: J1 < U1 < J2
    assert by_des["J1"]["x_mil"] < by_des["U1"]["x_mil"] < by_des["J2"]["x_mil"]

    svg_pcb = render_pcb_svg(placed["text"], tmp_path / "placed_pcb.svg")
    assert Path(svg_pcb["output_path"]).is_file()


def test_new_mcp_tools_wiring(tmp_path: Path):
    profs = json.loads(protel_list_profiles())
    assert profs["count"] >= 3

    sch_file = tmp_path / "raw.SCH"
    sch_file.write_text(
        build_sch_ascii(
            SchSheet(
                components=[
                    SchComponent("J1", "HEADER 2", "IN", "HDR1X2", x=100, y=200),
                    SchComponent("C1", "CAP", "100nF", "0603", x=102, y=202),
                    SchComponent("R1", "RES2", "1K", "0603", x=400, y=200),
                ]
            )
        ),
        encoding="gb18030",
        newline="\r\n",
    )
    tidy_sch = json.loads(
        protel_tidy_schematic(
            str(sch_file),
            profile="smd_0603",
            mode="preserve_relative",
            preview_svg_path=str(tmp_path / "sch.svg"),
        )
    )
    assert Path(tidy_sch["output_path"]).is_file()
    assert Path(tidy_sch["preview"]["output_path"]).is_file()

    placed_pcb = json.loads(
        protel_place_pcb_from_sch(
            sch_path=tidy_sch["output_path"],
            output_pcb_path=str(tmp_path / "guided.PCB"),
            profile="smd_0603",
            preview_svg_path=str(tmp_path / "pcb.svg"),
        )
    )
    assert placed_pcb["drc"]["ok"] is True
    assert Path(placed_pcb["preview"]["output_path"]).is_file()

    tidy_pcb = json.loads(protel_tidy_pcb(placed_pcb["output_path"], profile="smd_0603"))
    assert tidy_pcb["drc"]["ok"] is True

    prev = json.loads(protel_render_preview(placed_pcb["output_path"], str(tmp_path / "pcb2.svg")))
    assert Path(prev["output_path"]).is_file()


def test_tidy_preserves_child_graphics_and_rejects_binary(tmp_path: Path):
    import pytest

    # 1. ASCII SCH with INDEXINSHEET=-1 and RECORD=6 Polyline vertices (X1/Y1/X2/Y2)
    sch_ascii = "\n".join(
        [
            "Protel for Windows - Schematic Capture Ascii File Version 1.2 - 2.0",
            "|RECORD=31|FONTIDCOUNT=1|SIZE1=10|FONTNAME1=Times New Roman",
            "|RECORD=1|LIBREFERENCE=RES2|INDEXINSHEET=-1|LOCATION.X=100|LOCATION.Y=100",
            "|RECORD=6|OWNERINDEX=1|LOCATIONCOUNT=2|X1=90|Y1=100|X2=110|Y2=100",
            "|RECORD=34|OWNERINDEX=1|LOCATION.X=80|LOCATION.Y=120|TEXT=R1|NAME=Designator",
            "|RECORD=1|LIBREFERENCE=CAP|INDEXINSHEET=-1|LOCATION.X=100|LOCATION.Y=100",
            "|RECORD=6|OWNERINDEX=4|LOCATIONCOUNT=2|X1=95|Y1=95|X2=105|Y2=105",
            "|RECORD=34|OWNERINDEX=4|LOCATION.X=80|LOCATION.Y=120|TEXT=C1|NAME=Designator",
        ]
    )
    res_sch = tidy_sch_ascii(sch_ascii, mode="preserve_relative")
    assert res_sch["component_count"] == 2
    assert res_sch["overlaps_resolved"] >= 1
    # Verify both RECORD=6 polylines shifted along with their moved owner components
    lines = res_sch["text"].splitlines()
    poly_lines = [ln for ln in lines if "|RECORD=6|" in ln]
    assert len(poly_lines) == 2
    assert poly_lines[0] != "|RECORD=6|OWNERINDEX=1|LOCATIONCOUNT=2|X1=90|Y1=100|X2=110|Y2=100"
    assert poly_lines[1] != "|RECORD=6|OWNERINDEX=4|LOCATIONCOUNT=2|X1=95|Y1=95|X2=105|Y2=105"

    # 2. ASCII PCB with INDEXFORSAVE + component-owned Track/Arc/Fill graphics
    pcb_ascii = "\n".join(
        [
            "|RECORD=Board|SHEETX=1000mil|SHEETY=1000mil|SHEETWIDTH=2000mil|SHEETHEIGHT=1500mil",
            "|RECORD=Component|INDEXFORSAVE=0|LAYER=TOP|X=5000mil|Y=5000mil|PATTERN=AXIAL0.4|SOURCEDESIGNATOR=R1",
            "|RECORD=Track|COMPONENT=0|LAYER=TOPOVERLAY|X1=4900mil|Y1=4950mil|X2=5100mil|Y2=5050mil|WIDTH=8mil",
            "|RECORD=Arc|COMPONENT=0|LAYER=TOPOVERLAY|LOCATION.X=4950mil|LOCATION.Y=5000mil|RADIUS=20mil",
            "|RECORD=Fill|COMPONENT=0|LAYER=TOP|X1=4980mil|Y1=4980mil|X2=5020mil|Y2=5020mil",
        ]
    )
    res_pcb = tidy_pcb_ascii(pcb_ascii)
    assert res_pcb["components_moved"] == 1
    # Component pulled inside 1000..3000; Track/Arc/Fill must ALSO move inside 1000..3000 (not stuck at 5000!)
    assert "4900" not in res_pcb["text"]
    assert "4950" not in res_pcb["text"]
    assert "4980" not in res_pcb["text"]

    # 3. Binary PCB / SCH rejected cleanly instead of stripping graphics
    with pytest.raises(ValueError, match="Binary PCB"):
        tidy_pcb_ascii("\x13PCB 4.0 Binary File\x00\x00|RECORD=Board|")
    with pytest.raises(ValueError, match="Binary .SCH"):
        tidy_sch_ascii("DProtel for Windows - Schematic Capture Binary File\x00\x00")


def test_ddb_and_file_sch_pcb_correspondence(tmp_path: Path):
    from protel_mcp.layer_a import match_ddb_sch_pcb, match_sch_pcb_files
    from protel_mcp.server import protel_match_ddb_sch_pcb

    # 1. Standalone ASCII match & mismatch
    sch_file = tmp_path / "board.SCH"
    sch_file.write_text(
        build_sch_ascii(
            SchSheet(
                components=[
                    SchComponent("U1", "MCU", "STM32", "LQFP-48", x=200, y=200),
                    SchComponent("R1", "RES2", "10K", "0603", x=300, y=200),
                    SchComponent("C1", "CAP", "100nF", "0603", x=300, y=300),
                ]
            )
        ),
        encoding="gb18030",
    )
    pcb_match = tmp_path / "match.PCB"
    pcb_match.write_text(
        build_pcb_ascii(
            PcbBoardSpec(
                components=[
                    PcbComponent("U1", "LQFP-48", "STM32", 1500, 1500),
                    PcbComponent("R1", "0603", "10K", 1800, 1500),
                    PcbComponent("C1", "0603", "100nF", 1800, 1700),
                ]
            )
        ),
        encoding="ascii",
    )
    pcb_other = tmp_path / "other.PCB"
    pcb_other.write_text(
        build_pcb_ascii(
            PcbBoardSpec(
                components=[
                    PcbComponent("U99", "DIP-8", "NE555", 1500, 1500),
                    PcbComponent("Q5", "SOT-23", "2N2222", 1800, 1500),
                ]
            )
        ),
        encoding="ascii",
    )
    m_ok = match_sch_pcb_files([sch_file], pcb_match)
    assert m_ok["verdict"] == "high_match"
    assert m_ok["confidence"] >= 0.9

    m_bad = match_sch_pcb_files([sch_file], pcb_other)
    assert m_bad["verdict"] == "mismatch"
    assert m_bad["confidence"] == 0.0

    # 2. Real DDB check via MCP tool wrapper (if Protel Examples present)
    real_ddb = Path(r"D:\Protel\Examples\4 Port Serial Interface.ddb")
    if real_ddb.is_file():
        ddb_res = json.loads(protel_match_ddb_sch_pcb(ddb_path=str(real_ddb)))
        assert ddb_res["schematic_count"] == 2
        assert ddb_res["pcb_count"] == 1
        assert ddb_res["comparisons"][0]["verdict"] == "high_match"
