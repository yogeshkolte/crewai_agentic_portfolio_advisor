"""Idempotent database seeder: imports local data/*.csv, settings, track record, and recent output/runs/.

Safe to run repeatedly (only seeds tables that are empty unless `--force` is passed):
    uv run python db/seed.py
    uv run python db/seed.py --force
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from db.engine import get_session, init_db
from db import repository as repo

REPORT_SUFFIX_MAP = {
    "07_action_plan.md": "action_plan",
    "08_options_strategies.md": "options",
    "06_risk.md": "risk",
    "04_technicals.md": "technicals",
    "02_holdings_fundamentals.md": "holdings",
    "03_watchlist_screen.md": "watchlist",
    "01_market_context.md": "market",
    "events_calendar.md": "events",
    "05_covered_calls.md": "covered_calls",
}


def _strip_jsonc(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"(?m)(^|[^:])//.*$", r"\1", text)


def _parse_summary_meta(text: str) -> dict:
    fields = dict(re.findall(r"\*\*([^*:]+):\*\*\s*([^|\n]+)", text))
    status = fields.get("Status", "completed").strip().lower()
    prov = fields.get("LLM provider", "gemini").split("(")[0].strip().lower()
    cost_m = re.search(r"\$(\d+(?:\.\d+)?)", fields.get("Estimated cost", ""))
    dur_s = fields.get("Duration", "")
    dur_sec = None
    m_min = re.search(r"(\d+)m\s*(\d+)s", dur_s)
    m_sec = re.search(r"(\d+)s", dur_s)
    if m_min:
        dur_sec = int(m_min.group(1)) * 60 + int(m_min.group(2))
    elif m_sec:
        dur_sec = int(m_sec.group(1))
    tok_s = fields.get("Tokens", "")
    m_in = re.search(r"([\d,]+)\s+in", tok_s)
    m_out = re.search(r"([\d,]+)\s+out", tok_s)
    return {
        "status": status if status in ("completed", "failed", "running") else "completed",
        "provider": prov or "gemini",
        "est_cost_usd": float(cost_m.group(1)) if cost_m else None,
        "duration_sec": float(dur_sec) if dur_sec is not None else None,
        "tokens_in": int(m_in.group(1).replace(",", "")) if m_in else 0,
        "tokens_out": int(m_out.group(1).replace(",", "")) if m_out else 0,
        "degraded_count": int(re.search(r"\d+", fields.get("Degraded reports", "0")).group()) if re.search(r"\d+", fields.get("Degraded reports", "0")) else 0,
        "data_issues_count": int(re.search(r"\d+", fields.get("Data issues", "0")).group()) if re.search(r"\d+", fields.get("Data issues", "0")) else 0,
    }


def seed_all(*, force: bool = False, max_runs: int = 12) -> dict[str, int]:
    init_db()
    stats: dict[str, int] = {}

    with get_session() as s:
        # 1. Holdings
        pf = ROOT / "data" / "portfolio.csv"
        if pf.exists() and (force or not repo.list_holdings(s)):
            items, _ = repo.parse_holdings_csv_text(pf.read_text(encoding="utf-8-sig"))
            res = repo.import_holdings(s, items, mode="replace" if force else "add")
            stats["holdings"] = res["total_after"]

        # 2. Cash
        cf = ROOT / "data" / "cash.csv"
        existing_cash, _ = repo.list_cash(s)
        if cf.exists() and (force or not existing_cash):
            with cf.open(newline="", encoding="utf-8-sig") as f:
                cnt = 0
                for r in csv.DictReader(f):
                    lbl = (r.get("account") or r.get("label") or "").strip()
                    amt = repo._to_float(r.get("amount"))
                    if lbl and amt is not None:
                        repo.upsert_cash(s, lbl, amt)
                        cnt += 1
                stats["cash_accounts"] = cnt

        # 3. Watchlist
        wf = ROOT / "data" / "watchlist.csv"
        if wf.exists() and (force or not repo.list_watchlist(s)):
            items, _ = repo.parse_watchlist_csv_text(wf.read_text(encoding="utf-8-sig"))
            res = repo.import_watchlist(s, items, mode="replace" if force else "add")
            stats["watchlist"] = res["total_after"]

        # 4. Options Watchlist
        of = ROOT / "data" / "options.csv"
        if of.exists() and (force or not repo.list_options_watchlist(s)):
            items, _ = repo.parse_options_csv_text(of.read_text(encoding="utf-8-sig"))
            res = repo.import_options_watchlist(s, items, mode="replace" if force else "add")
            stats["options_watchlist"] = res["total_after"]

        # 5. Settings (risk_profile from crew.jsonc, default provider from models.jsonc)
        if force or repo.get_setting(s, "risk_profile") is None:
            crew_p = ROOT / "crew.jsonc"
            if crew_p.exists():
                try:
                    crew_data = json.loads(_strip_jsonc(crew_p.read_text()))
                    rp = crew_data.get("inputs", {}).get("risk_profile")
                    if isinstance(rp, dict):
                        repo.set_setting(s, "risk_profile", rp)
                except Exception:
                    repo.set_setting(s, "risk_profile", repo.DEFAULT_RISK_PROFILE)
        if force or repo.get_setting(s, "model_provider") is None:
            mp = ROOT / "models.jsonc"
            if mp.exists():
                try:
                    md = json.loads(_strip_jsonc(mp.read_text()))
                    repo.set_setting(s, "model_provider", md.get("provider", "gemini"))
                except Exception:
                    repo.set_setting(s, "model_provider", "gemini")

        # 6. Track record ledger
        rec_csv = ROOT / "data" / "track_record" / "recommendations.csv"
        if rec_csv.exists() and (force or not repo.list_track_record_recs(s)):
            with rec_csv.open(newline="", encoding="utf-8-sig") as f:
                stats["track_record_recs"] = repo.upsert_track_record_recs(s, list(csv.DictReader(f)))
        sc_csv = ROOT / "data" / "track_record" / "watchlist_scores.csv"
        if sc_csv.exists() and (force or not repo.list_track_record_scores(s)):
            with sc_csv.open(newline="", encoding="utf-8-sig") as f:
                stats["track_record_scores"] = repo.upsert_track_record_scores(s, list(csv.DictReader(f)))

        # 7. Recent historical runs from output/runs/
        runs_dir = ROOT / "output" / "runs"
        existing_runs = {r["id"] for r in repo.list_runs(s, limit=100)}
        if runs_dir.is_dir():
            imported_runs = 0
            folders = sorted((d for d in runs_dir.iterdir() if d.is_dir()), reverse=True)[:max_runs]
            for d in folders:
                if import_run_dir(s, d, existing_runs=existing_runs, force=force):
                    imported_runs += 1
            if imported_runs:
                stats["runs_imported"] = imported_runs
    return stats


def import_run_dir(
    session,
    run_dir: Path,
    *,
    existing_runs: set[str] | None = None,
    force: bool = False,
) -> bool:
    """Import a single output/runs/<YYYY-MM-DD_HHMMSS>/ folder into the database."""
    import report_formatter as rf

    run_id = f"local-{run_dir.name}"
    if existing_runs is None:
        existing_runs = {r["id"] for r in repo.list_runs(session, limit=200)}
    if run_id in existing_runs and not force:
        return False
    try:
        # output/runs/<YYYY-MM-DD_HHMMSS> folders are named in local wall-clock time (observability.py);
        # convert to true UTC so CLI runs and Web App runs share one consistent UTC timeline.
        local_tz = datetime.now().astimezone().tzinfo
        started = datetime.strptime(run_dir.name, "%Y-%m-%d_%H%M%S").replace(tzinfo=local_tz).astimezone(timezone.utc)
    except ValueError:
        return False

    summary_p = run_dir / "summary.md"
    summary_md = summary_p.read_text(encoding="utf-8", errors="replace") if summary_p.exists() else ""
    meta = _parse_summary_meta(summary_md) if summary_md else {"status": "completed", "provider": "gemini"}
    dur_sec = meta.get("duration_sec")
    finished = started + timedelta(seconds=float(dur_sec)) if dur_sec is not None else started

    # Skip importing output/runs/<ts> as a duplicate `local-*` row if a Web/Worker `run-*`
    # with the same provider already exists within ±120s of this folder's timestamp.
    if not force:
        for existing in repo.list_runs(session, limit=200):
            if existing["id"].startswith("run-") and existing.get("started_at"):
                try:
                    ex_dt = datetime.fromisoformat(existing["started_at"].replace("Z", "+00:00"))
                except ValueError:
                    continue
                if abs((ex_dt - started).total_seconds()) <= 120 and existing.get("provider") == meta["provider"]:
                    return False

    md_files = list(run_dir.glob("*.md"))
    has_plan = any(f.name.endswith("07_action_plan.md") for f in md_files)
    has_opts = any(f.name.endswith("08_options_strategies.md") for f in md_files)
    mode = "options_desk" if (has_opts and not has_plan) else "full_crew"

    if run_id not in existing_runs:
        repo.create_run(session, run_id=run_id, mode=mode, provider=meta["provider"])
        existing_runs.add(run_id)
    repo.update_run(
        session,
        run_id,
        status=meta["status"],
        current_step="Completed" if meta["status"] == "completed" else meta["status"].title(),
        started_at=started,
        finished_at=finished,
        duration_sec=meta.get("duration_sec"),
        est_cost_usd=meta.get("est_cost_usd"),
        tokens_in=meta.get("tokens_in", 0),
        tokens_out=meta.get("tokens_out", 0),
        degraded_count=meta.get("degraded_count", 0),
        data_issues_count=meta.get("data_issues_count", 0),
        summary_md=summary_md,
    )
    for f in md_files:
        rep_key = next((k for suf, k in REPORT_SUFFIX_MAP.items() if f.name.endswith(suf)), None)
        if not rep_key:
            continue
        raw = f.read_text(encoding="utf-8", errors="replace")
        parsed = None
        if rep_key == "action_plan":
            parsed = rf.parse_action_plan(raw, report_date=rf._date_from_filename(f))
            raw = parsed["formatted_md"]
        repo.save_run_report(
            session,
            run_id,
            rep_key,
            raw,
            parsed=parsed,
            is_degraded=raw.lstrip().startswith("> **DEGRADED REPORT**"),
        )
    return True


def sync_run_dir_to_db(run_dir: Path, *, force: bool = True) -> str | None:
    """Sync a finished CLI run directory into SQLite/Postgres if a DB is configured or present."""
    import os
    from db.engine import DEFAULT_SQLITE_PATH

    if not (os.getenv("DATABASE_URL", "").strip() or DEFAULT_SQLITE_PATH.exists()):
        return None
    init_db()
    with get_session() as s:
        if import_run_dir(s, run_dir, force=force):
            return f"local-{run_dir.name}"
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description="Seed SQLite/Postgres database from local data/*.csv and output/runs/.")
    ap.add_argument("--force", action="store_true", help="Overwrite/re-sync existing records.")
    ap.add_argument("--max-runs", type=int, default=12, help="Maximum recent runs to import from output/runs/.")
    args = ap.parse_args()
    stats = seed_all(force=args.force, max_runs=args.max_runs)
    print("Database seeded:", json.dumps(stats, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
