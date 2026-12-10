"""Configuration and installation path detection for Protel 99 SE."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


DEFAULT_PROTEL_CANDIDATES = (
    r"D:\Protel",
    r"C:\Program Files (x86)\Design Explorer 99 SE",
    r"C:\Program Files\Design Explorer 99 SE",
    r"D:\Design Explorer 99 SE",
)


@dataclass(frozen=True)
class ProtelConfig:
    install_dir: Path
    client_exe: Path
    system_dir: Path
    examples_dir: Path
    library_dir: Path
    pipe_name: str = r"\\.\pipe\Protel99SE_MCP_Bridge"

    @property
    def is_installed(self) -> bool:
        return self.client_exe.is_file()

    def to_dict(self) -> dict:
        return {
            "install_dir": str(self.install_dir),
            "client_exe": str(self.client_exe),
            "system_dir": str(self.system_dir),
            "examples_dir": str(self.examples_dir),
            "library_dir": str(self.library_dir),
            "is_installed": self.is_installed,
            "pipe_name": self.pipe_name,
        }


def detect_protel_config(install_dir: str | Path | None = None) -> ProtelConfig:
    """Resolve Protel 99 SE installation directory from explicit arg, env, or defaults."""
    candidates: list[Path] = []
    if install_dir:
        candidates.append(Path(install_dir))
    env_dir = os.environ.get("PROTEL99SE_DIR")
    if env_dir:
        candidates.append(Path(env_dir))
    candidates.extend(Path(p) for p in DEFAULT_PROTEL_CANDIDATES)

    chosen = candidates[0]
    for cand in candidates:
        if (cand / "CLIENT99SE.exe").is_file() or (cand / "Client99SE.exe").is_file():
            chosen = cand
            break

    exe = chosen / "CLIENT99SE.exe"
    if not exe.is_file() and (chosen / "Client99SE.exe").is_file():
        exe = chosen / "Client99SE.exe"

    return ProtelConfig(
        install_dir=chosen,
        client_exe=exe,
        system_dir=chosen / "System",
        examples_dir=chosen / "Examples",
        library_dir=chosen / "Library",
        pipe_name=os.environ.get("PROTEL99SE_BRIDGE_PIPE", r"\\.\pipe\Protel99SE_MCP_Bridge"),
    )
