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
from .profiles import (
    estimate_footprint_size_mil,
    get_profiles_dir,
    list_profiles,
    load_profile,
    save_profile,
)
from .layout_engine import (
    place_pcb_from_schematic,
    tidy_pcb_ascii,
    tidy_sch_ascii,
)
from .preview_renderer import render_pcb_svg, render_sch_svg
from .autorouter import autoroute_pcb_ascii
from .correspondence import (
    compare_sch_pcb_signatures,
    extract_pcb_signature,
    extract_sch_signature,
    match_ddb_sch_pcb,
    match_sch_pcb_files,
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
    "estimate_footprint_size_mil",
    "get_profiles_dir",
    "list_profiles",
    "load_profile",
    "save_profile",
    "tidy_sch_ascii",
    "tidy_pcb_ascii",
    "place_pcb_from_schematic",
    "render_sch_svg",
    "render_pcb_svg",
    "autoroute_pcb_ascii",
    "extract_sch_signature",
    "extract_pcb_signature",
    "compare_sch_pcb_signatures",
    "match_sch_pcb_files",
    "match_ddb_sch_pcb",
]
