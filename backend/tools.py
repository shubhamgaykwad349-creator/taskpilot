"""Real, working tools for TaskPilot agents."""

from __future__ import annotations

import ast
import concurrent.futures
import html as html_lib
import operator
import re
from datetime import datetime, timedelta, timezone as dt_timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse
from zoneinfo import ZoneInfo

import httpx

from .config import OUTPUTS_DIR

# Safe AST operators for calculator
_BIN_OPS: dict[type[ast.operator], Any] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPS: dict[type[ast.unaryop], Any] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}
_SAFE_FUNCS: dict[str, Any] = {
    "round": round,
    "min": min,
    "max": max,
    "abs": abs,
    "sum": sum,
}


def _eval_ast(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval_ast(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
        left = _eval_ast(node.left)
        right = _eval_ast(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 100:
            raise ValueError("Exponent too large")
        return float(_BIN_OPS[type(node.op)](left, right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
        return float(_UNARY_OPS[type(node.op)](_eval_ast(node.operand)))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        fn_name = node.func.id
        if fn_name not in _SAFE_FUNCS or node.keywords:
            raise ValueError(f"Function '{fn_name}' is not allowed")
        args = [_eval_ast(a) for a in node.args]
        return float(_SAFE_FUNCS[fn_name](*args))
    if isinstance(node, (ast.List, ast.Tuple)):
        # Only valid inside sum([...]) etc., handled by Call if needed
        raise ValueError("Bare sequence not valid as numeric result")
    raise ValueError(f"Unsupported expression element: {type(node).__name__}")


def safe_eval_math(expression: str) -> float:
    """Safely evaluate an arithmetic expression using AST parsing."""
    cleaned = expression.strip().replace(",", "").replace("₹", "").replace("$", "")
    tree = ast.parse(cleaned, mode="eval")
    return _eval_ast(tree)


def _ddgs_query(query: str, max_results: int) -> list[dict[str, str]]:
    from ddgs import DDGS

    results: list[dict[str, str]] = []
    with DDGS(timeout=5) as ddgs:
        for row in ddgs.text(query, max_results=max_results):
            results.append(
                {
                    "title": str(row.get("title", "")).strip(),
                    "url": str(row.get("href", "")).strip(),
                    "snippet": str(row.get("body", "")).strip(),
                }
            )
    return results


def _httpx_ddg_html_search(query: str, max_results: int) -> list[dict[str, str]]:
    """Pure-Python web search fallback using httpx against DuckDuckGo HTML endpoint."""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    }
    resp = httpx.post(
        "https://html.duckduckgo.com/html/",
        data={"q": query},
        headers=headers,
        timeout=7.0,
        follow_redirects=True,
    )
    resp.raise_for_status()
    body = resp.text

    link_matches = re.findall(
        r'<a[^>]*class="[^"]*result__a[^"]*"[^>]*href="([^"]+)"[^>]*>([\s\S]*?)</a>',
        body,
        re.IGNORECASE,
    )
    snippet_matches = re.findall(
        r'<(?:a|div)[^>]*class="[^"]*result__snippet[^"]*"[^>]*>([\s\S]*?)</(?:a|div)>',
        body,
        re.IGNORECASE,
    )

    def _clean(raw: str) -> str:
        return html_lib.unescape(re.sub(r"<[^>]+>", "", raw)).strip()

    results: list[dict[str, str]] = []
    for idx, (href, raw_title) in enumerate(link_matches[:max_results]):
        title = _clean(raw_title)
        url = html_lib.unescape(href)
        if "duckduckgo.com/l/?" in url:
            parsed = parse_qs(urlparse(url).query)
            if "uddg" in parsed:
                url = unquote(parsed["uddg"][0])
        snippet = _clean(snippet_matches[idx]) if idx < len(snippet_matches) else ""
        if title and url:
            results.append({"title": title, "url": url, "snippet": snippet})
    return results


def _httpx_wikipedia_search(query: str, max_results: int) -> list[dict[str, str]]:
    """Pure-Python Wikipedia search fallback if DuckDuckGo HTML is unavailable."""
    resp = httpx.get(
        "https://en.wikipedia.org/w/api.php",
        params={
            "action": "query",
            "list": "search",
            "srsearch": query,
            "srlimit": max_results,
            "format": "json",
            "utf8": 1,
        },
        headers={"User-Agent": "TaskPilot/1.0"},
        timeout=6.0,
    )
    resp.raise_for_status()
    hits = resp.json().get("query", {}).get("search", [])
    results: list[dict[str, str]] = []
    for h in hits[:max_results]:
        title = str(h.get("title", "")).strip()
        snippet = html_lib.unescape(re.sub(r"<[^>]+>", "", str(h.get("snippet", "")))).strip()
        if title:
            results.append(
                {
                    "title": title,
                    "url": f"https://en.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}",
                    "snippet": snippet,
                }
            )
    return results


def web_search(query: str, max_results: int = 5) -> dict[str, Any]:
    """Search the web (pure-Python httpx DuckDuckGo + Wikipedia fallback, plus ddgs if available)."""
    query = (query or "").strip()
    if not query:
        return {"ok": False, "tool": "web_search", "error": "Query cannot be empty."}
    max_results = max(1, min(int(max_results or 5), 8))

    # Try pure-Python DuckDuckGo HTML first (works even when native DLLs like primp are blocked),
    # then ddgs, then Wikipedia API.
    errors: list[str] = []
    for provider_name, fn in (
        ("duckduckgo-http", lambda: _httpx_ddg_html_search(query, max_results)),
        ("ddgs", lambda: _run_with_timeout(lambda: _ddgs_query(query, max_results), 6.0)),
        ("wikipedia", lambda: _httpx_wikipedia_search(query, max_results)),
    ):
        try:
            results = fn()
            if results:
                return {
                    "ok": True,
                    "tool": "web_search",
                    "summary": f"Found {len(results)} web results via {provider_name} for '{query}'.",
                    "data": {"query": query, "provider": provider_name, "results": results},
                }
            errors.append(f"{provider_name}: no results")
        except Exception as exc:
            errors.append(f"{provider_name}: {type(exc).__name__}: {exc}")

    return {
        "ok": False,
        "tool": "web_search",
        "error": f"Web search failed ({'; '.join(errors)})",
    }


def _run_with_timeout(fn: Any, timeout_s: float) -> Any:
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    future = executor.submit(fn)
    try:
        return future.result(timeout=timeout_s)
    finally:
        executor.shutdown(wait=False, cancel_futures=True)


def calculator(
    expression: str | None = None,
    items: list[dict[str, Any]] | None = None,
    budget_limit: float | None = None,
    currency: str = "INR",
) -> dict[str, Any]:
    """Evaluate arithmetic expressions and/or verify itemized budgets."""
    try:
        result_data: dict[str, Any] = {"currency": currency}
        total: float | None = None

        if expression:
            total = round(safe_eval_math(expression), 2)
            result_data["expression"] = expression
            result_data["expression_result"] = total

        if items:
            normalized: list[dict[str, Any]] = []
            running_total = 0.0
            for entry in items:
                name = str(entry.get("name", "Item"))
                raw_cost = entry.get("cost", 0)
                if isinstance(raw_cost, str):
                    cost = safe_eval_math(raw_cost)
                else:
                    cost = float(raw_cost)
                cost = round(cost, 2)
                running_total += cost
                normalized.append(
                    {
                        "name": name,
                        "category": str(entry.get("category", "General")),
                        "cost": cost,
                    }
                )
            total = round(running_total, 2)
            result_data["items"] = normalized
            result_data["total"] = total

        if total is None:
            return {
                "ok": False,
                "tool": "calculator",
                "error": "Provide either 'expression' or 'items' to calculate.",
            }

        result_data["total"] = total

        if budget_limit is not None:
            limit_val = round(float(budget_limit), 2)
            diff = round(limit_val - total, 2)
            within = total <= limit_val
            result_data["budget_limit"] = limit_val
            result_data["within_budget"] = within
            result_data["remaining"] = diff if within else 0.0
            result_data["overspend"] = 0.0 if within else round(total - limit_val, 2)
            status_msg = (
                f"Within budget: {total} <= {limit_val} (remaining {diff})."
                if within
                else f"BUDGET VIOLATION: {total} exceeds limit {limit_val} by {round(total - limit_val, 2)}!"
            )
        else:
            status_msg = f"Calculated total: {total}."

        return {
            "ok": True,
            "tool": "calculator",
            "summary": status_msg,
            "data": result_data,
        }
    except Exception as exc:
        return {
            "ok": False,
            "tool": "calculator",
            "error": f"Calculation error: {exc}",
        }


def _resolve_tz(tz_name: str) -> tuple[Any, str]:
    name = (tz_name or "Asia/Kolkata").strip()
    try:
        return ZoneInfo(name), name
    except Exception:
        if name in ("Asia/Kolkata", "IST"):
            return dt_timezone(timedelta(hours=5, minutes=30)), "Asia/Kolkata"
        return dt_timezone.utc, "UTC"


def datetime_tool(
    action: str = "now",
    timezone: str = "Asia/Kolkata",
    start_date: str | None = None,
    days: int = 3,
) -> dict[str, Any]:
    """Provide real current date/time, next weekend dates, or multi-day schedules."""
    tz, timezone = _resolve_tz(timezone)

    now = datetime.now(tz)
    action = (action or "now").lower().strip()
    days = max(1, min(int(days or 3), 30))

    try:
        if action == "now":
            data = {
                "iso": now.isoformat(timespec="seconds"),
                "date": now.strftime("%Y-%m-%d"),
                "time": now.strftime("%H:%M:%S"),
                "weekday": now.strftime("%A"),
                "timezone": timezone,
            }
            summary = f"Current datetime: {data['date']} ({data['weekday']}) {data['time']} {timezone}."
            return {"ok": True, "tool": "datetime_tool", "summary": summary, "data": data}

        if action == "next_weekend":
            # Next Friday (weekday 4) or Saturday (weekday 5)
            days_until_fri = (4 - now.weekday()) % 7
            if days_until_fri == 0:
                days_until_fri = 7
            start = (now + timedelta(days=days_until_fri)).date()
            schedule = [
                {
                    "day_number": i + 1,
                    "date": (start + timedelta(days=i)).isoformat(),
                    "weekday": (start + timedelta(days=i)).strftime("%A"),
                }
                for i in range(days)
            ]
            data = {
                "current_date": now.strftime("%Y-%m-%d"),
                "start_date": schedule[0]["date"],
                "end_date": schedule[-1]["date"],
                "days": schedule,
                "timezone": timezone,
            }
            summary = (
                f"Next weekend {days}-day window: {data['start_date']} to {data['end_date']}."
            )
            return {"ok": True, "tool": "datetime_tool", "summary": summary, "data": data}

        if action in ("date_range", "add_days"):
            base = (
                datetime.strptime(start_date, "%Y-%m-%d").date()
                if start_date
                else (now + timedelta(days=1)).date()
            )
            schedule = [
                {
                    "day_number": i + 1,
                    "date": (base + timedelta(days=i)).isoformat(),
                    "weekday": (base + timedelta(days=i)).strftime("%A"),
                }
                for i in range(days)
            ]
            data = {
                "start_date": schedule[0]["date"],
                "end_date": schedule[-1]["date"],
                "days": schedule,
                "timezone": timezone,
            }
            summary = f"Generated {days}-day range from {data['start_date']} to {data['end_date']}."
            return {"ok": True, "tool": "datetime_tool", "summary": summary, "data": data}

        return {
            "ok": False,
            "tool": "datetime_tool",
            "error": f"Unknown action '{action}'. Use 'now', 'next_weekend', or 'date_range'.",
        }
    except Exception as exc:
        return {"ok": False, "tool": "datetime_tool", "error": str(exc)}


def _sanitize_filename(name: str, default_ext: str) -> str:
    stem = Path(name or "deliverable").name
    cleaned = re.sub(r"[^a-zA-Z0-9._-]", "_", stem).strip("._")
    if not cleaned:
        cleaned = "deliverable"
    if not cleaned.lower().endswith(default_ext):
        cleaned = f"{Path(cleaned).stem}{default_ext}"
    return cleaned


def write_markdown_file(
    filename: str,
    content: str,
    title: str | None = None,
    run_id: str | None = None,
) -> dict[str, Any]:
    """Save the final deliverable as a Markdown file inside outputs/."""
    if not content or not content.strip():
        return {
            "ok": False,
            "tool": "write_markdown_file",
            "error": "Markdown content cannot be empty.",
        }
    safe_name = _sanitize_filename(filename or "report.md", ".md")
    if run_id:
        safe_name = f"{run_id[:8]}_{safe_name}"
    target = (OUTPUTS_DIR / safe_name).resolve()
    if target.parent != OUTPUTS_DIR.resolve():
        return {"ok": False, "tool": "write_markdown_file", "error": "Invalid path."}

    body = content.strip()
    if title and not body.lstrip().startswith("#"):
        body = f"# {title.strip()}\n\n{body}"

    target.write_text(body + "\n", encoding="utf-8")
    return {
        "ok": True,
        "tool": "write_markdown_file",
        "summary": f"Saved Markdown report '{safe_name}' ({len(body)} chars).",
        "data": {
            "filename": safe_name,
            "path": str(target),
            "bytes": len(body.encode("utf-8")),
            "download_url": f"/api/files/{quote(safe_name)}",
            "markdown": body,
        },
    }


def draft_communication(
    kind: str,
    subject: str,
    body: str,
    to: str = "self@example.com",
    start_datetime: str | None = None,
    end_datetime: str | None = None,
    location: str = "",
    run_id: str | None = None,
) -> dict[str, Any]:
    """Generate a structured Email (.eml) or Calendar Invite (.ics) draft."""
    kind = (kind or "email").lower().strip()
    if kind not in ("email", "calendar"):
        return {
            "ok": False,
            "tool": "draft_communication",
            "error": "kind must be 'email' or 'calendar'.",
        }
    if not subject or not body:
        return {
            "ok": False,
            "tool": "draft_communication",
            "error": "Both 'subject' and 'body' are required.",
        }

    slug = re.sub(r"[^a-zA-Z0-9]+", "_", subject.lower()).strip("_")[:36] or "draft"
    prefix = f"{run_id[:8]}_" if run_id else ""

    if kind == "email":
        filename = _sanitize_filename(f"{prefix}{slug}.eml", ".eml")
        eml_text = (
            f"To: {to or 'recipient@example.com'}\n"
            f"Subject: {subject}\n"
            f"MIME-Version: 1.0\n"
            f"Content-Type: text/plain; charset=utf-8\n\n"
            f"{body.strip()}\n"
        )
        target = OUTPUTS_DIR / filename
        target.write_text(eml_text, encoding="utf-8")
        return {
            "ok": True,
            "tool": "draft_communication",
            "summary": f"Created email draft '{subject}' ({filename}).",
            "data": {
                "kind": "email",
                "to": to or "recipient@example.com",
                "subject": subject,
                "body": body.strip(),
                "filename": filename,
                "download_url": f"/api/files/{quote(filename)}",
                "file_content": eml_text,
            },
        }

    # Calendar invite (.ics)
    def _to_ics_dt(raw: str | None, fallback_hours_offset: int) -> str:
        if raw:
            for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
                try:
                    dt = datetime.strptime(raw.strip()[:19], fmt)
                    return dt.strftime("%Y%m%dT%H%M%S")
                except ValueError:
                    continue
        dt = datetime.now() + timedelta(days=1, hours=fallback_hours_offset)
        return dt.strftime("%Y%m%dT%H%M%S")

    dt_start = _to_ics_dt(start_datetime, 9)
    dt_end = _to_ics_dt(end_datetime, 11)
    uid = f"taskpilot-{prefix}{slug}@local"
    escaped_body = body.strip().replace("\n", "\\n")
    ics_text = (
        "BEGIN:VCALENDAR\r\n"
        "VERSION:2.0\r\n"
        "PRODID:-//TaskPilot//Autonomous Agent//EN\r\n"
        "BEGIN:VEVENT\r\n"
        f"UID:{uid}\r\n"
        f"DTSTAMP:{datetime.now(dt_timezone.utc).strftime('%Y%m%dT%H%M%SZ')}\r\n"
        f"DTSTART:{dt_start}\r\n"
        f"DTEND:{dt_end}\r\n"
        f"SUMMARY:{subject}\r\n"
        f"LOCATION:{location or 'TBD'}\r\n"
        f"DESCRIPTION:{escaped_body}\r\n"
        "END:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    )
    filename = _sanitize_filename(f"{prefix}{slug}.ics", ".ics")
    target = OUTPUTS_DIR / filename
    target.write_text(ics_text, encoding="utf-8")
    return {
        "ok": True,
        "tool": "draft_communication",
        "summary": f"Created calendar invite '{subject}' ({filename}).",
        "data": {
            "kind": "calendar",
            "subject": subject,
            "start_datetime": start_datetime or dt_start,
            "end_datetime": end_datetime or dt_end,
            "location": location or "TBD",
            "body": body.strip(),
            "filename": filename,
            "download_url": f"/api/files/{quote(filename)}",
            "file_content": ics_text,
        },
    }


TOOL_DESCRIPTIONS = [
    {
        "name": "web_search",
        "description": "Search the web for current prices, routes, venues, guides, or facts.",
        "args": '{"query": "string", "max_results": 5}',
    },
    {
        "name": "calculator",
        "description": "Safely compute arithmetic or check itemized costs against a budget_limit.",
        "args": '{"expression": "optional math string", "items": [{"name": "str", "category": "str", "cost": 0}], "budget_limit": 15000, "currency": "INR"}',
    },
    {
        "name": "datetime_tool",
        "description": "Get real current date/time, next weekend dates, or generate a multi-day date range.",
        "args": '{"action": "now|next_weekend|date_range", "timezone": "Asia/Kolkata", "start_date": "YYYY-MM-DD", "days": 3}',
    },
    {
        "name": "write_markdown_file",
        "description": "Save the comprehensive final deliverable report as a Markdown (.md) file.",
        "args": '{"filename": "report.md", "title": "Report Title", "content": "full markdown string"}',
    },
    {
        "name": "draft_communication",
        "description": "Create a downloadable Email (.eml) or Calendar Invite (.ics) draft.",
        "args": '{"kind": "email|calendar", "to": "email", "subject": "string", "body": "string", "start_datetime": "YYYY-MM-DDTHH:MM", "end_datetime": "YYYY-MM-DDTHH:MM", "location": "string"}',
    },
]


def execute_tool(name: str, args: dict[str, Any] | None, run_id: str | None = None) -> dict[str, Any]:
    """Dispatch a tool call by name with validated keyword arguments."""
    args = dict(args or {})
    tool_name = (name or "").strip()

    if tool_name == "web_search":
        return web_search(
            query=str(args.get("query", "")),
            max_results=int(args.get("max_results", 5) or 5),
        )
    if tool_name == "calculator":
        return calculator(
            expression=args.get("expression"),
            items=args.get("items"),
            budget_limit=args.get("budget_limit"),
            currency=str(args.get("currency", "INR") or "INR"),
        )
    if tool_name == "datetime_tool":
        return datetime_tool(
            action=str(args.get("action", "now")),
            timezone=str(args.get("timezone", "Asia/Kolkata") or "Asia/Kolkata"),
            start_date=args.get("start_date"),
            days=int(args.get("days", 3) or 3),
        )
    if tool_name == "write_markdown_file":
        return write_markdown_file(
            filename=str(args.get("filename", "deliverable.md")),
            content=str(args.get("content", "")),
            title=args.get("title"),
            run_id=run_id,
        )
    if tool_name == "draft_communication":
        return draft_communication(
            kind=str(args.get("kind", "email")),
            subject=str(args.get("subject", "")),
            body=str(args.get("body", "")),
            to=str(args.get("to", "self@example.com")),
            start_datetime=args.get("start_datetime"),
            end_datetime=args.get("end_datetime"),
            location=str(args.get("location", "")),
            run_id=run_id,
        )
    return {
        "ok": False,
        "tool": tool_name,
        "error": f"Unknown tool '{tool_name}'. Available tools: {[t['name'] for t in TOOL_DESCRIPTIONS]}.",
    }
