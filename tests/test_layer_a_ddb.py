"""Tests for Layer A .DDB inspection and extraction against real Protel 99 SE examples."""

from pathlib import Path
import pytest

from protel_mcp.layer_a import extract_ddb_documents, inspect_ddb, parse_pcb_records

SAMPLE_DDB = Path(r"D:\Protel\Examples\4 Port Serial Interface.ddb")


@pytest.mark.skipif(not SAMPLE_DDB.is_file(), reason="Protel 99 SE sample DDB not installed on this machine")
def test_inspect_real_ddb():
    res = inspect_ddb(SAMPLE_DDB)
    assert res.file_size > 100_000
    assert "Items" in res.tables
    names = {d.name for d in res.documents}
    assert "4 Port Serial Interface Board.pcb" in names
    assert "ISA Bus and Address Decoding.sch" in names
    assert res.summary.get("PCB", 0) >= 1
    assert res.summary.get("Sch", 0) >= 2


@pytest.mark.skipif(not SAMPLE_DDB.is_file(), reason="Protel 99 SE sample DDB not installed on this machine")
def test_extract_and_parse_real_pcb_from_ddb(tmp_path: Path):
    extracted = extract_ddb_documents(SAMPLE_DDB, tmp_path, editor_filter="PCB")
    assert len(extracted) == 1
    pcb_file = Path(extracted[0]["output_path"])
    assert pcb_file.is_file()
    assert extracted[0]["format_hint"] == "pcb_binary"

    parsed = parse_pcb_records(pcb_file.read_bytes())
    assert parsed["is_binary"] is True
    assert parsed["record_counts"].get("Board", 0) >= 1


def test_missing_ddb_raises(tmp_path: Path):
    with pytest.raises(FileNotFoundError):
        inspect_ddb(tmp_path / "does_not_exist.ddb")
