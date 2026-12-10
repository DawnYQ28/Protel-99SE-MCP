"""Parser for Protel 99 SE System/*.ins server command definitions."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_EDITOR_NAME_RE = re.compile(r"^\s*EditorName\s+'([^']+)'", re.IGNORECASE)
_EDITOR_DESC_RE = re.compile(r"^\s*EditorDescription\s+'([^']*)'", re.IGNORECASE)
_CMD_RE = re.compile(
    r"^\s*EditorCommand\s+'([^']+)'\s+'([^']*)'\s+'([^']*)'",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class InsCommand:
    server: str
    command: str
    process: str
    description: str
    ins_file: str

    @property
    def full_name(self) -> str:
        return f"{self.server}:{self.process or self.command}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "server": self.server,
            "command": self.command,
            "process": self.process,
            "full_name": self.full_name,
            "description": self.description,
            "ins_file": self.ins_file,
        }


def _read_ins_text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    # Localized Protel 99 SE .ins files may mix GBK/GB18030 Chinese descriptions with
    # legacy single-byte symbols (e.g. 0xA9 copyright sign in header comments).
    # Decode line-by-line so one stray byte never forces the whole file to latin1.
    decoded_lines: list[str] = []
    for raw_line in raw.splitlines(keepends=True):
        try:
            decoded_lines.append(raw_line.decode("gb18030"))
        except UnicodeDecodeError:
            decoded_lines.append(raw_line.decode("gb18030", errors="replace"))
    return "".join(decoded_lines)


def load_ins_catalog(system_dir: str | Path) -> list[InsCommand]:
    """Load all EditorCommand entries from Protel 99 SE System/*.ins files."""
    sys_path = Path(system_dir)
    if not sys_path.is_dir():
        return []

    commands: list[InsCommand] = []
    seen: set[tuple[str, str]] = set()
    for ins_path in sorted(sys_path.glob("*.ins"), key=lambda p: p.name.lower()):
        text = _read_ins_text(ins_path)
        server = ins_path.stem
        for line in text.splitlines():
            m_name = _EDITOR_NAME_RE.match(line)
            if m_name:
                server = m_name.group(1).strip()
                continue
            m_cmd = _CMD_RE.match(line)
            if m_cmd:
                cmd, proc, desc = m_cmd.group(1).strip(), m_cmd.group(2).strip(), m_cmd.group(3).strip()
                key = (server.lower(), (proc or cmd).lower())
                if key in seen:
                    continue
                seen.add(key)
                commands.append(
                    InsCommand(
                        server=server,
                        command=cmd,
                        process=proc or cmd,
                        description=desc,
                        ins_file=ins_path.name,
                    )
                )
    return commands


def search_ins_commands(
    system_dir: str | Path,
    query: str = "",
    server: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Search official Protel 99 SE Server:Process commands by keyword or server."""
    catalog = load_ins_catalog(system_dir)
    q = query.strip().lower()
    srv = server.strip().lower() if server else None
    results: list[dict[str, Any]] = []
    for item in catalog:
        if srv and item.server.lower() != srv:
            continue
        if q:
            hay = f"{item.server} {item.command} {item.process} {item.description}".lower()
            if q not in hay:
                continue
        results.append(item.to_dict())
        if len(results) >= max(1, limit):
            break
    return results
