"""FastAPI backend for TaskPilot with real-time SSE streaming."""

from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .agents import run_taskpilot
from .config import FRONTEND_DIR, OUTPUTS_DIR, settings
from .demos import DEMO_GOALS
from .llm import LLMError, MissingApiKeyError
from .tools import TOOL_DESCRIPTIONS

app = FastAPI(title="TaskPilot", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@dataclass
class RunState:
    run_id: str
    goal: str
    max_steps: int
    demo_mode: bool
    api_key: str | None = None
    started: bool = False
    stopped: bool = False
    events: list[tuple[str, dict[str, Any]]] = field(default_factory=list)


RUNS: dict[str, RunState] = {}


class CreateRunRequest(BaseModel):
    goal: str = Field(..., min_length=3, max_length=2000)
    max_steps: int = Field(default=10, ge=1, le=10)
    demo_mode: bool = Field(default=False)
    api_key: str | None = Field(default=None)


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "gemini_key_configured": bool(settings.gemini_api_key),
        "model": settings.gemini_model,
        "max_steps": settings.max_steps,
        "tools": [t["name"] for t in TOOL_DESCRIPTIONS],
    }


@app.get("/api/demos")
def list_demos() -> dict[str, Any]:
    return {"demos": DEMO_GOALS}


@app.post("/api/runs")
def create_run(payload: CreateRunRequest) -> dict[str, Any]:
    goal = payload.goal.strip()
    if len(goal) < 3:
        raise HTTPException(status_code=400, detail="Please enter a clear goal (at least 3 characters).")
    run_id = uuid.uuid4().hex[:12]
    RUNS[run_id] = RunState(
        run_id=run_id,
        goal=goal,
        max_steps=min(payload.max_steps, 10),
        demo_mode=payload.demo_mode,
        api_key=payload.api_key.strip() if payload.api_key else None,
    )
    return {"run_id": run_id, "stream_url": f"/api/runs/{run_id}/stream"}


@app.post("/api/runs/{run_id}/stop")
def stop_run(run_id: str) -> dict[str, Any]:
    run = RUNS.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found.")
    run.stopped = True
    return {"status": "stopping", "run_id": run_id}


def _format_sse(event_name: str, data: dict[str, Any]) -> str:
    return f"event: {event_name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@app.get("/api/runs/{run_id}/stream")
async def stream_run(run_id: str) -> StreamingResponse:
    run = RUNS.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found.")

    async def event_generator() -> AsyncIterator[str]:
        if run.started:
            for ev_name, ev_data in run.events:
                yield _format_sse(ev_name, ev_data)
            return

        run.started = True
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[tuple[str, dict[str, Any]] | None] = asyncio.Queue()

        def emit(event_name: str, data: dict[str, Any]) -> None:
            run.events.append((event_name, data))
            loop.call_soon_threadsafe(queue.put_nowait, (event_name, data))

        def worker() -> None:
            try:
                run_taskpilot(
                    goal=run.goal,
                    run_id=run.run_id,
                    emit=emit,
                    max_steps=run.max_steps,
                    demo_mode=run.demo_mode,
                    api_key_override=run.api_key,
                    stop_check=lambda: run.stopped,
                )
            except MissingApiKeyError as exc:
                emit("error", {"code": "MISSING_API_KEY", "message": str(exc)})
            except LLMError as exc:
                emit("error", {"code": "LLM_ERROR", "message": str(exc)})
            except Exception as exc:
                emit("error", {"code": "INTERNAL_ERROR", "message": f"Unexpected agent error: {exc}"})
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, None)

        task = asyncio.create_task(asyncio.to_thread(worker))

        try:
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                if item is None:
                    break
                ev_name, ev_data = item
                yield _format_sse(ev_name, ev_data)
        finally:
            if not task.done():
                run.stopped = True

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/files/{filename}")
def download_file(filename: str) -> FileResponse:
    safe_name = Path(filename).name
    target = (OUTPUTS_DIR / safe_name).resolve()
    if target.parent != OUTPUTS_DIR.resolve() or not target.exists():
        raise HTTPException(status_code=404, detail="File not found.")
    media_type = "text/markdown; charset=utf-8"
    if safe_name.endswith(".ics"):
        media_type = "text/calendar; charset=utf-8"
    elif safe_name.endswith(".eml"):
        media_type = "message/rfc822; charset=utf-8"
    return FileResponse(path=target, filename=safe_name, media_type=media_type)


if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/", response_class=HTMLResponse)
def serve_index() -> HTMLResponse:
    index_path = FRONTEND_DIR / "index.html"
    if not index_path.exists():
        return HTMLResponse("<h1>TaskPilot frontend not built yet.</h1>", status_code=200)
    return HTMLResponse(index_path.read_text(encoding="utf-8"))
