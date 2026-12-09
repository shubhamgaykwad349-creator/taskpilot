# TaskPilot

**TaskPilot** is an autonomous multi-agent AI web application that accepts a high-level goal (such as *"Plan and prepare my 3-day Goa trip under ₹15,000"*) and completes it end-to-end using a **Plan → Act → Observe → Reflect → Re-plan** loop (up to 10 steps) powered by the **Gemini API**, real tools, and real-time **Server-Sent Events (SSE)** streaming.

It uses a unified, framework-free architecture (`public/` static frontend + pure-Python ASGI serverless endpoints in `api/` + shared `backend/` core) so it runs identically locally and on Vercel with zero FastAPI overhead.

## Architecture

```mermaid
flowchart TD
    UI["Frontend (public/index.html, styles.css, app.js)\nServed via Vercel CDN · Left: Goal | Center: Timeline | Right: Deliverable"]
    API["Pure Python ASGI Endpoints (api/)\nGET /api/health | GET /api/demos | POST /api/stream (SSE)"]
    P["Planner Agent\nGoal Decomposition & Re-planning"]
    E["Executor Agent\nThought → Tool → Observe → Reflect (Max 10 Steps)"]
    C["Critic Agent\nVerifies Constraints, Completeness & Quality"]
    T["Real Tools\nweb_search | calculator | datetime_tool | write_markdown_file | draft_communication"]
    G["Gemini API (google-genai)\nKey loaded from .env / Vercel Env Vars"]

    UI -->|POST /api/stream| API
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
pip install uvicorn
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

### 3. Start the Local Server

```powershell
python server.py
```

Open **http://127.0.0.1:8000** in your browser.

## Deploy to Vercel (GitHub → Vercel)

TaskPilot uses Vercel's native `public/` CDN + `api/*.py` pure-ASGI layout (configured via `requirements.txt`, `.python-version`, and `vercel.json`):

1. Push this repository to GitHub (`.gitignore` excludes `.env`, `.venv/`, and `outputs/`).
2. In Vercel, click **Add New Project** → import the repository with default settings.
3. *(Optional)* In **Project Settings → Environment Variables**, add:
   - `GEMINI_API_KEY`: your Gemini API key
   - `GEMINI_MODEL`: `gemini-3.5-flash-lite`
4. Click **Deploy** — Vercel serves `public/` from its edge CDN and streams `api/stream.py` in real time, with client-side Blob downloads for `.md`, `.ics`, and `.eml` deliverables.

## Running Tests

```powershell
python -m unittest discover -s tests -v
```
