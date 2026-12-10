"""Schematic-to-PCB correspondence analysis for Protel 99 SE (.DDB, ASCII, and Binary files)."""

from __future__ import annotations

import re
import tempfile
from pathlib import Path
from typing import Any

from .ddb_reader import extract_ddb_documents
from .pcb_ascii import parse_pcb_records
from .sch_ascii import parse_sch_ascii

_DESIGNATOR_RE = re.compile(
    r"^(?:U|IC|R|RN|RP|C|CP|CE|L|FB|D|DZ|LED|Q|T|J|P|JP|CON|CN|SW|S|K|F|Y|X|TP|BT|M|H)\d{1,4}$"
)
_ASCII_TOKEN_RE = re.compile(rb"[A-Za-z0-9_./+-]{2,40}")
_BINARY_PCB_NET_RE = re.compile(rb"\|SELECTION=[^|\x00\r\n]*\|NAME=([^|\x00\r\n]+)\|VISIBLE=[^|\x00\r\n]*\|COLOR=")
_NET_REF_RE = re.compile(r"^Net([A-Za-z]+\d{1,4})_[A-Za-z0-9]+$", re.IGNORECASE)
# Exclude common bus/pin/layer tokens that resemble designators (e.g. D0..D7 data bus, L1..L4)
_BUS_NOISE_RE = re.compile(r"^(?:D[0-7]|A\d{1,2}|L[1-4]|S[0-3]|P[0-3])$")


def _extract_binary_designators(raw: bytes, extra_nets: list[str] | None = None) -> set[str]:
    found: set[str] = set()
    for m in _ASCII_TOKEN_RE.finditer(raw):
        tok = m.group(0).decode("latin1", errors="ignore")
        if _DESIGNATOR_RE.fullmatch(tok) and not _BUS_NOISE_RE.fullmatch(tok):
            found.add(tok.upper())
    for net in extra_nets or []:
        m = _NET_REF_RE.match(net)
        if m:
            ref = m.group(1).upper()
            if _DESIGNATOR_RE.fullmatch(ref):
                found.add(ref)
    return found


def extract_sch_signature(data: bytes, name: str = "") -> dict[str, Any]:
    """Extract component designators, footprints, and nets from an ASCII or Binary .SCH file."""
    is_binary = b"\x00" in data[:256] or b"Schematic Capture Binary File" in data[:120]
    if not is_binary and b"|RECORD=" in data:
        text = data.decode("gb18030", errors="replace")
        parsed = parse_sch_ascii(text)
        designators = sorted({c["designator"].upper() for c in parsed["components"] if c.get("designator")})
        footprints = {
            c["designator"].upper(): c.get("footprint", "")
            for c in parsed["components"]
            if c.get("designator") and c.get("footprint")
        }
        nets = sorted(
            {
                *(n["text"] for n in parsed.get("net_labels", []) if n.get("text")),
                *(p["text"] for p in parsed.get("power_ports", []) if p.get("text")),
            }
        )
        return {
            "name": name,
            "format": "sch_ascii",
            "designators": designators,
            "footprints": footprints,
            "nets": nets,
        }

    designators = sorted(_extract_binary_designators(data))
    # Also collect readable identifier tokens (>= 3 chars) so binary SCH can cross-check PCB named nets
    net_tokens = sorted(
        {
            m.group(0).decode("latin1", errors="ignore")
            for m in _ASCII_TOKEN_RE.finditer(data)
            if len(m.group(0)) >= 3
        }
    )
    return {
        "name": name,
        "format": "sch_binary",
        "designators": designators,
        "footprints": {},
        "nets": [],
        "net_tokens": net_tokens,
    }


def extract_pcb_signature(data: bytes, name: str = "") -> dict[str, Any]:
    """Extract component designators, footprints, and nets from an ASCII or Binary 4.0 .PCB file."""
    is_binary = b"PCB 4.0 Binary File" in data[:64] or b"PCB 3.0 Binary File" in data[:64] or b"\x00" in data[:256]
    if not is_binary:
        text = data.decode("ascii", errors="replace")
        parsed = parse_pcb_records(text)
        designators = sorted({c["designator"].upper() for c in parsed["components"] if c.get("designator")})
        footprints = {
            c["designator"].upper(): c.get("footprint", "")
            for c in parsed["components"]
            if c.get("designator") and c.get("footprint")
        }
        nets = sorted(set(parsed.get("nets", [])))
        return {
            "name": name,
            "format": "pcb_ascii",
            "designators": designators,
            "footprints": footprints,
            "nets": nets,
        }

    nets = sorted({m.group(1).decode("latin1", errors="replace").strip() for m in _BINARY_PCB_NET_RE.finditer(data)})
    designators = sorted(_extract_binary_designators(data, extra_nets=nets))
    return {
        "name": name,
        "format": "pcb_binary",
        "designators": designators,
        "footprints": {},
        "nets": nets,
    }


def compare_sch_pcb_signatures(sch_sigs: list[dict[str, Any]], pcb_sig: dict[str, Any]) -> dict[str, Any]:
    """Evaluate how strongly a PCB matches one or more Schematic sheets."""
    sch_des_all: set[str] = set()
    sch_fp_all: dict[str, str] = {}
    sch_nets_all: set[str] = set()
    sch_tokens_all: set[str] = set()
    for s in sch_sigs:
        sch_des_all.update(s.get("designators", []))
        sch_fp_all.update(s.get("footprints", {}))
        sch_nets_all.update(s.get("nets", []))
        sch_tokens_all.update(t.upper() for t in s.get("net_tokens", []))

    pcb_des = set(pcb_sig.get("designators", []))
    pcb_fp = pcb_sig.get("footprints", {})
    pcb_nets = set(pcb_sig.get("nets", []))

    matched_des = sorted(sch_des_all & pcb_des)
    sch_only = sorted(sch_des_all - pcb_des)
    pcb_only = sorted(pcb_des - sch_des_all)
    union_des = sch_des_all | pcb_des

    jaccard = (len(matched_des) / len(union_des)) if union_des else 0.0
    sch_cov = (len(matched_des) / len(sch_des_all)) if sch_des_all else 0.0
    pcb_cov = (len(matched_des) / len(pcb_des)) if pcb_des else 0.0

    # Named (non-auto NetX_Y) PCB nets matched against ASCII SCH nets or Binary SCH tokens
    named_pcb_nets = {n for n in pcb_nets if not _NET_REF_RE.match(n) and len(n) >= 3}
    if sch_nets_all:
        sch_nets_upper = {n.upper() for n in sch_nets_all}
        matched_nets = sorted({n for n in pcb_nets if n.upper() in sch_nets_upper})
        net_overlap = (len(matched_nets) / len(sch_nets_all | pcb_nets)) if (sch_nets_all and pcb_nets) else None
    elif sch_tokens_all and named_pcb_nets:
        matched_nets = sorted({n for n in named_pcb_nets if n.upper() in sch_tokens_all})
        net_overlap = len(matched_nets) / len(named_pcb_nets)
    else:
        matched_nets = []
        net_overlap = None

    fp_mismatches = []
    for d in matched_des:
        sfp = sch_fp_all.get(d, "").strip().upper()
        pfp = pcb_fp.get(d, "").strip().upper()
        if sfp and pfp and sfp != pfp:
            fp_mismatches.append({"designator": d, "sch_footprint": sfp, "pcb_footprint": pfp})

    # Weighted confidence score (0.0 .. 1.0)
    is_binary_pair = pcb_sig.get("format") == "pcb_binary" or any(s.get("format") == "sch_binary" for s in sch_sigs)
    if is_binary_pair:
        base_score = 0.30 * jaccard + 0.25 * sch_cov + 0.45 * pcb_cov
        if net_overlap is not None:
            confidence = round(0.65 * base_score + 0.35 * net_overlap, 3)
        else:
            confidence = round(base_score, 3)
    else:
        base_score = 0.45 * jaccard + 0.30 * sch_cov + 0.25 * pcb_cov
        if net_overlap is not None:
            confidence = round(0.75 * base_score + 0.25 * net_overlap, 3)
        else:
            confidence = round(base_score, 3)

    if not sch_des_all or not pcb_des:
        verdict = "inconclusive"
        summary = "原理图或 PCB 中未能提取到足够的器件位号，无法可靠判断对应关系。"
    elif confidence >= 0.65:
        verdict = "high_match"
        summary = (
            f"高度匹配（置信度 {confidence:.0%}）：共同位号 {len(matched_des)} 个，"
            f"原理图覆盖率 {sch_cov:.0%}、PCB 覆盖率 {pcb_cov:.0%}，该 PCB 基本确定对应此原理图。"
        )
    elif confidence >= 0.30:
        verdict = "partial_match"
        summary = (
            f"部分匹配（置信度 {confidence:.0%}）：共同位号 {len(matched_des)} 个，"
            f"可能是同系列改版、多页原理图缺失或局部电路复用。"
        )
    else:
        verdict = "mismatch"
        summary = (
            f"不匹配（置信度 {confidence:.0%}）：共同位号仅 {len(matched_des)} 个，"
            f"该 PCB 大概率不对应此原理图。"
        )

    sheet_breakdown = []
    for s in sch_sigs:
        s_des = set(s.get("designators", []))
        s_match = sorted(s_des & pcb_des)
        sheet_breakdown.append(
            {
                "schematic": s.get("name", ""),
                "format": s.get("format", ""),
                "designator_count": len(s_des),
                "matched_in_pcb": len(s_match),
                "coverage_in_pcb": round(len(s_match) / len(s_des), 3) if s_des else 0.0,
            }
        )

    return {
        "pcb": pcb_sig.get("name", ""),
        "pcb_format": pcb_sig.get("format", ""),
        "verdict": verdict,
        "confidence": confidence,
        "summary": summary,
        "metrics": {
            "sch_designator_count": len(sch_des_all),
            "pcb_designator_count": len(pcb_des),
            "matched_designator_count": len(matched_des),
            "jaccard": round(jaccard, 3),
            "sch_coverage": round(sch_cov, 3),
            "pcb_coverage": round(pcb_cov, 3),
            "pcb_net_count": len(pcb_nets),
            "matched_net_count": len(matched_nets),
        },
        "matched_designators": matched_des[:60],
        "sch_only_designators": sch_only[:40],
        "pcb_only_designators": pcb_only[:40],
        "footprint_mismatches": fp_mismatches[:30],
        "sheets": sheet_breakdown,
    }


def match_sch_pcb_files(sch_paths: list[str | Path], pcb_path: str | Path) -> dict[str, Any]:
    """Compare one or more standalone .SCH files against a standalone .PCB file."""
    sch_sigs = []
    for sp in sch_paths:
        p = Path(sp)
        sch_sigs.append(extract_sch_signature(p.read_bytes(), name=p.name))
    pp = Path(pcb_path)
    pcb_sig = extract_pcb_signature(pp.read_bytes(), name=pp.name)
    return compare_sch_pcb_signatures(sch_sigs, pcb_sig)


def match_ddb_sch_pcb(ddb_path: str | Path) -> dict[str, Any]:
    """Inspect a .DDB database and determine whether its PCB(s) correspond to its Schematic(s)."""
    src = Path(ddb_path).resolve()
    with tempfile.TemporaryDirectory(prefix="protel_match_") as td:
        items = extract_ddb_documents(src, td)
        sch_sigs: list[dict[str, Any]] = []
        pcb_sigs: list[dict[str, Any]] = []
        for it in items:
            lname = it["name"].lower()
            raw = Path(it["output_path"]).read_bytes()
            if lname.endswith(".sch"):
                sch_sigs.append(extract_sch_signature(raw, name=it["virtual_path"]))
            elif lname.endswith(".pcb"):
                pcb_sigs.append(extract_pcb_signature(raw, name=it["virtual_path"]))

    comparisons = [compare_sch_pcb_signatures(sch_sigs, p) for p in pcb_sigs]
    return {
        "ddb_path": str(src),
        "schematic_count": len(sch_sigs),
        "pcb_count": len(pcb_sigs),
        "schematics": [
            {"name": s["name"], "format": s["format"], "designator_count": len(s["designators"])}
            for s in sch_sigs
        ],
        "comparisons": comparisons,
    }
