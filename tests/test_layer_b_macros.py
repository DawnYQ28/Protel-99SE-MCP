"""Tests for Layer B ClientBasic macro builder, .ins catalog validation, and launcher."""

from pathlib import Path
import pytest

from protel_mcp.config import detect_protel_config
from protel_mcp.layer_a import load_ins_catalog, search_ins_commands
from protel_mcp.layer_b import (
    MacroStep,
    PRESET_WORKFLOWS,
    build_clientbasic_macro,
    build_preset_macro,
    open_in_protel,
    validate_clientbasic_macro,
)


def test_all_preset_macros_valid_and_verified(tmp_path: Path):
    cfg = detect_protel_config()
    sys_dir = cfg.system_dir if cfg.system_dir.is_dir() else None
    for name in PRESET_WORKFLOWS:
        out_file = tmp_path / f"{name}.bas"
        res = build_preset_macro(name, output_path=out_file, system_dir=sys_dir)
        assert res["ok"] is True
        assert out_file.is_file()
        assert res["warnings"] == [], f"Preset {name} had unknown commands: {res['warnings']}"


def test_custom_macro_warns_unknown_command_when_system_dir_present():
    cfg = detect_protel_config()
    if not cfg.system_dir.is_dir():
        pytest.skip("Protel System dir not present")
    res = build_clientbasic_macro(
        [MacroStep("PCB:NonExistentProcessXYZ", {"A": "1"})],
        system_dir=cfg.system_dir,
    )
    assert res["ok"] is True
    assert len(res["warnings"]) == 1


def test_validate_broken_macro():
    res = validate_clientbasic_macro('Sub Main\n    RunProcess "MissingColon\n')
    assert res["ok"] is False
    assert len(res["issues"]) >= 2


def test_ins_catalog_and_launcher_dry_run(tmp_path: Path):
    cfg = detect_protel_config()
    if not cfg.is_installed:
        pytest.skip("Protel 99 SE not installed")
    catalog = load_ins_catalog(cfg.system_dir)
    assert len(catalog) > 500
    hits = search_ins_commands(cfg.system_dir, query="Gerber", limit=10)
    assert any("CAMGerber" in h["full_name"] for h in hits)

    dummy = tmp_path / "dummy.pcb"
    dummy.write_text("|RECORD=Board|\n", encoding="ascii")
    res = open_in_protel(dummy, config=cfg, dry_run=True)
    assert res["dry_run"] is True
    assert res["launched"] is False
