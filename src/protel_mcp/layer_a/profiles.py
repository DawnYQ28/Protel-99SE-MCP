"""Design Profile loader/saver and built-in Protel 99 SE footprint geometry catalog."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


def get_profiles_dir() -> Path:
    """Return the built-in profiles directory at repo root (ProtelMCP/profiles)."""
    return Path(__file__).resolve().parents[3] / "profiles"


# Approximate body courtyard (width_mil, height_mil) for common Protel 99 SE footprints.
FOOTPRINT_COURTYARD_MIL: dict[str, tuple[float, float]] = {
    "0402": (90.0, 60.0),
    "0603": (120.0, 75.0),
    "0805": (150.0, 95.0),
    "1206": (200.0, 110.0),
    "TAN-A": (180.0, 110.0),
    "TAN-B": (200.0, 140.0),
    "SOD-123": (190.0, 95.0),
    "SMA": (240.0, 140.0),
    "SOT-23": (150.0, 140.0),
    "SOT-223": (310.0, 310.0),
    "AXIAL0.3": (380.0, 140.0),
    "AXIAL0.4": (480.0, 150.0),
    "AXIAL0.5": (580.0, 160.0),
    "DIODE0.4": (480.0, 150.0),
    "RAD0.1": (200.0, 140.0),
    "RAD0.2": (280.0, 180.0),
    "RAD0.3": (380.0, 220.0),
    "RB.2/.4": (380.0, 380.0),
    "RB.3/.6": (520.0, 520.0),
    "TO-92A": (220.0, 200.0),
    "TO-220": (440.0, 260.0),
    "XTAL1": (450.0, 220.0),
    "HC-49S": (480.0, 220.0),
    "SMD3225": (160.0, 130.0),
    "DIP-8": (420.0, 420.0),
    "DIP-14": (720.0, 420.0),
    "DIP-16": (820.0, 420.0),
    "DIP-20": (1020.0, 420.0),
    "DIP-28": (1420.0, 460.0),
    "DIP-40": (2020.0, 720.0),
    "SOP-8": (280.0, 260.0),
    "SOIC-8": (280.0, 260.0),
    "SOP-16": (460.0, 280.0),
    "SOIC-16": (460.0, 280.0),
    "LQFP-32": (420.0, 420.0),
    "LQFP-48": (480.0, 480.0),
    "LQFP-64": (580.0, 580.0),
    "LQFP-100": (760.0, 760.0),
    "QFN-24": (280.0, 280.0),
    "LGA-16": (260.0, 260.0),
    "B_3528": (200.0, 150.0),
    "SOD323": (140.0, 80.0),
    "SOD-323": (140.0, 80.0),
    "R0603": (120.0, 75.0),
    "0603A": (120.0, 75.0),
    "0805A": (150.0, 95.0),
    "1210": (180.0, 140.0),
    "1808": (240.0, 130.0),
    "5557-2P": (360.0, 260.0),
    "DIP04": (260.0, 360.0),
    "SO-8P": (280.0, 260.0),
    "SOIC8": (280.0, 260.0),
    "SO-16": (460.0, 280.0),
    "B0505S-1WR2": (460.0, 260.0),
    "B1205S-3WR3": (520.0, 300.0),
    "1117/3.3V": (310.0, 310.0),
    "HDR1X2": (240.0, 140.0),
    "HDR1X3": (340.0, 140.0),
    "HDR1X4": (440.0, 140.0),
    "HDR1X6": (640.0, 140.0),
    "HDR2X5": (540.0, 240.0),
}


def estimate_footprint_size_mil(footprint: str) -> tuple[float, float]:
    """Return estimated (width_mil, height_mil) courtyard for a footprint name."""
    fp = (footprint or "").strip().upper()
    if fp in FOOTPRINT_COURTYARD_MIL:
        return FOOTPRINT_COURTYARD_MIL[fp]
    # Pattern match HDR1X<N> / DIP-<N> / SOP-<N>
    m_hdr = re.match(r"HDR(\d+)X(\d+)", fp)
    if m_hdr:
        rows, cols = int(m_hdr.group(1)), int(m_hdr.group(2))
        return (cols * 100.0 + 60.0, rows * 100.0 + 60.0)
    m_dip = re.match(r"DIP[-_]?(\d+)", fp)
    if m_dip:
        pins = max(4, int(m_dip.group(1)))
        return ((pins / 2.0) * 100.0 + 60.0, 420.0 if pins <= 28 else 720.0)
    m_sop = re.match(r"(?:SOP|SOIC)[-_]?(\d+)", fp)
    if m_sop:
        pins = max(4, int(m_sop.group(1)))
        return ((pins / 2.0) * 50.0 + 80.0, 280.0)
    return (260.0, 180.0)


def list_profiles(profiles_dir: str | Path | None = None) -> list[dict[str, Any]]:
    """List available design profiles."""
    root = Path(profiles_dir) if profiles_dir else get_profiles_dir()
    if not root.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for fp in sorted(root.glob("*.json"), key=lambda p: p.name.lower()):
        try:
            data = json.loads(fp.read_text(encoding="utf-8"))
            out.append(
                {
                    "name": data.get("name", fp.stem),
                    "display_name": data.get("display_name", fp.stem),
                    "description": data.get("description", ""),
                    "path": str(fp.resolve()),
                }
            )
        except Exception:
            continue
    return out


def load_profile(name_or_path: str = "tht_standard", profiles_dir: str | Path | None = None) -> dict[str, Any]:
    """Load a design profile by preset name or JSON file path."""
    cand = Path(name_or_path)
    if cand.is_file():
        return json.loads(cand.read_text(encoding="utf-8"))
    root = Path(profiles_dir) if profiles_dir else get_profiles_dir()
    target = root / (name_or_path if name_or_path.endswith(".json") else f"{name_or_path}.json")
    if not target.is_file():
        available = [p["name"] for p in list_profiles(root)]
        raise FileNotFoundError(f"Profile '{name_or_path}' not found. Available: {available}")
    return json.loads(target.read_text(encoding="utf-8"))


def save_profile(profile_data: dict[str, Any], profiles_dir: str | Path | None = None) -> str:
    """Save a custom design profile JSON under profiles_dir."""
    name = str(profile_data.get("name", "")).strip()
    if not name or not re.match(r"^[A-Za-z0-9_\-]+$", name):
        raise ValueError("Profile 'name' must be non-empty alphanumeric/underscore/hyphen")
    root = Path(profiles_dir) if profiles_dir else get_profiles_dir()
    root.mkdir(parents=True, exist_ok=True)
    dest = root / f"{name}.json"
    dest.write_text(json.dumps(profile_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return str(dest.resolve())
