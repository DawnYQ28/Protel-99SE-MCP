"""Environment and binary interface probe for Layer C (32-bit Protel 99 SE in-process bridge)."""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Any

from ..config import ProtelConfig, detect_protel_config

MSVC_X86_CANDIDATES = (
    r"C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars32.bat",
    r"C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars32.bat",
    r"C:\Program Files\Microsoft Visual Studio\2022\Professional\VC\Auxiliary\Build\vcvars32.bat",
    r"C:\Program Files (x86)\Microsoft Visual Studio\2019\BuildTools\VC\Auxiliary\Build\vcvars32.bat",
)


def get_native_build_paths() -> dict[str, Path]:
    native_dir = Path(__file__).resolve().parent / "native"
    build_dir = native_dir / "build"
    return {
        "native_dir": native_dir,
        "build_dir": build_dir,
        "dll": build_dir / "ProtelMcpBridge.dll",
        "loader": build_dir / "ProtelBridgeLoader.exe",
        "ins": native_dir / "ProtelMcpBridge.ins",
        "build_script": native_dir / "build_x86.bat",
    }


def read_pe_exports(pe_path: str | Path) -> dict[str, Any]:
    """Read PE32/PE32+ export symbol names without external dependencies."""
    path = Path(pe_path)
    if not path.is_file():
        return {"exists": False, "exports": []}

    data = path.read_bytes()
    if len(data) < 0x40 or data[:2] != b"MZ":
        return {"exists": True, "valid_pe": False, "exports": []}

    pe_off = struct.unpack_from("<I", data, 0x3C)[0]
    machine, nsec = struct.unpack_from("<HH", data, pe_off + 4)
    opt_sz = struct.unpack_from("<H", data, pe_off + 20)[0]
    opt = pe_off + 24
    magic = struct.unpack_from("<H", data, opt)[0]
    dd_off = opt + (96 if magic == 0x10B else 112)
    exp_rva, _ = struct.unpack_from("<II", data, dd_off)

    sections = []
    soff = opt + opt_sz
    for i in range(nsec):
        _, vsz, vrva, rsz, rptr = struct.unpack_from("<8sIIII", data, soff + i * 40)
        sections.append((vrva, max(vsz, rsz), rptr))

    def r2o(rva: int) -> int | None:
        for vrva, sz, rptr in sections:
            if vrva <= rva < vrva + sz:
                return rptr + (rva - vrva)
        return None

    exports: list[str] = []
    if exp_rva:
        o = r2o(exp_rva)
        if o is not None:
            _, _, _, _, _, _, _nfuncs, nnames, _fn_rva, nm_rva, _ = struct.unpack_from("<IIHHIIIIIII", data, o)
            nm_o = r2o(nm_rva)
            if nm_o is not None:
                for i in range(nnames):
                    nr = struct.unpack_from("<I", data, nm_o + i * 4)[0]
                    no = r2o(nr)
                    if no is not None:
                        end = data.index(b"\x00", no)
                        exports.append(data[no:end].decode("latin1", errors="replace"))

    return {
        "exists": True,
        "valid_pe": True,
        "arch": "x86" if machine == 0x14C else ("x64" if machine == 0x8664 else hex(machine)),
        "export_count": len(exports),
        "exports": exports,
    }


def probe_layer_c_readiness(config: ProtelConfig | None = None) -> dict[str, Any]:
    """Check whether Layer C 32-bit bridge is built, deployed, or ready to attach."""
    cfg = config or detect_protel_config()
    vcvars32 = next((p for p in MSVC_X86_CANDIDATES if Path(p).is_file()), None)
    pe_info = read_pe_exports(cfg.client_exe) if cfg.is_installed else {"exists": False, "exports": []}
    paths = get_native_build_paths()

    built_dll = paths["dll"].is_file()
    built_loader = paths["loader"].is_file()
    deployed_in_system = (cfg.system_dir / "ProtelMcpBridge.dll").is_file() and (cfg.system_dir / "ProtelMcpBridge.ins").is_file()

    if deployed_in_system:
        status = "deployed_in_system"
    elif built_dll and built_loader:
        status = "built_ready_to_attach"
    else:
        status = "scaffold_ready_not_built"

    return {
        "protel_installed": cfg.is_installed,
        "client_exe": str(cfg.client_exe),
        "client_arch": pe_info.get("arch"),
        "client_api_export_count": pe_info.get("export_count", 0),
        "sample_client_api_exports": pe_info.get("exports", [])[:12],
        "msvc_x86_available": vcvars32 is not None,
        "vcvars32_path": vcvars32,
        "bridge_built": built_dll and built_loader,
        "built_dll_path": str(paths["dll"]),
        "built_loader_path": str(paths["loader"]),
        "bridge_deployed_in_system": deployed_in_system,
        "pipe_name": cfg.pipe_name,
        "status": status,
    }
