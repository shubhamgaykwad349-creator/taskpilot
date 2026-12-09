"""Unit and ASGI integration tests for TaskPilot (framework-free)."""

from __future__ import annotations

import asyncio
import json
import unittest
from typing import Any
from unittest.mock import patch

from api.demos import app as demos_app
from api.health import app as health_app
from api.stream import app as stream_app
from backend.config import Settings
from backend.tools import execute_tool
from server import app as local_app


async def _call_asgi(
    asgi_app: Any,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
) -> tuple[int, dict[str, str], str]:
    raw_body = json.dumps(body).encode("utf-8") if body is not None else b""
    sent_body = False
    status_code = 500
    resp_headers: dict[str, str] = {}
    chunks: list[bytes] = []

    async def receive() -> dict[str, Any]:
        nonlocal sent_body
        if not sent_body:
            sent_body = True
            return {"type": "http.request", "body": raw_body, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        nonlocal status_code, resp_headers
        if message["type"] == "http.response.start":
            status_code = int(message["status"])
            resp_headers = {k.decode().lower(): v.decode() for k, v in message.get("headers", [])}
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "method": method,
        "path": path,
        "headers": [(b"content-type", b"application/json")],
    }
    await asgi_app(scope, receive, send)
    return status_code, resp_headers, b"".join(chunks).decode("utf-8")


class TestTools(unittest.TestCase):
    def test_calculator_budget_violation_and_pass(self) -> None:
        over = execute_tool(
            "calculator",
            {
                "currency": "INR",
                "budget_limit": 15000,
                "items": [
                    {"name": "Flight", "cost": 9000},
                    {"name": "Hotel", "cost": 7500},
                ],
            },
        )
        self.assertTrue(over["ok"])
        self.assertFalse(over["data"]["within_budget"])
        self.assertEqual(over["data"]["overspend"], 1500.0)

        under = execute_tool(
            "calculator",
            {
                "currency": "INR",
                "budget_limit": 15000,
                "items": [
                    {"name": "Bus", "cost": 3200},
                    {"name": "Hostel", "cost": 2800},
                ],
            },
        )
        self.assertTrue(under["ok"])
        self.assertTrue(under["data"]["within_budget"])
        self.assertEqual(under["data"]["remaining"], 9000.0)

    def test_calculator_blocks_unsafe_eval(self) -> None:
        res = execute_tool("calculator", {"expression": "__import__('os').system('echo hi')"})
        self.assertFalse(res["ok"])

    def test_datetime_next_weekend(self) -> None:
        res = execute_tool("datetime_tool", {"action": "next_weekend", "days": 3})
        self.assertTrue(res["ok"])
        self.assertEqual(len(res["data"]["days"]), 3)

    def test_write_markdown_and_draft_communication(self) -> None:
        md = execute_tool(
            "write_markdown_file",
            {"filename": "test_plan.md", "title": "Test Plan", "content": "Hello **Goa**"},
            run_id="unit1234",
        )
        self.assertTrue(md["ok"])
        self.assertTrue(md["data"]["filename"].endswith(".md"))

        cal = execute_tool(
            "draft_communication",
            {
                "kind": "calendar",
                "subject": "Goa Trip",
                "body": "Pack sunscreen",
                "start_datetime": "2026-12-18T07:00",
                "end_datetime": "2026-12-20T20:00",
                "location": "Goa",
            },
            run_id="unit1234",
        )
        self.assertTrue(cal["ok"])
        self.assertTrue(cal["data"]["filename"].endswith(".ics"))
        self.assertIn("BEGIN:VCALENDAR", cal["data"]["file_content"])


class TestVercelASGIAndSSE(unittest.TestCase):
    def test_health_demos_and_static_public(self) -> None:
        code, _, body = asyncio.run(_call_asgi(health_app, "GET", "/api/health"))
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["status"], "ok")

        code, _, demos_body = asyncio.run(_call_asgi(demos_app, "GET", "/api/demos"))
        self.assertEqual(code, 200)
        self.assertEqual(len(json.loads(demos_body)["demos"]), 3)

        code, _, index_body = asyncio.run(_call_asgi(local_app, "GET", "/"))
        self.assertEqual(code, 200)
        self.assertIn("TaskPilot", index_body)
        self.assertIn('href="/styles.css"', index_body)
        self.assertIn('src="/app.js"', index_body)

    def test_missing_api_key_returns_clean_sse_error(self) -> None:
        with patch.object(Settings, "gemini_api_key", new=""):
            code, _, body = asyncio.run(
                _call_asgi(
                    stream_app,
                    "POST",
                    "/api/stream",
                    {"goal": "Plan a Goa trip under 15000", "demo_mode": False},
                )
            )
        self.assertEqual(code, 200)
        self.assertIn("event: error", body)
        self.assertIn("MISSING_API_KEY", body)

    def test_demo_goa_end_to_end_sse_stream(self) -> None:
        _, _, demos_body = asyncio.run(_call_asgi(demos_app, "GET", "/api/demos"))
        goa_goal = json.loads(demos_body)["demos"][0]["goal"]

        code, headers, raw_sse = asyncio.run(
            _call_asgi(
                stream_app,
                "POST",
                "/api/stream",
                {"goal": goa_goal, "demo_mode": True, "max_steps": 10},
            )
        )
        self.assertEqual(code, 200)
        self.assertIn("text/event-stream", headers["content-type"])
        self.assertIn("event: plan", raw_sse)
        self.assertIn("event: adaptation", raw_sse)
        self.assertIn("event: critic", raw_sse)
        self.assertIn("event: deliverable", raw_sse)
        self.assertIn("event: draft", raw_sse)
        self.assertIn("event: done", raw_sse)


if __name__ == "__main__":
    unittest.main()
