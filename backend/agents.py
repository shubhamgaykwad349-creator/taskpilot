"""Multi-agent orchestrator: Planner, Executor, and Critic running Plan → Act → Observe → Reflect → Re-plan."""

from __future__ import annotations

import json
from typing import Any, Callable

from .config import settings
from .llm import DemoSimulatorLLM, GeminiLLM
from .tools import TOOL_DESCRIPTIONS, execute_tool

EmitFn = Callable[[str, dict[str, Any]], None]


PLANNER_SYSTEM = """You are the Planner Agent in TaskPilot.
Given a user goal, decompose it into a clear, actionable plan with explicit constraints and ordered steps.
Available tools the Executor can use:
{tools}

Return strict JSON:
{{
  "summary": "1-sentence plan objective",
  "constraints": ["explicit constraint 1", "..."],
  "steps": ["step 1", "step 2", "..."]
}}"""

REPLAN_SYSTEM = """You are the Planner Agent in TaskPilot performing a Re-plan.
A tool failed, a budget/time constraint was violated, or the Critic flagged issues.
Explain the revised strategy clearly in `summary` and provide updated remaining `steps` (strict JSON):
{{
  "summary": "Why and how the plan changed",
  "constraints": ["..."],
  "steps": ["revised step 1", "..."]
}}"""

EXECUTOR_ACTION_SYSTEM = """You are the Executor Agent in TaskPilot running a ReAct loop (max {max_steps} steps).
Available tools:
{tools}

Rules:
1. Pick ONE real tool per step until the goal is complete, OR set "finish": true ONLY AFTER you have verified constraints with `calculator` (if numbers/budgets exist), created any requested email/calendar drafts with `draft_communication`, and saved the final report using `write_markdown_file`.
2. Never fabricate tool results. Base your final Markdown report on actual observations.
3. Return strict JSON:
If calling a tool:
{{"thought": "why this tool is next", "tool": "tool_name", "args": {{...}}}}
If finishing:
{{"thought": "why all goal requirements are satisfied", "finish": true}}"""

EXECUTOR_REFLECT_SYSTEM = """You are the Executor Agent reflecting on a tool observation.
Check if:
1) The tool failed (`ok == false`), OR
2) A budget/constraint was violated (`within_budget == false` or goal constraint broken).
If either happened, set `"status": "adapt"` and explain WHY in `reflection` and `adaptation_reason` so the Planner can re-plan.
Otherwise set `"status": "ok"`.

Return strict JSON:
{{
  "reflection": "concise evaluation of what we learned and whether constraints hold",
  "status": "ok" | "adapt",
  "adaptation_reason": "short reason if status=='adapt', else empty string"
}}"""

CRITIC_SYSTEM = """You are the Critic Agent in TaskPilot.
Review the user's goal, executed steps, constraint checks, drafts, and the final Markdown deliverable BEFORE finishing.
Verify:
- Did we stay within all budgets/limits/time constraints?
- Were real tool outputs used (dates, calculations, drafts, Markdown file)?
- Is the deliverable complete and accurate?

Return strict JSON:
{{
  "approved": true | false,
  "score": 0-100,
  "summary": "concise verdict",
  "issues": ["list any unmet constraint or missing item"],
  "suggestions": ["concrete fix if not approved"]
}}"""


def _tools_prompt() -> str:
    return "\n".join(f"- {t['name']}: {t['description']} | args: {t['args']}" for t in TOOL_DESCRIPTIONS)


def run_taskpilot(
    goal: str,
    run_id: str,
    emit: EmitFn,
    max_steps: int | None = None,
    demo_mode: bool = False,
    api_key_override: str | None = None,
    stop_check: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """Execute the full multi-agent pipeline and stream SSE events via `emit`."""
    limit = max(1, min(int(max_steps or settings.max_steps), 10))
    tools_text = _tools_prompt()

    if demo_mode:
        sim = DemoSimulatorLLM(goal)
        llm: GeminiLLM | None = None
        mode_label = "demo"
    else:
        sim = None
        llm = GeminiLLM(api_key=api_key_override)
        mode_label = f"gemini:{llm.model}"

    emit("status", {"phase": "Planner", "message": "Analyzing goal and creating initial plan...", "mode": mode_label, "max_steps": limit})

    # 1. Initial Plan (Planner Agent)
    if sim:
        current_plan = sim.plan(goal)
    else:
        assert llm is not None
        current_plan = llm.generate_json(
            PLANNER_SYSTEM.format(tools=tools_text),
            f"User Goal: {goal}",
        )
    emit("plan", {"agent": "Planner", "revision": 1, "plan": current_plan})

    history: list[dict[str, Any]] = []
    drafts: list[dict[str, Any]] = []
    deliverable: dict[str, Any] | None = None
    plan_revision = 1
    critic_feedback: dict[str, Any] | None = None

    # 2. Executor Loop (max 10 steps)
    step = 0
    while step < limit:
        if stop_check and stop_check():
            emit("error", {"message": "Run stopped by user."})
            return {"status": "stopped", "steps": step}

        step += 1
        emit("step_start", {"step": step, "max_steps": limit, "agent": "Executor"})

        # Decide next action
        if sim:
            decision = sim.next_action(step, history, current_plan)
        else:
            assert llm is not None
            context_payload = {
                "goal": goal,
                "current_plan": current_plan,
                "critic_feedback": critic_feedback,
                "steps_used": step - 1,
                "max_steps": limit,
                "history_summary": _compact_history(history),
            }
            decision = llm.generate_json(
                EXECUTOR_ACTION_SYSTEM.format(max_steps=limit, tools=tools_text),
                json.dumps(context_payload, ensure_ascii=False),
            )

        thought = str(decision.get("thought", "Determining next action...")).strip()
        emit("thought", {"step": step, "agent": "Executor", "thought": thought})

        # If Executor wants to finish, run Critic Agent first!
        if decision.get("finish"):
            # Ensure deliverable exists before Critic review
            if deliverable is None:
                fallback_md = _build_fallback_markdown(goal, history, drafts)
                obs = execute_tool(
                    "write_markdown_file",
                    {"filename": "taskpilot_report.md", "title": "TaskPilot Deliverable", "content": fallback_md},
                    run_id=run_id,
                )
                if obs.get("ok"):
                    deliverable = obs["data"]
                    emit("deliverable", deliverable)

            emit("status", {"phase": "Critic", "message": "Critic Agent reviewing deliverable and constraints..."})
            if sim:
                critic_result = sim.critic_review(history, deliverable is not None, len(drafts))
            else:
                assert llm is not None
                critic_payload = {
                    "goal": goal,
                    "plan": current_plan,
                    "history": _compact_history(history),
                    "drafts_count": len(drafts),
                    "deliverable_excerpt": (deliverable or {}).get("markdown", "")[:3500],
                }
                critic_result = llm.generate_json(CRITIC_SYSTEM, json.dumps(critic_payload, ensure_ascii=False))

            emit("critic", {"step": step, "agent": "Critic", "review": critic_result})

            if critic_result.get("approved", True) or step >= limit:
                emit("status", {"phase": "Complete", "message": "Goal completed and approved by Critic."})
                emit(
                    "done",
                    {
                        "steps_used": step,
                        "max_steps": limit,
                        "approved": bool(critic_result.get("approved", True)),
                        "deliverable": deliverable,
                        "drafts": drafts,
                        "critic": critic_result,
                    },
                )
                return {"status": "completed", "steps": step, "deliverable": deliverable, "drafts": drafts}

            # Critic rejected & steps remain -> Re-plan!
            critic_feedback = critic_result
            reason = "; ".join(critic_result.get("issues") or ["Critic requested improvements"])
            plan_revision += 1
            emit("adaptation", {"step": step, "agent": "Planner", "reason": f"Critic requested revision: {reason}"})
            if sim:
                current_plan = sim.replan(reason, current_plan)
            else:
                assert llm is not None
                current_plan = llm.generate_json(
                    REPLAN_SYSTEM,
                    json.dumps({"goal": goal, "reason": reason, "critic": critic_result, "current_plan": current_plan}),
                )
            emit("plan", {"agent": "Planner", "revision": plan_revision, "plan": current_plan})
            continue

        # Execute Tool
        tool_name = str(decision.get("tool", "")).strip()
        tool_args = decision.get("args") if isinstance(decision.get("args"), dict) else {}
        emit("tool_call", {"step": step, "agent": "Executor", "tool": tool_name, "args": tool_args})

        observation = execute_tool(tool_name, tool_args, run_id=run_id)
        emit("observation", {"step": step, "agent": "Executor", "tool": tool_name, "observation": _sanitize_obs_for_sse(observation)})

        if observation.get("ok"):
            if tool_name == "write_markdown_file":
                deliverable = observation["data"]
                emit("deliverable", deliverable)
            elif tool_name == "draft_communication":
                drafts.append(observation["data"])
                emit("draft", observation["data"])

        # Reflect on Observation
        if sim:
            reflection_obj = sim.reflect(tool_name, observation)
        else:
            assert llm is not None
            reflect_payload = {
                "goal": goal,
                "step": step,
                "thought": thought,
                "tool": tool_name,
                "args": tool_args,
                "observation": _sanitize_obs_for_sse(observation),
            }
            reflection_obj = llm.generate_json(EXECUTOR_REFLECT_SYSTEM, json.dumps(reflect_payload, ensure_ascii=False))

        emit("reflection", {"step": step, "agent": "Executor", "reflection": reflection_obj})

        history.append(
            {
                "step": step,
                "thought": thought,
                "tool": tool_name,
                "args": tool_args,
                "observation": observation,
                "reflection": reflection_obj,
            }
        )

        # Adapt / Re-plan if reflection flagged failure or constraint violation
        if reflection_obj.get("status") == "adapt" and step < limit:
            reason = str(reflection_obj.get("adaptation_reason") or reflection_obj.get("reflection") or "Constraint or tool issue")
            plan_revision += 1
            emit("adaptation", {"step": step, "agent": "Planner", "reason": reason})
            if sim:
                current_plan = sim.replan(reason, current_plan)
            else:
                assert llm is not None
                current_plan = llm.generate_json(
                    REPLAN_SYSTEM,
                    json.dumps(
                        {
                            "goal": goal,
                            "reason": reason,
                            "observation": _sanitize_obs_for_sse(observation),
                            "current_plan": current_plan,
                        },
                        ensure_ascii=False,
                    ),
                )
            emit("plan", {"agent": "Planner", "revision": plan_revision, "plan": current_plan})

    # Reached max_steps without explicit finish -> finalize gracefully + Critic pass
    if deliverable is None:
        fallback_md = _build_fallback_markdown(goal, history, drafts)
        obs = execute_tool(
            "write_markdown_file",
            {"filename": "taskpilot_report.md", "title": "TaskPilot Deliverable", "content": fallback_md},
            run_id=run_id,
        )
        if obs.get("ok"):
            deliverable = obs["data"]
            emit("deliverable", deliverable)

    emit("status", {"phase": "Critic", "message": "Max steps reached. Critic Agent performing final review..."})
    if sim:
        critic_result = sim.critic_review(history, deliverable is not None, len(drafts))
    else:
        assert llm is not None
        critic_result = llm.generate_json(
            CRITIC_SYSTEM,
            json.dumps(
                {
                    "goal": goal,
                    "plan": current_plan,
                    "history": _compact_history(history),
                    "drafts_count": len(drafts),
                    "deliverable_excerpt": (deliverable or {}).get("markdown", "")[:3500],
                },
                ensure_ascii=False,
            ),
        )
    emit("critic", {"step": step, "agent": "Critic", "review": critic_result})
    emit(
        "done",
        {
            "steps_used": step,
            "max_steps": limit,
            "approved": bool(critic_result.get("approved", True)),
            "deliverable": deliverable,
            "drafts": drafts,
            "critic": critic_result,
        },
    )
    return {"status": "completed", "steps": step, "deliverable": deliverable, "drafts": drafts}


def _sanitize_obs_for_sse(obs: dict[str, Any]) -> dict[str, Any]:
    """Keep SSE payloads compact while preserving full structured details."""
    copied = dict(obs)
    data = copied.get("data")
    if isinstance(data, dict):
        d_copy = dict(data)
        if "markdown" in d_copy and len(str(d_copy["markdown"])) > 600:
            d_copy["markdown_preview"] = str(d_copy.pop("markdown"))[:600] + "..."
        d_copy.pop("file_content", None)
        copied["data"] = d_copy
    return copied


def _compact_history(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    compact = []
    for item in history:
        obs = _sanitize_obs_for_sse(item.get("observation", {}))
        compact.append(
            {
                "step": item.get("step"),
                "tool": item.get("tool"),
                "args": item.get("args"),
                "ok": obs.get("ok"),
                "summary": obs.get("summary") or obs.get("error"),
                "data": obs.get("data"),
                "reflection": item.get("reflection", {}).get("reflection"),
            }
        )
    return compact


def _build_fallback_markdown(goal: str, history: list[dict[str, Any]], drafts: list[dict[str, Any]]) -> str:
    lines = [f"# TaskPilot Deliverable\n\n**Goal:** {goal}\n\n## Execution Summary"]
    for item in history:
        obs = item.get("observation", {})
        status = "OK" if obs.get("ok") else "FAILED"
        summary = obs.get("summary") or obs.get("error") or ""
        lines.append(f"- **Step {item.get('step')} (`{item.get('tool')}` · {status}):** {summary}")
    if drafts:
        lines.append("\n## Generated Drafts")
        for d in drafts:
            lines.append(f"- **{d.get('kind', '').upper()}:** {d.get('subject')} (`{d.get('filename')}`)")
    return "\n".join(lines)
