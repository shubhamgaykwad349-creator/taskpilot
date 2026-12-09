"""GET /api/health — reports API configuration and available tools."""

from __future__ import annotations

from typing import Any

from backend.asgi_utils import ASGIReceive, ASGISend, send_cors_preflight, send_json
from backend.config import settings
from backend.tools import TOOL_DESCRIPTIONS


async def app(scope: dict[str, Any], receive: ASGIReceive, send: ASGISend) -> None:
    if scope.get("type") != "http":
        return
    if scope.get("method") == "OPTIONS":
        await send_cors_preflight(send)
        return
    await send_json(
        send,
        200,
        {
            "status": "ok",
            "gemini_key_configured": bool(settings.gemini_api_key),
            "model": settings.gemini_model,
            "max_steps": settings.max_steps,
            "tools": [t["name"] for t in TOOL_DESCRIPTIONS],
        },
    )
