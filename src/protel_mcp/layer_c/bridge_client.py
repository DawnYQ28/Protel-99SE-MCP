"""Named Pipe client & on-demand 32-bit bridge attacher for Protel 99 SE Layer C."""

from __future__ import annotations

import json
import subprocess
import time
from dataclasses import dataclass
from typing import Any

from ..config import ProtelConfig, detect_protel_config
from ..layer_b.client_launcher import get_protel_process_status
from .probe import get_native_build_paths


@dataclass
class BridgeResponse:
    ok: bool
    status: str
    payload: dict[str, Any]
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "status": self.status,
            "payload": self.payload,
            "error": self.error,
        }


def send_bridge_command(
    action: str,
    params: dict[str, Any] | None = None,
    config: ProtelConfig | None = None,
) -> BridgeResponse:
    """Send a JSON-line request to the Layer C Named Pipe; degrade gracefully when not running."""
    cfg = config or detect_protel_config()
    # Keep top-level keys flat alongside params so minimal C++ parser extracts both seamlessly
    body: dict[str, Any] = {"action": action}
    if params:
        body.update(params)
        body["params"] = params
    req = json.dumps(body, ensure_ascii=False) + "\n"
    try:
        with open(cfg.pipe_name, "r+b", buffering=0) as pipe:
            pipe.write(req.encode("utf-8"))
            raw = pipe.readline()
        if not raw:
            return BridgeResponse(ok=False, status="empty_response", payload={}, error="Bridge returned empty response")
        data = json.loads(raw.decode("utf-8", errors="replace"))
        return BridgeResponse(
            ok=bool(data.get("ok", False)),
            status=str(data.get("status", "ok")),
            payload=data.get("payload", {}),
            error=str(data.get("error", "")),
        )
    except FileNotFoundError:
        return BridgeResponse(
            ok=False,
            status="bridge_not_running",
            payload={"pipe_name": cfg.pipe_name},
            error="Layer C 插件桥未运行（请先调用 protel_bridge_attach 附着到运行中的 CLIENT99SE.exe）。",
        )
    except OSError as exc:
        return BridgeResponse(
            ok=False,
            status="bridge_io_error",
            payload={"pipe_name": cfg.pipe_name},
            error=str(exc),
        )


def ping_bridge(config: ProtelConfig | None = None) -> dict[str, Any]:
    return send_bridge_command("ping", config=config).to_dict()


def attach_bridge(
    config: ProtelConfig | None = None,
    launch_if_needed: bool = False,
    wait_seconds: float = 12.0,
) -> dict[str, Any]:
    """Attach the compiled 32-bit ProtelMcpBridge.dll to a running CLIENT99SE.exe instance."""
    cfg = config or detect_protel_config()
    # 1. If already responding, return immediately
    existing = ping_bridge(cfg)
    if existing.get("ok"):
        return {"ok": True, "status": "already_attached", "ping": existing}

    paths = get_native_build_paths()
    if not paths["dll"].is_file() or not paths["loader"].is_file():
        return {
            "ok": False,
            "status": "native_not_built",
            "error": f"32-bit bridge binaries not found. Run: {paths['build_script']}",
        }

    # 2. Locate or optionally start CLIENT99SE.exe
    proc_info = get_protel_process_status()
    pids = proc_info.get("pids", [])
    launched_new = False
    if not pids:
        if not launch_if_needed:
            return {
                "ok": False,
                "status": "protel_not_running",
                "error": "CLIENT99SE.exe 未运行。请先启动 Protel 99 SE，或传入 launch_if_needed=True。",
            }
        if not cfg.is_installed:
            return {"ok": False, "status": "protel_not_installed", "error": f"CLIENT99SE.exe not found: {cfg.client_exe}"}
        p = subprocess.Popen([str(cfg.client_exe)], cwd=str(cfg.install_dir))
        launched_new = True
        pids = [p.pid]
        # Wait briefly for CLIENT99SE.exe main window & modules to initialize
        time.sleep(min(4.0, wait_seconds))

    target_pid = pids[0]
    res = subprocess.run(
        [str(paths["loader"]), str(target_pid), str(paths["dll"])],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    if res.returncode != 0:
        return {
            "ok": False,
            "status": "loader_failed",
            "pid": target_pid,
            "stdout": res.stdout.strip(),
            "stderr": res.stderr.strip(),
            "error": res.stderr.strip() or f"Loader exited with code {res.returncode}",
        }

    # 3. Poll Named Pipe until bridge responds
    deadline = time.monotonic() + max(2.0, wait_seconds)
    last_ping: dict[str, Any] = {}
    while time.monotonic() < deadline:
        last_ping = ping_bridge(cfg)
        if last_ping.get("ok"):
            return {
                "ok": True,
                "status": "attached",
                "pid": target_pid,
                "launched_new": launched_new,
                "loader_output": res.stdout.strip(),
                "ping": last_ping,
            }
        time.sleep(0.25)

    return {
        "ok": False,
        "status": "attach_timeout",
        "pid": target_pid,
        "loader_output": res.stdout.strip(),
        "last_ping": last_ping,
        "error": "DLL loaded but Named Pipe did not respond before timeout.",
    }
