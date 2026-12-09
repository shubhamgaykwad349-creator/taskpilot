"""Unit and API integration tests for TaskPilot."""

from __future__ import annotations

import json
import unittest

from fastapi.testclient import TestClient

from backend.main import app
from backend.tools import execute_tool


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


class TestAPIAndSSE(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_health_and_demos(self) -> None:
        health = self.client.get("/api/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json()["status"], "ok")

        demos = self.client.get("/api/demos")
        self.assertEqual(demos.status_code, 200)
        self.assertEqual(len(demos.json()["demos"]), 3)

    def test_missing_api_key_returns_clean_sse_error(self) -> None:
        from unittest.mock import patch
        from backend.config import Settings

        with patch.object(Settings, "gemini_api_key", new=""):
            run_res = self.client.post(
                "/api/runs",
                json={"goal": "Plan a Goa trip under 15000", "demo_mode": False},
            )
            self.assertEqual(run_res.status_code, 200)
            stream_url = run_res.json()["stream_url"]
            with self.client.stream("GET", stream_url) as resp:
                body = "".join(resp.iter_text())
        self.assertIn("event: error", body)
        self.assertIn("MISSING_API_KEY", body)

    def test_demo_goa_end_to_end_sse_and_download(self) -> None:
        demos = self.client.get("/api/demos").json()["demos"]
        goa_goal = demos[0]["goal"]
        run_res = self.client.post(
            "/api/runs",
            json={"goal": goa_goal, "demo_mode": True, "max_steps": 10},
        )
        self.assertEqual(run_res.status_code, 200)
        stream_url = run_res.json()["stream_url"]

        with self.client.stream("GET", stream_url) as resp:
            raw_sse = "".join(resp.iter_text())

        self.assertIn("event: plan", raw_sse)
        self.assertIn("event: adaptation", raw_sse)
        self.assertIn("event: critic", raw_sse)
        self.assertIn("event: deliverable", raw_sse)
        self.assertIn("event: done", raw_sse)

        # Extract download_url from deliverable event
        download_url = None
        for block in raw_sse.split("\n\n"):
            if "event: deliverable" in block:
                for line in block.splitlines():
                    if line.startswith("data: "):
                        download_url = json.loads(line[6:])["download_url"]
        self.assertIsNotNone(download_url)
        dl_res = self.client.get(download_url)
        self.assertEqual(dl_res.status_code, 200)
        self.assertIn("Goa", dl_res.text)

    def test_stateless_post_stream_endpoint_and_vercel_entrypoint(self) -> None:
        from pathlib import Path

        pyproject = Path(__file__).resolve().parent.parent / "pyproject.toml"
        self.assertIn('entrypoint = "backend.main:app"', pyproject.read_text(encoding="utf-8"))
        demos = self.client.get("/api/demos").json()["demos"]
        with self.client.stream(
            "POST",
            "/api/stream",
            json={"goal": demos[0]["goal"], "demo_mode": True, "max_steps": 10},
        ) as resp:
            self.assertEqual(resp.status_code, 200)
            raw_sse = "".join(resp.iter_text())
        self.assertIn("event: plan", raw_sse)
        self.assertIn("event: adaptation", raw_sse)
        self.assertIn("event: critic", raw_sse)
        self.assertIn("event: done", raw_sse)


if __name__ == "__main__":
    unittest.main()
