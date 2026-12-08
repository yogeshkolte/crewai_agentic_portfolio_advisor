"""Standalone on-demand runner for the Options Strategy Desk Director.

Reads tickers (and optional overrides) from `data/options.csv`, pre-fetches full calls+puts
chains, Black-Scholes Greeks, IV vs HV20/HV60, skew, term structure, expected moves, technical
support/resistance, earnings/ex-div dates, and US macro catalysts in parallel, then runs ONE
CrewAI agent backed by the `skills/options-strategy-desk` skill to produce an institutional
Level 4 options strategy report.

Examples:
    uv run python options_strategist.py                           # reads data/options.csv
    uv run python options_strategist.py --symbols AAPL,MSFT,COPX  # ad-hoc ticker list
    uv run python options_strategist.py --file data/options.example.csv
    uv run python options_strategist.py --provider deepseek       # override provider
    uv run python options_strategist.py --model gemini/gemini-4-neon --effort low
    uv run python options_strategist.py --dry-run                 # print pre-fetched dossier only (0 LLM tokens)
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date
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


def _parse_rows(args: argparse.Namespace) -> list[dict[str, str]]:
    from tools.options_strategy_chain import load_options_csv

    if args.symbols:
        syms = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
        seen: set[str] = set()
        rows = []
        for s in syms:
            if s not in seen:
                seen.add(s)
                rows.append({"symbol": s, "bias": args.bias or "", "max_risk": args.max_risk or "", "target_dte": str(args.dte or ""), "notes": ""})
        return rows

    rows: list[dict[str, str]] = []
    if not args.file and os.getenv("INPUT_SOURCE", "auto").strip().lower() != "csv":
        try:
            from db import repository as repo
            from db.engine import DEFAULT_SQLITE_PATH, get_session

            if os.getenv("DATABASE_URL", "").strip() or DEFAULT_SQLITE_PATH.exists():
                with get_session() as s:
                    db_rows = repo.list_options_watchlist(s)
                if db_rows:
                    rows = [
                        {
                            "symbol": str(r.get("symbol", "")).strip().upper(),
                            "bias": str(r.get("bias", "") or ""),
                            "max_risk": str(r.get("max_risk", "") or ""),
                            "target_dte": "" if r.get("target_dte") is None else str(r.get("target_dte")),
                            "notes": str(r.get("notes", "") or ""),
                        }
                        for r in db_rows
                        if str(r.get("symbol", "")).strip()
                    ]
                    print(f"Options watchlist loaded from database ({len(rows)} symbol(s); set INPUT_SOURCE=csv to use CSV)")
        except Exception:  # noqa: BLE001
            rows = []

    if not rows:
        path = Path(args.file) if args.file else (ROOT / "data" / "options.csv")
        rows = load_options_csv(path)
    if args.bias or args.max_risk or args.dte:
        for r in rows:
            if args.bias and not r.get("bias"):
                r["bias"] = args.bias
            if args.max_risk and not r.get("max_risk"):
                r["max_risk"] = args.max_risk
            if args.dte and not r.get("target_dte"):
                r["target_dte"] = str(args.dte)
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run the dedicated Options Strategy Desk agent on data/options.csv.")
    ap.add_argument("--file", help="Path to options CSV (default: data/options.csv).")
    ap.add_argument("--symbols", help="Comma-separated ticker list overriding options.csv (e.g. AAPL,MSFT,COPX).")
    ap.add_argument("--bias", help="Default directional bias override (bullish, bearish, neutral, income).")
    ap.add_argument("--max-risk", dest="max_risk", help="Default max dollar risk per trade (e.g. $2500).")
    ap.add_argument("--dte", type=int, help="Target core DTE (default: 38).")
    ap.add_argument("--provider", help="Model provider from models.jsonc (gemini, deepseek, openai, anthropic).")
    ap.add_argument("--model", help='Explicit model override, e.g. "deepseek/deepseek-v4-pro".')
    ap.add_argument("--effort", choices=["minimal", "low", "medium", "high", "max"], help="Reasoning effort with --model.")
    ap.add_argument("--dry-run", action="store_true", help="Only pre-fetch and print the options dossier (no LLM call).")
    ap.add_argument("--no-viewer", action="store_true", help="Do not auto-open the Streamlit report viewer on finish.")
    args = ap.parse_args(argv)

    if args.provider:
        os.environ["MODEL_PROVIDER"] = args.provider
    if args.no_viewer:
        os.environ["REPORT_VIEWER"] = "off"

    rows = _parse_rows(args)
    if not rows:
        print("No symbols found in options.csv (or --symbols).", file=sys.stderr)
        return 1

    symbols = [r["symbol"] for r in rows]
    print(f"Pre-fetching full options dossier for {len(symbols)} symbol(s): {', '.join(symbols)}...")

    from tools.options_strategy_chain import OptionsStrategyChainTool, build_options_dossier

    dossier, issues = build_options_dossier(rows)
    if issues:
        print("Data warnings: " + "; ".join(issues))

    today_iso = date.today().isoformat()
    file_date = today_iso.replace("-", "")
    out_dir = ROOT / "output"
    out_dir.mkdir(parents=True, exist_ok=True)
    dossier_path = out_dir / f"{file_date}_08_options_dossier.md"
    dossier_path.write_text(dossier, encoding="utf-8")

    if args.dry_run:
        print(f"Dry run complete. Saved dossier ({len(dossier):,} chars) to {dossier_path}\n")
        print(dossier[:4000])
        if len(dossier) > 4000:
            print(f"\n... [{len(dossier) - 4000:,} more chars in {dossier_path}]")
        return 0

    import agent_profiles
    import guardrails
    import models
    import observability
    import task_profiles
    from crewai import Agent, Crew, Process, Task
    from crewai.skills import load_skills

    # Build LLM
    if args.model:
        spec = {"model": args.model}
        if args.effort:
            spec["reasoning_effort"] = args.effort
        llm = models.make_llm(spec)
    else:
        spec = models.spec("options_strategist")
        if args.effort:
            spec = {**spec, "reasoning_effort": args.effort}
        llm = models.make_llm(spec)

    # Check API key early
    missing = models.missing_keys() if not args.model else []
    if missing:
        print("Missing API keys: " + "; ".join(missing), file=sys.stderr)
        return 1

    # Load agent & task text from shared YAML profiles + institutional skill
    a_prof = agent_profiles.load()["options_strategist"]
    t_prof = task_profiles.load()["options_strategy_task"]
    skills_root = ROOT / "skills"
    all_skills = load_skills([skills_root]) if skills_root.is_dir() else []
    skills = [s for s in all_skills if s.name == "options-strategy-desk"] or all_skills

    # Populate guardrail context so options_strategy_checks knows expected symbols & earnings dates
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
    out_file = f"output/{file_date}_08_options_strategies.md"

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
        output_file=out_file,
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
        output_log_file="output/crew_run.log",
    )

    print(f"Running Options Strategy Desk ({spec['model']}) with skill '{skills[0].name if skills else 'none'}'...")
    result = crew.kickoff(inputs=inputs)
    print(f"\nSaved options strategy report: {out_file}")
    print(str(result.raw)[:600])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
