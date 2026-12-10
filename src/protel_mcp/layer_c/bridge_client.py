"""Named Pipe client for communicating with the optional Layer C 32-bit in-process bridge."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from ..config import ProtelConfig, detect_protel_config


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
    req = json.dumps({"action": action, "params": params or {}}, ensure_ascii=False) + "\n"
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
            error="Layer C 插件桥未运行（尚未编译部署 ProtelMcpBridge.dll 或 Protel 99 SE 未启动）。请先使用 Layer A/B，或按 layer_c/native 说明部署。",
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
