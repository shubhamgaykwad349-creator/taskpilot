# TaskPilot

**TaskPilot** is an autonomous multi-agent AI web application that accepts a high-level goal (such as *"Plan and prepare my 3-day Goa trip under ₹15,000"*) and completes it end-to-end using a **Plan → Act → Observe → Reflect → Re-plan** loop (up to 10 steps) powered by the **Gemini API**, real tools, and real-time **Server-Sent Events (SSE)** streaming.

## Features

- **Multi-Agent Pipeline**:
  - **Planner Agent**: Breaks goals into structured constraints and actionable steps, and dynamically re-plans on failures or constraint violations.
  - **Executor Agent**: Iterates through `Thought → Act (Tool) → Observe → Reflect` up to 10 steps.
  - **Critic Agent**: Reviews the final Markdown report, drafts, and constraint adherence before approving completion (or triggers a revision cycle).
- **Real Working Tools**:
  1. `web_search`: Live DuckDuckGo search (`ddgs`) for routes, costs, and references.
  2. `calculator`: Safe AST-based math evaluator + itemized budget checker that detects overspends.
  3. `datetime_tool`: Real `zoneinfo` date/time, next-weekend resolver, and multi-day range generator.
  4. `write_markdown_file`: Saves final deliverables as downloadable `.md` files in `outputs/`.
  5. `draft_communication`: Generates downloadable `.eml` email drafts and RFC 5545 `.ics` calendar invites.
- **Adaptation & Error Recovery**: Automatically detects tool errors or budget/time limit violations, explains why, triggers a Planner re-plan, and adapts remaining steps.
- **Modern Dark Responsive UI**: 3-column layout (Goal & Demos | Live SSE Timeline | Deliverable & Drafts) that stacks cleanly on mobile screens.
- **Demo Mode Fallback**: Includes 3 curated demo goals and an optional offline Demo Mode toggle so the full tool pipeline and UI can be tested even before adding a `GEMINI_API_KEY`.

## Architecture

```mermaid
flowchart TD
    UI["Frontend (HTML/CSS/JS)\nLeft: Goal + Demos | Center: Live SSE Timeline | Right: Deliverable + Drafts"]
    API["FastAPI Backend\nPOST /api/runs | GET /api/runs/{id}/stream | GET /api/files/{name}"]
    P["Planner Agent\nGoal Decomposition & Re-planning"]
    E["Executor Agent\nThought → Tool → Observe → Reflect (Max 10 Steps)"]
    C["Critic Agent\nVerifies Constraints, Completeness & Quality"]
    T["Real Tools\nweb_search | calculator | datetime_tool | write_markdown_file | draft_communication"]
    G["Gemini API (google-genai)\nKey loaded from .env"]

    UI -->|POST /api/runs| API
    API -->|SSE Stream| UI
    API --> P
    P -->|Plan v1..vN| E
    E <-->|Execute & Observe| T
    E -->|Tool Fail / Budget Violation| P
    E -->|Deliverable + Drafts| C
    C -->|Issues Found| P
    C -->|Approved| API
    P -.-> G
    E -.-> G
    C -.-> G
```

## Setup & Running Locally

### 1. Create virtual environment & install dependencies

```powershell
cd taskpilot
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Configure `.env`

Copy `.env.example` to `.env` and add your Gemini API key:

```env
GEMINI_API_KEY=your_gemini_api_key_here
GEMINI_MODEL=gemini-3.5-flash-lite
MAX_STEPS=10
PORT=8000
```

> Tip: If `GEMINI_API_KEY` is left empty, you can still test the entire end-to-end tool loop, budget adaptation, SSE streaming, and file downloads using **Demo Mode** in the UI (or enter a temporary session key in the UI).

### 3. Start the FastAPI Server

```powershell
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000** in your browser.

## 3 Built-in Demo Goals

1. **3-Day Goa Trip Under ₹15,000**: Resolves real next-weekend dates, searches Bengaluru–Goa fares, detects an initial ₹18,600 over-budget flight+hotel plan, re-plans to bus/train + hostel (₹13,450), and generates `.ics`, `.eml`, and `.md` deliverables.
2. **48-Hour College AI Hackathon (₹25,000)**: Adapts an initial ₹31,500 catering/merch budget down to ₹24,000 using a campus auditorium, drafts a sponsor email + kickoff `.ics`, and outputs an operations playbook.
3. **7-Day FastAPI & AI Agents Study Sprint**: Checks a 21-hour syllabus against the 14-hour (2h/day) cap, adapts to focused 2h daily blocks, and outputs a study guide + calendar block + accountability email.

## Running Tests

```powershell
python -m unittest discover -s tests -v
```

## Deploy to Vercel (GitHub → Vercel)

TaskPilot is configured for **single-repo Vercel deployment** via `pyproject.toml` (`entrypoint = "backend.main:app"`) and `vercel.json`:

1. Push the repository to GitHub (`.gitignore` excludes `.env`, `.venv`, and `outputs/`).
2. In Vercel, click **Add New Project** → import your GitHub repository (leave Framework Preset / Root Directory as defaults).
3. *(Optional)* In Vercel **Project Settings → Environment Variables**, add:
   - `GEMINI_API_KEY`: your Gemini API key (if omitted, users can still use **Demo Mode** or provide a session key in the UI)
   - `GEMINI_MODEL`: `gemini-3.5-flash-lite` (default)
4. Click **Deploy** — Vercel serves the frontend and stateless FastAPI SSE backend (`POST /api/stream`) under a single live URL, with `/tmp` used automatically for temporary file writes and client-side Blob downloads for `.md`, `.ics`, and `.eml` deliverables.
