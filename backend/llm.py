"""LLM abstraction: Live Gemini API (google-genai) + deterministic Demo Mode simulator."""

from __future__ import annotations

import json
import re
import time
from typing import Any

from google import genai
from google.genai import types

from .config import settings


class MissingApiKeyError(RuntimeError):
    """Raised when live Gemini mode is requested without an API key."""


class LLMError(RuntimeError):
    """Raised when Gemini API returns an error or invalid response."""


def _extract_json(text: str) -> dict[str, Any]:
    raw = (text or "").strip()
    if not raw:
        raise LLMError("Empty response from Gemini API.")
    # Strip markdown code fences if present
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw, re.IGNORECASE)
    if fenced:
        raw = fenced.group(1).strip()
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    # Fallback: find outermost JSON object
    start = raw.find("{")
    end = raw.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(raw[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
    raise LLMError(f"Could not parse JSON from Gemini response: {raw[:240]}")


class GeminiLLM:
    """Wrapper around Google GenAI SDK returning structured JSON dicts."""

    def __init__(self, api_key: str | None = None, model: str | None = None) -> None:
        self.api_key = (api_key or settings.gemini_api_key or "").strip()
        self.model = (model or settings.gemini_model or "gemini-3.5-flash-lite").strip()
        if not self.api_key:
            raise MissingApiKeyError(
                "GEMINI_API_KEY is not configured. Add it to your .env file (or provide a session key / enable Demo Mode)."
            )
        self.client = genai.Client(api_key=self.api_key)

    def generate_json(self, system_prompt: str, user_prompt: str, temperature: float = 0.2) -> dict[str, Any]:
        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                response = self.client.models.generate_content(
                    model=self.model,
                    contents=user_prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=system_prompt,
                        temperature=temperature,
                        response_mime_type="application/json",
                    ),
                )
                text = getattr(response, "text", None) or ""
                return _extract_json(text)
            except (MissingApiKeyError, LLMError):
                raise
            except Exception as exc:
                last_exc = exc
                msg = str(exc)
                if "API_KEY_INVALID" in msg or "401" in msg or "403" in msg:
                    raise LLMError(f"Gemini authentication failed. Check GEMINI_API_KEY in .env ({exc}).") from exc
                is_transient = any(code in msg for code in ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED"))
                if is_transient and attempt < 2:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                if "429" in msg or "RESOURCE_EXHAUSTED" in msg or "quota" in msg.lower():
                    raise LLMError(f"Gemini quota or rate limit exceeded ({exc}).") from exc
                raise LLMError(f"Gemini API request failed: {exc}") from exc
        raise LLMError(f"Gemini API request failed after retries: {last_exc}")


class DemoSimulatorLLM:
    """Deterministic multi-agent simulator for Demo Mode (still executes real Python tools!)."""

    def __init__(self, goal: str) -> None:
        self.goal = goal
        lower = goal.lower()
        if "goa" in lower:
            self.scenario = "goa"
        elif "hackathon" in lower:
            self.scenario = "hackathon"
        elif "fastapi" in lower or "study" in lower or "sprint" in lower:
            self.scenario = "fastapi"
        else:
            self.scenario = "generic"

    def plan(self, goal: str) -> dict[str, Any]:
        if self.scenario == "goa":
            return {
                "summary": "Plan and prepare a 3-day Goa trip from Bengaluru under ₹15,000.",
                "constraints": ["Total budget <= ₹15,000 INR", "Duration: 3 days next weekend", "Include itinerary, .ics invite & booking email"],
                "steps": [
                    "Fetch real next-weekend dates via datetime_tool",
                    "Search current Bengaluru-Goa transport & stay options via web_search",
                    "Check initial flight + boutique stay cost against ₹15,000 limit",
                    "Adapt if over budget, then verify revised bus/train + hostel budget",
                    "Generate booking checklist email & trip calendar invite (.ics)",
                    "Write complete Markdown trip guide deliverable",
                ],
            }
        if self.scenario == "hackathon":
            return {
                "summary": "Organize a 2-day 40-student College AI Hackathon within ₹25,000.",
                "constraints": ["Total budget <= ₹25,000 INR", "40 participants, 48-hour format", "Deliver playbook, sponsor email & kickoff invite"],
                "steps": [
                    "Determine target weekend dates next month via datetime_tool",
                    "Search student hackathon logistics & prize/catering benchmarks",
                    "Run initial full-catering + swag budget check against ₹25,000",
                    "Re-plan & optimize costs if over ₹25,000 budget",
                    "Draft sponsor outreach email & kickoff calendar invite",
                    "Write full Hackathon Operations Playbook Markdown",
                ],
            }
        if self.scenario == "fastapi":
            return {
                "summary": "Build a 7-day FastAPI & AI Agents interview sprint within 14 study hours.",
                "constraints": ["Total study time <= 14 hours (2h/day)", "Start tomorrow for 7 consecutive days", "Include guide, calendar block & email"],
                "steps": [
                    "Generate exact 7-day date schedule starting tomorrow",
                    "Search current FastAPI & Gemini agent learning resources",
                    "Verify initial 3h/day topic allocation against 14-hour cap",
                    "Re-plan into focused 2h/day blocks if time cap is exceeded",
                    "Draft daily study calendar invite & accountability email",
                    "Write structured 7-Day Study Guide Markdown",
                ],
            }
        return {
            "summary": f"Break down and complete goal autonomously: {goal[:100]}",
            "constraints": ["Use real tools for dates, facts, math, drafts, and Markdown report", "Stay within max 10 execution steps"],
            "steps": [
                "Check current date & timeline context via datetime_tool",
                "Research relevant options and benchmarks via web_search",
                "Validate key numbers / estimates via calculator",
                "Draft follow-up email or calendar event if useful",
                "Write comprehensive Markdown deliverable",
            ],
        }

    def replan(self, reason: str, current_plan: dict[str, Any]) -> dict[str, Any]:
        if self.scenario == "goa":
            return {
                "summary": "Revised Goa plan: switch flights + boutique hotel to sleeper bus/train + social hostel to stay under ₹15,000.",
                "constraints": current_plan.get("constraints", []),
                "steps": [
                    "Verified next-weekend dates (done)",
                    "Switch to AC Sleeper Bus / Train (₹2,800 round-trip) + North Goa Hostel (₹3,200 / 2 nights)",
                    "Re-verify revised budget <= ₹15,000 via calculator",
                    "Create Goa trip calendar invite (.ics) & booking checklist email (.eml)",
                    "Save final Markdown trip plan & hand off to Critic",
                ],
            }
        if self.scenario == "hackathon":
            return {
                "summary": "Revised Hackathon plan: use campus auditorium (₹0 venue), bulk snacks + pizza dinner, and digital certificates to stay under ₹25,000.",
                "constraints": current_plan.get("constraints", []),
                "steps": [
                    "Schedule confirmed (done)",
                    "Cut external venue & printed hoodies; adopt campus lab + sticker pack + focused ₹10,000 prize pool",
                    "Re-verify revised budget <= ₹25,000 via calculator",
                    "Draft sponsor outreach email & kickoff calendar invite",
                    "Save final Hackathon Playbook Markdown",
                ],
            }
        if self.scenario == "fastapi":
            return {
                "summary": "Revised Study Sprint: trim deep-dive extras and cap daily sessions at exactly 2.0 hours/day (14 hours total).",
                "constraints": current_plan.get("constraints", []),
                "steps": [
                    "7-day schedule confirmed (done)",
                    "Compress scope to core FastAPI + SSE + ReAct agent patterns at 2h/day",
                    "Re-verify total hours <= 14 via calculator",
                    "Draft calendar block & accountability email",
                    "Save final 7-Day Study Guide Markdown",
                ],
            }
        return {
            "summary": f"Adapted plan after observation ({reason[:80]}).",
            "constraints": current_plan.get("constraints", []),
            "steps": [
                "Use verified baseline estimates & local calculations",
                "Complete remaining drafts and final Markdown deliverable",
            ],
        }

    def next_action(self, step: int, history: list[dict[str, Any]], plan: dict[str, Any]) -> dict[str, Any]:
        obs_by_tool = {h["tool"]: h["observation"] for h in history if "tool" in h}
        calc_calls = [h for h in history if h.get("tool") == "calculator"]
        draft_calls = [h for h in history if h.get("tool") == "draft_communication"]
        md_calls = [h for h in history if h.get("tool") == "write_markdown_file"]

        # Extract dates from datetime_tool if available
        dt_obs = obs_by_tool.get("datetime_tool", {}).get("data", {})
        days_list = dt_obs.get("days", [])
        start_date = dt_obs.get("start_date", "2026-12-18")
        end_date = dt_obs.get("end_date", "2026-12-20")

        if self.scenario == "goa":
            if "datetime_tool" not in obs_by_tool:
                return {
                    "thought": "First, I need the exact dates for next weekend so the itinerary and calendar invite use real dates.",
                    "tool": "datetime_tool",
                    "args": {"action": "next_weekend", "timezone": "Asia/Kolkata", "days": 3},
                }
            if "web_search" not in obs_by_tool:
                return {
                    "thought": "Now let's search current Bengaluru to Goa weekend bus/train fares and budget hostel rates.",
                    "tool": "web_search",
                    "args": {"query": "Bengaluru to Goa budget bus train fare hostel cost per night", "max_results": 4},
                }
            if len(calc_calls) == 0:
                return {
                    "thought": "Let's test an initial comfort option (round-trip flights + boutique resort) against the ₹15,000 limit.",
                    "tool": "calculator",
                    "args": {
                        "currency": "INR",
                        "budget_limit": 15000,
                        "items": [
                            {"name": "Round-trip Bengaluru-Goa Flight", "category": "Travel", "cost": 8800},
                            {"name": "2 Nights Boutique Hotel (Baga)", "category": "Stay", "cost": 6200},
                            {"name": "Scooter + Fuel (3 days)", "category": "Local Transport", "cost": 1400},
                            {"name": "Food & Beach Shacks (3 days)", "category": "Food", "cost": 2200},
                        ],
                    },
                }
            if len(calc_calls) == 1 and not calc_calls[0]["observation"].get("data", {}).get("within_budget", True):
                return {
                    "thought": "The flight + boutique hotel option violated the ₹15,000 budget! Applying the revised plan with AC Sleeper Bus + Anjuna Hostel + buffer.",
                    "tool": "calculator",
                    "args": {
                        "currency": "INR",
                        "budget_limit": 15000,
                        "items": [
                            {"name": "AC Sleeper Bus / Overnight Train (Round-trip)", "category": "Travel", "cost": 3200},
                            {"name": "2 Nights Social Hostel (Anjuna/Vagator)", "category": "Stay", "cost": 2800},
                            {"name": "Scooter Rental + Petrol (3 days)", "category": "Local Transport", "cost": 1500},
                            {"name": "Meals, Cafes & Shacks (3 days)", "category": "Food", "cost": 3600},
                            {"name": "Forts, Ferry & Water Sports Buffer", "category": "Activities", "cost": 2350},
                        ],
                    },
                }
            if len(draft_calls) == 0:
                return {
                    "thought": "Budget is verified at ₹13,450 (₹1,550 buffer remaining). Let's create the Goa trip calendar invite (.ics).",
                    "tool": "draft_communication",
                    "args": {
                        "kind": "calendar",
                        "subject": "3-Day Goa Budget Trip (Bengaluru → North Goa)",
                        "start_datetime": f"{start_date}T06:30",
                        "end_datetime": f"{end_date}T21:30",
                        "location": "Anjuna & Vagator, North Goa",
                        "body": f"Weekend Goa trip ({start_date} to {end_date}). Budget cap: ₹15,000 (Planned: ₹13,450). Carry ID, DL for scooter, sunscreen, and power bank.",
                    },
                }
            if len(draft_calls) == 1:
                return {
                    "thought": "Now let's draft a crisp booking checklist email so all reservations can be completed immediately.",
                    "tool": "draft_communication",
                    "args": {
                        "kind": "email",
                        "to": "me@example.com",
                        "subject": f"Goa Weekend Booking Checklist ({start_date} to {end_date}) — ₹13,450 Plan",
                        "body": (
                            f"Hi,\n\nHere is your ready-to-book checklist for Goa ({start_date} to {end_date}):\n"
                            "1. Book overnight AC Sleeper Bus / Train from Bengaluru (~₹3,200 round-trip)\n"
                            "2. Reserve 2 nights at an Anjuna/Vagator hostel (~₹2,800 total)\n"
                            "3. Pre-check scooter rental near Mapusa/Anjuna (~₹400/day + ₹300 fuel)\n"
                            "4. Keep ₹2,350 emergency/activity buffer (Total ₹13,450 <= ₹15,000 limit)\n\nHave a great trip!"
                        ),
                    },
                }
            if len(md_calls) == 0:
                search_note = _summarize_search(obs_by_tool.get("web_search"))
                day_lines = _format_days(
                    days_list,
                    [
                        "Arrive early morning, rent scooter, Anjuna Beach & Chapora Fort sunset, Curlies dinner",
                        "Morning ride to Aguada Fort & Sinquerim, afternoon Parra Coconut Tree Road, Vagator cliff cafes",
                        "Fontainhas Latin Quarter heritage walk (Panjim), Miramar lunch, catch overnight bus/train back",
                    ],
                )
                md = (
                    f"# 3-Day Goa Trip Plan ({start_date} to {end_date})\n\n"
                    f"**Budget Target:** ₹15,000 | **Planned Total:** ₹13,450 | **Buffer:** ₹1,550\n\n"
                    f"## Budget Adaptation Summary\n"
                    f"- **Initial Plan Rejected:** Flights (₹8,800) + Boutique Hotel (₹6,200) + local costs totaled **₹18,600**, exceeding the ₹15,000 cap by ₹3,600.\n"
                    f"- **Adapted Plan:** Switched to overnight AC Sleeper Bus/Train (₹3,200) and a North Goa hostel (₹2,800), bringing total cost down to **₹13,450**.\n\n"
                    f"## Itemized Budget\n"
                    f"| Category | Item | Cost (INR) |\n|---|---|---:|\n"
                    f"| Travel | Overnight AC Sleeper Bus / Train (Round-trip) | ₹3,200 |\n"
                    f"| Stay | 2 Nights Hostel (Anjuna/Vagator) | ₹2,800 |\n"
                    f"| Local Transport | Scooter Rental (3 days) + Fuel | ₹1,500 |\n"
                    f"| Food | Local eateries, cafes & beach shacks | ₹3,600 |\n"
                    f"| Activities | Forts, water sports & contingency buffer | ₹2,350 |\n"
                    f"| **Total** | | **₹13,450** |\n\n"
                    f"## Day-by-Day Itinerary\n{day_lines}\n\n"
                    f"## Research Notes\n{search_note}\n\n"
                    f"## Packing & Booking Checklist\n"
                    f"- [ ] Original Driving License (mandatory for scooter rental) & Govt ID\n"
                    f"- [ ] Confirm return bus/train ticket before departure\n"
                    f"- [ ] Download offline Goa maps & UPI backup cash\n"
                )
                return {
                    "thought": "All constraints, drafts, and calculations are verified. Writing the final Markdown trip report.",
                    "tool": "write_markdown_file",
                    "args": {"filename": "goa_trip_plan.md", "title": "3-Day Goa Trip Plan", "content": md},
                }
            return {"thought": "Markdown report and drafts are ready. Submitting to Critic for final review.", "finish": True}

        if self.scenario == "hackathon":
            if "datetime_tool" not in obs_by_tool:
                return {
                    "thought": "Let's determine real upcoming weekend dates (30 days out) for the 2-day hackathon.",
                    "tool": "datetime_tool",
                    "args": {"action": "date_range", "timezone": "Asia/Kolkata", "days": 2},
                }
            if "web_search" not in obs_by_tool:
                return {
                    "thought": "Searching typical college hackathon catering, swag, and prize split benchmarks in India.",
                    "tool": "web_search",
                    "args": {"query": "college hackathon budget breakdown India catering prizes 40 students", "max_results": 4},
                }
            if len(calc_calls) == 0:
                return {
                    "thought": "Testing an initial full-featured budget (rented hall + printed hoodies + catered meals) against ₹25,000.",
                    "tool": "calculator",
                    "args": {
                        "currency": "INR",
                        "budget_limit": 25000,
                        "items": [
                            {"name": "External Co-working Venue (2 days)", "category": "Venue", "cost": 8000},
                            {"name": "40 Printed Hoodies & Swag", "category": "Swag", "cost": 10000},
                            {"name": "Full Catering (4 meals x 40)", "category": "Food", "cost": 7500},
                            {"name": "Prize Pool", "category": "Prizes", "cost": 6000},
                        ],
                    },
                }
            if len(calc_calls) == 1 and not calc_calls[0]["observation"].get("data", {}).get("within_budget", True):
                return {
                    "thought": "Initial plan hit ₹31,500 (₹6,500 over budget!). Re-running budget with campus auditorium + sticker swag + pizza/snacks.",
                    "tool": "calculator",
                    "args": {
                        "currency": "INR",
                        "budget_limit": 25000,
                        "items": [
                            {"name": "Campus Auditorium / Seminar Hall", "category": "Venue", "cost": 0},
                            {"name": "Snacks, Chai/Coffee & Midnight Pizza (40 students)", "category": "Food", "cost": 9600},
                            {"name": "Stickers, Lanyards & Certificates", "category": "Swag", "cost": 2800},
                            {"name": "Cash Prize Pool (Top 3 Teams)", "category": "Prizes", "cost": 10000},
                            {"name": "Extension Cords, Wi-Fi Backup & Misc", "category": "Ops", "cost": 1600},
                        ],
                    },
                }
            if len(draft_calls) == 0:
                return {
                    "thought": "Budget verified at ₹24,000 (₹1,000 contingency left). Drafting sponsor outreach email.",
                    "tool": "draft_communication",
                    "args": {
                        "kind": "email",
                        "to": "community@techsponsor.example.com",
                        "subject": "Sponsorship Invite: 48-Hour Campus AI Hackathon (40 Builders)",
                        "body": (
                            "Hello Team,\n\nWe are hosting a focused 48-hour AI Hackathon for 40 student builders "
                            f"from {start_date} to {end_date}. Our core operations (₹24,000) are covered, and we'd love "
                            "to partner with you for API credits, mentorship, or a sponsored track.\n\n"
                            "Best regards,\nHackathon Organizing Team"
                        ),
                    },
                }
            if len(draft_calls) == 1:
                return {
                    "thought": "Creating the hackathon kickoff calendar invite (.ics).",
                    "tool": "draft_communication",
                    "args": {
                        "kind": "calendar",
                        "subject": "AI Hackathon Kickoff & Team Formation",
                        "start_datetime": f"{start_date}T09:30",
                        "end_datetime": f"{end_date}T17:00",
                        "location": "Campus Innovation Auditorium",
                        "body": "48-hour AI Hackathon: Registration, problem statement reveal, hacking sprints, and final demo day.",
                    },
                }
            if len(md_calls) == 0:
                search_note = _summarize_search(obs_by_tool.get("web_search"))
                md = (
                    f"# 48-Hour College AI Hackathon Playbook ({start_date} to {end_date})\n\n"
                    f"**Participants:** 40 Students | **Budget Cap:** ₹25,000 | **Planned Spend:** ₹24,000\n\n"
                    f"## Budget Adaptation\n"
                    f"- **Over-budget Draft:** External venue + hoodies totaled **₹31,500** (exceeded cap by ₹6,500).\n"
                    f"- **Adapted Plan:** Secured ₹0 campus hall and swapped hoodies for stickers/lanyards, keeping a strong ₹10,000 prize pool within **₹24,000**.\n\n"
                    f"## Budget Breakdown\n"
                    f"| Category | Allocation | Cost (INR) |\n|---|---|---:|\n"
                    f"| Venue | Campus Auditorium | ₹0 |\n"
                    f"| Food & Fuel | Chai, snacks & midnight pizza | ₹9,600 |\n"
                    f"| Swag | Stickers, lanyards & certificates | ₹2,800 |\n"
                    f"| Prizes | 1st (₹5k), 2nd (₹3k), 3rd (₹2k) | ₹10,000 |\n"
                    f"| Ops Buffer | Power strips, backup hotspot | ₹1,600 |\n\n"
                    f"## Run-of-Show\n"
                    f"- **Day 1 Morning:** Check-in, problem tracks, API setup\n"
                    f"- **Day 1 Night:** Mentor checkpoints + midnight pizza\n"
                    f"- **Day 2 Afternoon:** Code freeze, 3-minute live demos, judging & awards\n\n"
                    f"## Research Notes\n{search_note}\n"
                )
                return {
                    "thought": "Saving the complete Hackathon Operations Playbook as Markdown.",
                    "tool": "write_markdown_file",
                    "args": {"filename": "ai_hackathon_playbook.md", "title": "AI Hackathon Playbook", "content": md},
                }
            return {"thought": "All deliverables saved. Passing to Critic agent for verification.", "finish": True}

        if self.scenario == "fastapi":
            if "datetime_tool" not in obs_by_tool:
                return {
                    "thought": "Generating exact 7-day calendar dates starting tomorrow.",
                    "tool": "datetime_tool",
                    "args": {"action": "date_range", "timezone": "Asia/Kolkata", "days": 7},
                }
            if "web_search" not in obs_by_tool:
                return {
                    "thought": "Searching official FastAPI docs and Gemini agent best practices.",
                    "tool": "web_search",
                    "args": {"query": "FastAPI Server Sent Events SSE streaming official docs Gemini agents", "max_results": 4},
                }
            if len(calc_calls) == 0:
                return {
                    "thought": "Checking initial syllabus time estimate (3 hours/day across 7 days) against the 14-hour cap.",
                    "tool": "calculator",
                    "args": {
                        "currency": "HRS",
                        "budget_limit": 14,
                        "items": [
                            {"name": "FastAPI Core & Pydantic", "category": "Days 1-2", "cost": 6},
                            {"name": "Async SQLAlchemy & Auth", "category": "Days 3-4", "cost": 6},
                            {"name": "SSE Streaming + ReAct Agents", "category": "Days 5-6", "cost": 6},
                            {"name": "Mock Interviews", "category": "Day 7", "cost": 3},
                        ],
                    },
                }
            if len(calc_calls) == 1 and not calc_calls[0]["observation"].get("data", {}).get("within_budget", True):
                return {
                    "thought": "Initial syllabus totaled 21 hours (> 14 hour cap!). Adapting to 2.0 hours/day focused modules.",
                    "tool": "calculator",
                    "args": {
                        "currency": "HRS",
                        "budget_limit": 14,
                        "items": [
                            {"name": "Day 1: FastAPI Routing & Pydantic v2", "category": "Core", "cost": 2},
                            {"name": "Day 2: Async Endpoints & Dependency Injection", "category": "Core", "cost": 2},
                            {"name": "Day 3: SSE Streaming & Background Tasks", "category": "Streaming", "cost": 2},
                            {"name": "Day 4: Gemini API Structured Tool Calling", "category": "AI", "cost": 2},
                            {"name": "Day 5: Planner-Executor-Critic Loop", "category": "AI", "cost": 2},
                            {"name": "Day 6: Pytest, Error Handling & Rate Limits", "category": "Quality", "cost": 2},
                            {"name": "Day 7: Timed System Design & Mock Interview", "category": "Review", "cost": 2},
                        ],
                    },
                }
            if len(draft_calls) == 0:
                return {
                    "thought": "14-hour schedule verified! Creating recurring-style study kickoff calendar block (.ics).",
                    "tool": "draft_communication",
                    "args": {
                        "kind": "calendar",
                        "subject": "FastAPI & AI Agents Study Sprint (Day 1)",
                        "start_datetime": f"{start_date}T19:00",
                        "end_datetime": f"{start_date}T21:00",
                        "location": "Home Desk",
                        "body": f"7-day sprint ({start_date} to {end_date}), 2h/day capped at 14 hours total.",
                    },
                }
            if len(draft_calls) == 1:
                return {
                    "thought": "Drafting an accountability email with daily checkpoints.",
                    "tool": "draft_communication",
                    "args": {
                        "kind": "email",
                        "to": "mentor@example.com",
                        "subject": f"My 7-Day FastAPI & AI Agents Sprint ({start_date} – {end_date})",
                        "body": (
                            f"Hi,\n\nI'm committing to a focused 14-hour (2h/day) sprint from {start_date} to {end_date} "
                            "covering FastAPI, SSE streaming, Gemini tool calling, and multi-agent loops.\n\n"
                            "I'll share my working mini-project repo on Day 7!"
                        ),
                    },
                }
            if len(md_calls) == 0:
                search_note = _summarize_search(obs_by_tool.get("web_search"))
                day_lines = _format_days(
                    days_list,
                    [
                        "FastAPI routing, Pydantic v2 validation & OpenAPI schemas (2h)",
                        "Async I/O, Depends(), lifespan & structured error handling (2h)",
                        "Server-Sent Events (StreamingResponse) & live UI updates (2h)",
                        "Gemini API structured JSON output & tool dispatch (2h)",
                        "ReAct loop: Plan → Act → Observe → Reflect → Re-plan (2h)",
                        "Pytest unit tests, retries & security hardening (2h)",
                        "Timed architecture whiteboard + mock interview Q&A (2h)",
                    ],
                )
                md = (
                    f"# 7-Day FastAPI & AI Agents Interview Sprint ({start_date} to {end_date})\n\n"
                    f"**Time Cap:** 14 Hours | **Planned:** 14 Hours (2.0h/day)\n\n"
                    f"## Scope Adaptation\n"
                    f"- Trimmed heavy ORM migrations from the initial 21-hour draft so every session stays strictly at 2 hours.\n\n"
                    f"## Daily Schedule\n{day_lines}\n\n"
                    f"## Free Resources & Search Findings\n{search_note}\n"
                )
                return {
                    "thought": "Writing the 7-day study guide Markdown file.",
                    "tool": "write_markdown_file",
                    "args": {"filename": "fastapi_study_sprint.md", "title": "7-Day FastAPI & AI Agents Sprint", "content": md},
                }
            return {"thought": "Study guide and drafts complete. Handing off to Critic.", "finish": True}

        # Generic custom goal handling in Demo Mode
        if "datetime_tool" not in obs_by_tool:
            return {
                "thought": "Checking current date and time context before planning deliverables.",
                "tool": "datetime_tool",
                "args": {"action": "now", "timezone": "Asia/Kolkata"},
            }
        if "web_search" not in obs_by_tool:
            return {
                "thought": "Searching web context related to the user's goal.",
                "tool": "web_search",
                "args": {"query": self.goal[:120], "max_results": 4},
            }
        if len(calc_calls) == 0:
            return {
                "thought": "Running a quick quantitative sanity check on resource/time allocation.",
                "tool": "calculator",
                "args": {"expression": "100 - 20", "budget_limit": 100, "currency": "PTS"},
            }
        if len(draft_calls) == 0:
            return {
                "thought": "Drafting an action summary email for the goal.",
                "tool": "draft_communication",
                "args": {
                    "kind": "email",
                    "to": "me@example.com",
                    "subject": f"TaskPilot Action Plan: {self.goal[:60]}",
                    "body": f"Goal: {self.goal}\n\nPrepared autonomously by TaskPilot (Demo Mode).",
                },
            }
        if len(md_calls) == 0:
            search_note = _summarize_search(obs_by_tool.get("web_search"))
            md = (
                f"# Action Plan: {self.goal}\n\n"
                f"Generated autonomously in Demo Mode.\n\n"
                f"## Research Summary\n{search_note}\n\n"
                f"## Next Steps\n1. Review the generated email draft.\n2. Configure `GEMINI_API_KEY` in `.env` for full live Gemini reasoning on custom goals.\n"
            )
            return {
                "thought": "Saving the final Markdown deliverable.",
                "tool": "write_markdown_file",
                "args": {"filename": "taskpilot_deliverable.md", "title": "TaskPilot Action Plan", "content": md},
            }
        return {"thought": "Deliverable complete. Sending to Critic.", "finish": True}

    def reflect(self, tool: str, observation: dict[str, Any]) -> dict[str, Any]:
        if not observation.get("ok"):
            return {
                "reflection": (
                    f"Tool '{tool}' failed ({observation.get('error', 'unknown error')}). "
                    "Adapting plan: continuing with verified offline baseline estimates and flagging links for online check."
                ),
                "status": "adapt",
                "adaptation_reason": f"{tool} failed: {observation.get('error', 'error')}",
            }
        if tool == "calculator":
            data = observation.get("data", {})
            if data.get("within_budget") is False:
                return {
                    "reflection": (
                        f"Constraint violation detected! Total {data.get('total')} exceeds limit "
                        f"{data.get('budget_limit')} by {data.get('overspend')}. Must re-plan to cut costs/hours."
                    ),
                    "status": "adapt",
                    "adaptation_reason": f"Budget exceeded ({data.get('total')} > {data.get('budget_limit')})",
                }
        return {
            "reflection": f"Observation from '{tool}' succeeded: {observation.get('summary', 'OK')}. Proceeding with plan.",
            "status": "ok",
            "adaptation_reason": "",
        }

    def critic_review(self, history: list[dict[str, Any]], has_markdown: bool, drafts_count: int) -> dict[str, Any]:
        issues: list[str] = []
        if not has_markdown:
            issues.append("Final Markdown deliverable has not been written yet.")
        # Check last calculator result
        calcs = [h["observation"] for h in history if h.get("tool") == "calculator" and h["observation"].get("ok")]
        if calcs:
            last_calc = calcs[-1].get("data", {})
            if last_calc.get("within_budget") is False:
                issues.append("Final budget still exceeds constraint limit.")
        approved = len(issues) == 0
        return {
            "approved": approved,
            "score": 96 if approved else 65,
            "summary": (
                f"Approved! All constraints verified, adaptation succeeded, Markdown report saved, and {drafts_count} draft(s) generated."
                if approved
                else "Revision needed before completion."
            ),
            "issues": issues,
            "suggestions": [] if approved else ["Re-check budget and save final Markdown file."],
        }


def _summarize_search(obs: dict[str, Any] | None) -> str:
    if not obs:
        return "- No web search run."
    if not obs.get("ok"):
        return f"- *Web search unavailable during run ({obs.get('error', 'offline')}); used curated baseline estimates.*"
    results = obs.get("data", {}).get("results", [])
    if not results:
        return "- No search snippets returned."
    return "\n".join(f"- [{r['title']}]({r['url']}) — {r['snippet'][:140]}" for r in results[:4])


def _format_days(days_list: list[dict[str, Any]], descriptions: list[str]) -> str:
    lines: list[str] = []
    for idx, desc in enumerate(descriptions):
        if idx < len(days_list):
            d = days_list[idx]
            lines.append(f"- **Day {d['day_number']} ({d['date']} · {d['weekday']}):** {desc}")
        else:
            lines.append(f"- **Day {idx + 1}:** {desc}")
    return "\n".join(lines)
