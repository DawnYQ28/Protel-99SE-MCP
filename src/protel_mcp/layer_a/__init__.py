"""Layer A: Headless file & database engine for Protel 99 SE."""

from .ddb_reader import DdbDocument, DdbInspection, extract_ddb_documents, inspect_ddb
from .ins_catalog import InsCommand, load_ins_catalog, search_ins_commands
from .netlist import (
    Netlist,
    NetlistComponent,
    NetlistNet,
    export_bom_csv,
    format_protel_netlist,
    parse_protel_netlist,
    validate_netlist,
)
from .pcb_ascii import (
    PcbBoardSpec,
    PcbComponent,
    PcbPad,
    PcbTrack,
    PcbVia,
    build_pcb_ascii,
    check_pcb_basic_drc,
    parse_pcb_records,
)
from .sch_ascii import (
    SchComponent,
    SchNetLabel,
    SchPin,
    SchPowerPort,
    SchSheet,
    SchWire,
    build_sch_ascii,
    parse_sch_ascii,
)

__all__ = [
    "DdbDocument",
    "DdbInspection",
    "inspect_ddb",
    "extract_ddb_documents",
    "InsCommand",
    "load_ins_catalog",
    "search_ins_commands",
    "Netlist",
    "NetlistComponent",
    "NetlistNet",
    "parse_protel_netlist",
    "format_protel_netlist",
    "validate_netlist",
    "export_bom_csv",
    "SchPin",
    "SchComponent",
    "SchWire",
    "SchNetLabel",
    "SchPowerPort",
    "SchSheet",
    "build_sch_ascii",
    "parse_sch_ascii",
    "PcbPad",
    "PcbComponent",
    "PcbTrack",
    "PcbVia",
    "PcbBoardSpec",
    "build_pcb_ascii",
    "parse_pcb_records",
    "check_pcb_basic_drc",
]
