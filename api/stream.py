"""POST /api/stream — stateless SSE streaming endpoint for TaskPilot agents."""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

from backend.agents import run_taskpilot
from backend.asgi_utils import (
    ASGIReceive,
    ASGISend,
    CORS_HEADERS,
    format_sse,
    read_body,
    send_cors_preflight,
    send_json,
)
from backend.llm import LLMError, MissingApiKeyError


async def app(scope: dict[str, Any], receive: ASGIReceive, send: ASGISend) -> None:
    if scope.get("type") != "http":
        return
    method = scope.get("method", "GET").upper()
    if method == "OPTIONS":
        await send_cors_preflight(send)
        return
    if method != "POST":
        await send_json(send, 405, {"detail": "Method not allowed. Use POST /api/stream."})
        return

    raw_body = await read_body(receive)
    try:
        payload = json.loads(raw_body.decode("utf-8") or "{}")
    except Exception:
        await send_json(send, 400, {"detail": "Invalid JSON body."})
        return

    goal = str(payload.get("goal", "")).strip()
    if len(goal) < 3 or len(goal) > 2000:
        await send_json(send, 400, {"detail": "Please enter a goal between 3 and 2000 characters."})
        return

    try:
        max_steps = max(1, min(int(payload.get("max_steps", 10) or 10), 10))
    except (TypeError, ValueError):
        max_steps = 10
    demo_mode = bool(payload.get("demo_mode", False))
    api_key = str(payload.get("api_key") or "").strip() or None
    run_id = uuid.uuid4().hex[:12]

    await send(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [
                (b"content-type", b"text/event-stream; charset=utf-8"),
                (b"cache-control", b"no-cache, no-transform"),
                (b"connection", b"keep-alive"),
                (b"x-accel-buffering", b"no"),
                *CORS_HEADERS,
            ],
        }
    )

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[tuple[str, dict[str, Any]] | None] = asyncio.Queue()
    stop_flag = {"stopped": False}

    def emit(event_name: str, data: dict[str, Any]) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, (event_name, data))

    def worker() -> None:
        try:
            run_taskpilot(
                goal=goal,
                run_id=run_id,
                emit=emit,
                max_steps=max_steps,
                demo_mode=demo_mode,
                api_key_override=api_key,
                stop_check=lambda: stop_flag["stopped"],
            )
        except MissingApiKeyError as exc:
            emit("error", {"code": "MISSING_API_KEY", "message": str(exc)})
        except LLMError as exc:
            emit("error", {"code": "LLM_ERROR", "message": str(exc)})
        except Exception as exc:
            emit("error", {"code": "INTERNAL_ERROR", "message": f"Unexpected agent error: {exc}"})
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, None)

    worker_task = asyncio.create_task(asyncio.to_thread(worker))

    try:
        while True:
            try:
                item = await asyncio.wait_for(queue.get(), timeout=15.0)
            except asyncio.TimeoutError:
                await send({"type": "http.response.body", "body": b": keepalive\n\n", "more_body": True})
                continue
            if item is None:
                break
            ev_name, ev_data = item
            await send({"type": "http.response.body", "body": format_sse(ev_name, ev_data), "more_body": True})
        await send({"type": "http.response.body", "body": b"", "more_body": False})
    except Exception:
        stop_flag["stopped"] = True
    finally:
        if not worker_task.done():
            stop_flag["stopped"] = True
