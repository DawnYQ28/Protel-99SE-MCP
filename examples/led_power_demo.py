"""End-to-end demo: generate a 5V LED indicator schematic, netlist, BOM, PCB, and ClientBasic macro."""

from pathlib import Path
from protel_mcp.config import detect_protel_config
from protel_mcp.layer_a import (
    Netlist,
    NetlistComponent,
    NetlistNet,
    PcbBoardSpec,
    PcbComponent,
    PcbPad,
    PcbTrack,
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
    validate_netlist,
)
from protel_mcp.layer_b import build_preset_macro


def main() -> None:
    out_dir = Path(__file__).resolve().parent / "output"
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Schematic (.SCH ASCII)
    sheet = SchSheet(
        title="5V LED Indicator Demo",
        components=[
            SchComponent(
                designator="J1",
                lib_reference="HEADER 2",
                value="5V_IN",
                footprint="HDR1X2",
                x=200,
                y=300,
                pins=[
                    SchPin("1", "VCC", 220, 310, orientation=0),
                    SchPin("2", "GND", 220, 290, orientation=0),
                ],
            ),
            SchComponent(
                designator="R1",
                lib_reference="RES2",
                value="330R",
                footprint="AXIAL0.4",
                x=340,
                y=310,
                pins=[
                    SchPin("1", "1", 320, 310, orientation=2),
                    SchPin("2", "2", 360, 310, orientation=0),
                ],
            ),
            SchComponent(
                designator="D1",
                lib_reference="LED",
                value="RED_LED",
                footprint="RB.2/.4",
                x=460,
                y=310,
                pins=[
                    SchPin("1", "A", 440, 310, orientation=2),
                    SchPin("2", "K", 480, 310, orientation=0),
                ],
            ),
        ],
        wires=[
            SchWire(240, 310, 300, 310),
            SchWire(380, 310, 420, 310),
            SchWire(240, 290, 500, 290),
            SchWire(500, 290, 500, 310),
        ],
        net_labels=[SchNetLabel("LED_A", 400, 310)],
        power_ports=[SchPowerPort("VCC_5V", 260, 310, style=1), SchPowerPort("GND", 360, 290, style=4, orientation=3)],
    )
    (out_dir / "led_demo.SCH").write_text(build_sch_ascii(sheet), encoding="gb18030")

    # 2. Netlist (.NET) + BOM (.CSV)
    nl = Netlist(
        components=[
            NetlistComponent("J1", "HDR1X2", "5V_IN"),
            NetlistComponent("R1", "AXIAL0.4", "330R"),
            NetlistComponent("D1", "RB.2/.4", "RED_LED"),
        ],
        nets=[
            NetlistNet("VCC_5V", ["J1-1", "R1-1"]),
            NetlistNet("LED_A", ["R1-2", "D1-1"]),
            NetlistNet("GND", ["J1-2", "D1-2"]),
        ],
    )
    assert validate_netlist(nl)["ok"]
    (out_dir / "led_demo.NET").write_text(format_protel_netlist(nl), encoding="ascii")
    export_bom_csv(nl, out_dir / "led_demo_bom.csv")

    # 3. PCB (.PCB ASCII) + Basic DRC
    pcb_spec = PcbBoardSpec(
        filename="led_demo.PCB",
        origin_x_mil=1000,
        origin_y_mil=1000,
        width_mil=1600,
        height_mil=1000,
        nets=["VCC_5V", "LED_A", "GND"],
        components=[
            PcbComponent(
                "J1", "HDR1X2", "5V_IN", 1250, 1500,
                pads=[PcbPad("1", 1250, 1550, "VCC_5V"), PcbPad("2", 1250, 1450, "GND")],
            ),
            PcbComponent(
                "R1", "AXIAL0.4", "330R", 1700, 1550,
                pads=[PcbPad("1", 1500, 1550, "VCC_5V"), PcbPad("2", 1900, 1550, "LED_A")],
            ),
            PcbComponent(
                "D1", "RB.2/.4", "RED_LED", 2200, 1500,
                pads=[PcbPad("1", 2150, 1550, "LED_A"), PcbPad("2", 2150, 1450, "GND")],
            ),
        ],
        tracks=[
            PcbTrack(1250, 1550, 1500, 1550, width_mil=15, layer="TOP", net="VCC_5V"),
            PcbTrack(1900, 1550, 2150, 1550, width_mil=15, layer="TOP", net="LED_A"),
            PcbTrack(1250, 1450, 2150, 1450, width_mil=20, layer="BOTTOM", net="GND"),
        ],
    )
    pcb_text = build_pcb_ascii(pcb_spec)
    (out_dir / "led_demo.PCB").write_text(pcb_text, encoding="ascii")
    drc = check_pcb_basic_drc(parse_pcb_records(pcb_text))
    assert drc["ok"], drc

    # 4. ClientBasic Macro (.bas)
    cfg = detect_protel_config()
    build_preset_macro("cam_gerber", output_path=out_dir / "export_gerber.bas", system_dir=cfg.system_dir)
    print("Demo artifacts generated in:", out_dir)


if __name__ == "__main__":
    main()
