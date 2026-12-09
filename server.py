"""Unified local ASGI server for TaskPilot (serves public/ static files and api/*.py routes)."""

from __future__ import annotations

import mimetypes
from pathlib import Path
from typing import Any

import uvicorn

from api.demos import app as demos_app
from api.health import app as health_app
from api.stream import app as stream_app
from backend.asgi_utils import ASGIReceive, ASGISend, send_json
from backend.config import OUTPUTS_DIR, settings

PUBLIC_DIR = Path(__file__).resolve().parent / "public"


async def _serve_file(send: ASGISend, file_path: Path, download_name: str | None = None) -> None:
    if not file_path.exists() or not file_path.is_file():
        await send_json(send, 404, {"detail": "Not found"})
        return
    mime, _ = mimetypes.guess_type(str(file_path))
    content_type = mime or "application/octet-stream"
    if file_path.suffix == ".md":
        content_type = "text/markdown; charset=utf-8"
    elif file_path.suffix == ".ics":
        content_type = "text/calendar; charset=utf-8"
    elif file_path.suffix == ".eml":
        content_type = "message/rfc822; charset=utf-8"
    elif content_type.startswith("text/") or content_type == "application/javascript":
        content_type = f"{content_type}; charset=utf-8"

    headers: list[tuple[bytes, bytes]] = [(b"content-type", content_type.encode("utf-8"))]
    if download_name:
        headers.append((b"content-disposition", f'attachment; filename="{download_name}"'.encode("utf-8")))

    data = file_path.read_bytes()
    await send({"type": "http.response.start", "status": 200, "headers": headers})
    await send({"type": "http.response.body", "body": data, "more_body": False})


async def app(scope: dict[str, Any], receive: ASGIReceive, send: ASGISend) -> None:
    if scope.get("type") != "http":
        return

    path = scope.get("path", "/")
    if path == "/api/health":
        await health_app(scope, receive, send)
        return
    if path == "/api/demos":
        await demos_app(scope, receive, send)
        return
    if path == "/api/stream":
        await stream_app(scope, receive, send)
        return
    if path.startswith("/api/files/"):
        safe_name = Path(path.removeprefix("/api/files/")).name
        target = (OUTPUTS_DIR / safe_name).resolve()
        if target.parent != OUTPUTS_DIR.resolve():
            await send_json(send, 404, {"detail": "File not found"})
            return
        await _serve_file(send, target, download_name=safe_name)
        return

    # Serve public/ static assets
    rel = "index.html" if path == "/" else path.lstrip("/")
    if rel.startswith("static/"):
        rel = rel.removeprefix("static/")
    candidate = (PUBLIC_DIR / rel).resolve()
    if candidate.parent != PUBLIC_DIR.resolve() and PUBLIC_DIR.resolve() not in candidate.parents:
        await send_json(send, 404, {"detail": "Not found"})
        return
    await _serve_file(send, candidate)


if __name__ == "__main__":
    uvicorn.run("server:app", host="127.0.0.1", port=settings.port, reload=False)
