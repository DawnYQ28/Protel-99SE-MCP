"""Safe process detection and document launcher for Protel 99 SE (CLIENT99SE.exe)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from ..config import ProtelConfig, detect_protel_config


def get_protel_process_status() -> dict[str, Any]:
    """Check whether CLIENT99SE.exe is currently running on Windows."""
    try:
        proc = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq CLIENT99SE.exe", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        pids: list[int] = []
        for line in proc.stdout.splitlines():
            line = line.strip()
            if not line or "CLIENT99SE.exe" not in line.upper():
                continue
            parts = [p.strip('"') for p in line.split('","')]
            if len(parts) >= 2 and parts[1].isdigit():
                pids.append(int(parts[1]))
        return {"running": len(pids) > 0, "pids": pids}
    except Exception as exc:
        return {"running": False, "pids": [], "error": str(exc)}


def open_in_protel(
    file_path: str | Path,
    config: ProtelConfig | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Launch CLIENT99SE.exe to open a .ddb / .sch / .pcb / .net / .bas file."""
    cfg = config or detect_protel_config()
    target = Path(file_path).resolve()
    if not target.is_file():
        raise FileNotFoundError(f"Target file does not exist: {target}")
    if not cfg.is_installed:
        raise FileNotFoundError(f"CLIENT99SE.exe not found at: {cfg.client_exe}")

    cmd = [str(cfg.client_exe), str(target)]
    if dry_run:
        return {"launched": False, "dry_run": True, "command": cmd, "target": str(target)}

    proc = subprocess.Popen(cmd, cwd=str(cfg.install_dir))
    return {
        "launched": True,
        "dry_run": False,
        "pid": proc.pid,
        "command": cmd,
        "target": str(target),
    }
