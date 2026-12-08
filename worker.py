"""Cloud-agnostic batch worker for Portfolio Advisor & Options Strategy Desk.

Executed identically across:
  - Local laptop/server (`RUN_BACKEND=local`, spawned by `api/server.py` or CLI)
  - Google Cloud Run Job (`RUN_BACKEND=cloud_run_job`)
  - AWS ECS Fargate Task (`RUN_BACKEND=aws_ecs`)
  - Cloud Scheduler / AWS EventBridge / GitHub Actions cron

Reads inputs from the database (`DATABASE_URL`, defaulting to local SQLite `data/advisor.db`),
runs the requested mode (`full_crew` or `options_desk`), streams task progress back to the DB,
and saves all reports, parsed Action Plan JSON, persistent checklist items, telemetry, and
track record updates cleanly to the DB.

CLI examples:
    uv run python worker.py --run-id <uuid>
    uv run python worker.py --mode options_desk --provider deepseek
    uv run python worker.py --mode full_crew
"""
from __future__ import annotations

import argparse
import os
import sys
import traceback
import uuid
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except ImportError:
    pass

# Cloud / headless worker never tries to pop open a local Streamlit browser window.
os.environ.setdefault("REPORT_VIEWER", "off")
os.environ.setdefault("CREWAI_DMN", "1")
os.environ["ADVISOR_WORKER_MANAGED"] = "1"

from db import repository as repo  # noqa: E402
from db.engine import get_session, init_db  # noqa: E402

TASK_TO_REPORT_KEY = {
    "events_calendar_task": "events",
    "market_context_task": "market",
    "holdings_fundamental_review_task": "holdings",
    "watchlist_screening_task": "watchlist",
    "technical_analysis_task": "technicals",
    "covered_call_task": "covered_calls",
    "options_strategy_task": "options",
    "risk_assessment_task": "risk",
    "portfolio_action_plan_task": "action_plan",
}


def _set_step(run_id: str, step: str, *, status: str | None = None) -> None:
    with get_session() as s:
        fields = {"current_step": step[:120]}
        if status:
            fields["status"] = status
        repo.update_run(s, run_id, **fields)


def _persist_task_outputs(run_id: str, crew_output, report_date: str) -> None:
    import report_formatter as rf

    tasks_out = getattr(crew_output, "tasks_output", None) or []
    with get_session() as s:
        for tout in tasks_out:
            tname = getattr(tout, "name", "") or ""
            key = TASK_TO_REPORT_KEY.get(tname)
            if not key:
                continue
            raw = str(getattr(tout, "raw", "") or "")
            if not raw.strip():
                continue
            parsed = None
            if key == "action_plan":
                parsed = rf.parse_action_plan(raw, report_date=report_date)
                raw = parsed["formatted_md"]
            repo.save_run_report(
                s,
                run_id,
                key,
                raw,
                parsed=parsed,
                is_degraded=raw.lstrip().startswith("> **DEGRADED REPORT**"),
            )


def _run_full_crew(run_id: str, provider: str) -> None:
    import json5
    import observability
    from crewai.project.crew_loader import load_crew

    os.environ["MODEL_PROVIDER"] = provider
    _set_step(run_id, "Loading portfolio & settings from database", status="fetching")

    with get_session() as s:
        holdings = repo.list_holdings(s)
        watchlist = repo.list_watchlist(s)
        _, cash_total = repo.list_cash(s)
        options_rows = repo.list_options_watchlist(s)
        settings = repo.get_all_settings(s)

    if not holdings:
        raise ValueError("Portfolio has no holdings in the database. Add at least one holding before running.")

    observability.set_progress_callback(lambda step: _set_step(run_id, step, status="running"))

    loaded = load_crew("crew.jsonc")
    crew = loaded[0] if isinstance(loaded, tuple) else loaded

    # Filter out options_strategy_task if disabled in DB settings or options_watchlist is empty.
    want_options = bool(settings.get("options_desk_enabled", True)) and bool(options_rows)
    if not want_options:
        crew.tasks = [t for t in crew.tasks if t.name != "options_strategy_task"]

    crew_cfg = json5.load(open(ROOT / "crew.jsonc"))
    inputs = dict(crew_cfg["inputs"])
    today_iso = date.today().isoformat()
    inputs.update({
        "current_date": today_iso,
        "file_date": today_iso.replace("-", ""),
        "portfolio_rows": holdings,
        "watchlist_rows": watchlist,
        "cash_total": cash_total,
        "options_rows": options_rows,
        "options_enabled": want_options,
        "risk_profile": settings.get("risk_profile") or repo.DEFAULT_RISK_PROFILE,
    })

    _set_step(run_id, "Fetching live market data snapshot", status="fetching")
    result = crew.kickoff(inputs=inputs)
    _persist_task_outputs(run_id, result, today_iso)


def _run_options_desk(run_id: str, provider: str) -> None:
    import agent_profiles
    import guardrails
    import models
    import observability
    import task_profiles
    from crewai import Agent, Crew, Process, Task
    from crewai.skills import load_skills
    from tools.options_strategy_chain import OptionsStrategyChainTool, build_options_dossier

    os.environ["MODEL_PROVIDER"] = provider
    _set_step(run_id, "Loading options watchlist from database", status="fetching")

    with get_session() as s:
        opt_rows = repo.list_options_watchlist(s)
    if not opt_rows:
        raise ValueError("Options watchlist is empty. Add at least one ticker in the Options tab first.")

    rows_str = [
        {
            "symbol": r["symbol"],
            "bias": r.get("bias", ""),
            "max_risk": r.get("max_risk", ""),
            "target_dte": "" if r.get("target_dte") is None else str(r["target_dte"]),
            "notes": r.get("notes", ""),
        }
        for r in opt_rows
    ]
    symbols = [r["symbol"] for r in rows_str]

    _set_step(run_id, f"Pre-fetching options chains for {', '.join(symbols[:5])}", status="fetching")
    dossier, _ = build_options_dossier(rows_str)

    today_iso = date.today().isoformat()
    file_date = today_iso.replace("-", "")
    spec = models.spec("options_strategist")
    llm = models.make_llm(spec)

    a_prof = agent_profiles.load()["options_strategist"]
    t_prof = task_profiles.load()["options_strategy_task"]
    skills_root = ROOT / "skills"
    all_skills = load_skills([skills_root]) if skills_root.is_dir() else []
    skills = [sk for sk in all_skills if sk.name == "options-strategy-desk"] or all_skills

    guardrails.RUN_SYMBOLS["options"] = symbols
    guardrails._attempts.clear()

    inputs = {
        "current_date": today_iso,
        "file_date": file_date,
        "options_symbols": ", ".join(symbols),
        "data_options": dossier,
    }
    desc = agent_profiles.fill(t_prof["description"], inputs)
    exp_out = agent_profiles.fill(t_prof["expected_output"], inputs)

    observability.set_progress_callback(lambda step: _set_step(run_id, step, status="running"))
    agent = Agent(
        role="Options Strategy Desk Director",
        goal=a_prof["goal"],
        backstory=a_prof["backstory"],
        llm=llm,
        tools=[OptionsStrategyChainTool()],
        skills=skills,
        allow_delegation=False,
        max_iter=10,
        max_execution_time=600,
        max_rpm=20,
        max_retry_limit=2,
        respect_context_window=True,
        inject_date=True,
        date_format="%Y-%m-%d",
        verbose=True,
    )
    task = Task(
        name="options_strategy_task",
        description=desc,
        expected_output=exp_out,
        agent=agent,
        markdown=True,
        output_file=f"output/{file_date}_08_options_strategies.md",
        guardrails=[guardrails.check_options_strategy],
        guardrail_max_retries=2,
    )
    crew = Crew(
        name="Options Strategy Desk",
        agents=[agent],
        tasks=[task],
        process=Process.sequential,
        verbose=True,
        before_kickoff_callbacks=[observability.start_run],
        after_kickoff_callbacks=[observability.finish_run],
    )
    _set_step(run_id, "Running Options Strategy Desk Director", status="running")
    result = crew.kickoff(inputs=inputs)
    _persist_task_outputs(run_id, result, today_iso)


def execute_run(run_id: str) -> int:
    import observability

    init_db()
    with get_session() as s:
        run = repo.get_run(s, run_id)
        if not run:
            raise ValueError(f"Run {run_id!r} not found in database")
        mode = run["mode"]
        provider = run["provider"]

    try:
        if mode == "options_desk":
            _run_options_desk(run_id, provider)
        else:
            _run_full_crew(run_id, provider)

        snap = observability.get_run_snapshot()
        with get_session() as s:
            repo.update_run(
                s,
                run_id,
                status="completed",
                current_step="Completed",
                finished_at=datetime.now(timezone.utc),
                duration_sec=snap["duration_sec"],
                est_cost_usd=snap["est_cost_usd"],
                tokens_in=snap["tokens_in"],
                tokens_out=snap["tokens_out"],
                degraded_count=snap["degraded_count"],
                data_issues_count=snap["data_issues_count"],
                summary_md=snap["summary_md"],
                tasks=snap["tasks"],
            )
        return 0
    except Exception as exc:  # noqa: BLE001
        tb = traceback.format_exc()[-2000:]
        snap = observability.get_run_snapshot()
        with get_session() as s:
            repo.update_run(
                s,
                run_id,
                status="failed",
                current_step="Failed",
                finished_at=datetime.now(timezone.utc),
                duration_sec=snap.get("duration_sec"),
                est_cost_usd=snap.get("est_cost_usd"),
                tokens_in=snap.get("tokens_in", 0),
                tokens_out=snap.get("tokens_out", 0),
                error=f"{exc}\n\n{tb}",
                summary_md=snap.get("summary_md", ""),
                tasks=snap.get("tasks", []),
            )
        print(f"Worker run {run_id} FAILED: {exc}", file=sys.stderr)
        return 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Cloud-agnostic CrewAI batch worker.")
    ap.add_argument("--run-id", help="Existing run ID in DB (also reads RUN_ID env var).")
    ap.add_argument("--mode", choices=["full_crew", "options_desk"], default="full_crew")
    ap.add_argument("--provider", help="Override model provider (gemini, deepseek, openai, anthropic).")
    args = ap.parse_args(argv)

    init_db()
    run_id = args.run_id or os.getenv("RUN_ID")
    if not run_id:
        with get_session() as s:
            settings = repo.get_all_settings(s)
            prov = args.provider or settings.get("model_provider", "gemini")
            run_id = f"run-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"
            repo.create_run(s, run_id=run_id, mode=args.mode, provider=prov)
        print(f"Created run {run_id} (mode={args.mode}, provider={prov})")

    return execute_run(run_id)


if __name__ == "__main__":
    raise SystemExit(main())
