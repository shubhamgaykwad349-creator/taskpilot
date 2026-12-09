"""GET /api/demos — returns curated reliable demo goals."""

from __future__ import annotations

from typing import Any

from backend.asgi_utils import ASGIReceive, ASGISend, send_cors_preflight, send_json
from backend.demos import DEMO_GOALS


async def app(scope: dict[str, Any], receive: ASGIReceive, send: ASGISend) -> None:
    if scope.get("type") != "http":
        return
    if scope.get("method") == "OPTIONS":
        await send_cors_preflight(send)
        return
    await send_json(send, 200, {"demos": DEMO_GOALS})
