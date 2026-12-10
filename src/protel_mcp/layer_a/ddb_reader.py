"""Pure-Python Protel 99 SE .DDB (Microsoft Jet 3.5/4.0) reader and extractor."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from access_parser import AccessParser

_SYSTEM_EDITORS = {
    "",
    "Workgroup",
    "RecycleBin",
    "Members",
    "Member",
    "Sessions",
    "Session",
    "Permissions",
    "Permission",
    None,
}


@dataclass
class DdbDocument:
    item_id: int
    parent_id: int
    name: str
    virtual_path: str
    editor: str
    size: int
    data_length: int
    is_folder: bool
    created: str = ""
    modified: str = ""
    description: str = ""
    format_hint: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "item_id": self.item_id,
            "parent_id": self.parent_id,
            "name": self.name,
            "virtual_path": self.virtual_path,
            "editor": self.editor,
            "size": self.size,
            "data_length": self.data_length,
            "is_folder": self.is_folder,
            "created": self.created,
            "modified": self.modified,
            "description": self.description,
            "format_hint": self.format_hint,
        }


@dataclass
class DdbInspection:
    path: str
    file_size: int
    tables: list[str]
    documents: list[DdbDocument] = field(default_factory=list)
    summary: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "file_size": self.file_size,
            "tables": self.tables,
            "summary": self.summary,
            "documents": [doc.to_dict() for doc in self.documents],
        }


def _detect_format_hint(data: bytes | None, editor: str) -> str:
    if not data:
        return "folder" if editor == "Folder" else "empty"
    head = data[:96]
    if b"Schematic Capture Ascii File" in head:
        return "sch_ascii"
    if b"Schematic Capture Binary File" in head:
        return "sch_binary"
    if b"PCB 4.0 Binary File" in head or b"PCB 3.0 Binary File" in head:
        return "pcb_binary"
    if b"PCB 4.0 ASCII File" in head or b"|RECORD=Board|" in head:
        return "pcb_ascii"
    if b"PCB 4.0 Binary Library" in head:
        return "pcblib_binary"
    if b"Schematic Library" in head or head.startswith(b"KProtel for Windows"):
        return "schlib_binary"
    # Check if mostly printable ASCII
    sample = data[:256]
    printable = sum(1 for b in sample if 9 <= b <= 13 or 32 <= b <= 126)
    if sample and printable / len(sample) > 0.85:
        return "text"
    return "binary"


def _open_ddb_items(ddb_path: Path) -> tuple[list[str], dict[str, list[Any]]]:
    if not ddb_path.is_file():
        raise FileNotFoundError(f"DDB file not found: {ddb_path}")

    # access_parser emits noisy warnings for MSysObjects chunks in Jet 3.5; suppress them cleanly.
    prev_level = logging.root.manager.disable
    logging.disable(logging.ERROR)
    try:
        parser = AccessParser(str(ddb_path))
        tables = sorted(parser.catalog.keys())
        if "Items" not in parser.catalog:
            raise ValueError(f"Not a valid Protel 99 SE DDB (missing 'Items' table): {ddb_path}")
        items = parser.parse_table("Items")
    finally:
        logging.disable(prev_level)
    return tables, items


def _build_paths(ids: list[int], parents: list[int], names: list[str]) -> dict[int, str]:
    id_to_parent = {i: p for i, p in zip(ids, parents)}
    id_to_name = {i: (n or "") for i, n in zip(ids, names)}
    cache: dict[int, str] = {}

    def resolve(item_id: int, depth: int = 0) -> str:
        if item_id in cache:
            return cache[item_id]
        if depth > 64 or item_id not in id_to_name:
            return ""
        name = id_to_name[item_id]
        if name in ("root", "rootparent", ""):
            cache[item_id] = ""
            return ""
        parent = id_to_parent.get(item_id, item_id)
        if parent == item_id:
            cache[item_id] = name
            return name
        prefix = resolve(parent, depth + 1)
        full = f"{prefix}/{name}" if prefix else name
        cache[item_id] = full
        return full

    for item_id in ids:
        resolve(item_id)
    return cache


def inspect_ddb(ddb_path: str | Path, include_system: bool = False) -> DdbInspection:
    """Inspect a Protel 99 SE .DDB database without opening Protel."""
    path = Path(ddb_path).resolve()
    tables, items = _open_ddb_items(path)

    ids = items.get("ID", [])
    parents = items.get("ParentID", [])
    names = items.get("Name", [])
    editors = items.get("EditorName", [])
    sizes = items.get("Size", [])
    datas = items.get("Data", [])
    created_list = items.get("Created", [])
    modified_list = items.get("Modified", [])
    desc_list = items.get("Description", [])

    vpaths = _build_paths(ids, parents, names)
    docs: list[DdbDocument] = []
    counts: dict[str, int] = {}

    for idx in range(len(ids)):
        editor = str(editors[idx]) if editors[idx] is not None else ""
        if not include_system and editor in _SYSTEM_EDITORS:
            continue
        raw = datas[idx]
        raw_bytes = bytes(raw) if isinstance(raw, (bytes, bytearray)) else None
        is_folder = editor == "Folder"
        hint = _detect_format_hint(raw_bytes, editor)
        doc = DdbDocument(
            item_id=int(ids[idx]),
            parent_id=int(parents[idx]) if parents[idx] is not None else 0,
            name=str(names[idx] or ""),
            virtual_path=vpaths.get(int(ids[idx]), str(names[idx] or "")),
            editor=editor,
            size=int(sizes[idx] or 0),
            data_length=len(raw_bytes) if raw_bytes is not None else 0,
            is_folder=is_folder,
            created=str(created_list[idx] or "") if idx < len(created_list) else "",
            modified=str(modified_list[idx] or "") if idx < len(modified_list) else "",
            description=str(desc_list[idx] or "") if idx < len(desc_list) else "",
            format_hint=hint,
        )
        docs.append(doc)
        key = editor or "Unknown"
        counts[key] = counts.get(key, 0) + 1

    docs.sort(key=lambda d: (d.virtual_path.lower(), d.item_id))
    return DdbInspection(
        path=str(path),
        file_size=path.stat().st_size,
        tables=tables,
        documents=docs,
        summary=counts,
    )


def _sanitize_rel_path(vpath: str) -> Path:
    parts = []
    for part in vpath.replace("\\", "/").split("/"):
        cleaned = re.sub(r'[<>:"|?*]', "_", part).strip()
        if cleaned and cleaned not in (".", ".."):
            parts.append(cleaned)
    return Path(*parts) if parts else Path("unnamed.bin")


def extract_ddb_documents(
    ddb_path: str | Path,
    output_dir: str | Path,
    name_filter: str | None = None,
    editor_filter: str | None = None,
) -> list[dict[str, Any]]:
    """Extract embedded documents from a .DDB file to output_dir."""
    path = Path(ddb_path).resolve()
    out_root = Path(output_dir).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    _, items = _open_ddb_items(path)
    ids = items.get("ID", [])
    parents = items.get("ParentID", [])
    names = items.get("Name", [])
    editors = items.get("EditorName", [])
    datas = items.get("Data", [])
    vpaths = _build_paths(ids, parents, names)

    extracted: list[dict[str, Any]] = []
    for idx in range(len(ids)):
        editor = str(editors[idx]) if editors[idx] is not None else ""
        if editor in _SYSTEM_EDITORS or editor == "Folder":
            continue
        raw = datas[idx]
        if not isinstance(raw, (bytes, bytearray)) or len(raw) == 0:
            continue
        name = str(names[idx] or "")
        vpath = vpaths.get(int(ids[idx]), name)
        if name_filter and name_filter.lower() not in vpath.lower():
            continue
        if editor_filter and editor.lower() != editor_filter.lower():
            continue

        rel = _sanitize_rel_path(vpath)
        dest = (out_root / rel).resolve()
        # Prevent path traversal outside output_dir
        if out_root not in dest.parents and dest != out_root:
            raise ValueError(f"Unsafe extracted path blocked: {vpath}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        raw_bytes = bytes(raw)
        dest.write_bytes(raw_bytes)
        extracted.append(
            {
                "item_id": int(ids[idx]),
                "name": name,
                "virtual_path": vpath,
                "editor": editor,
                "format_hint": _detect_format_hint(raw_bytes, editor),
                "bytes": len(raw_bytes),
                "output_path": str(dest),
            }
        )
    return extracted
