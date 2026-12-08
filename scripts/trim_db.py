"""Trim historical data older than a cutoff date from SQLite or PostgreSQL.

Deletes old runs (along with their reports and checklists) and optionally old
track-record rows (recommendations & watchlist scores). Never modifies your
live holdings, watchlist, options list, cash accounts, or settings.

Defaults to a dry-run preview; pass `--apply` to actually delete rows.

Examples:
    uv run python scripts/trim_db.py --before 2026-12-01                         # preview only
    uv run python scripts/trim_db.py --before 2026-12-01 --apply                 # delete runs older than 2026-12-01
    uv run python scripts/trim_db.py --older-than-days 30 --apply                # delete runs older than 30 days
    uv run python scripts/trim_db.py --before 2026-12-01 --include-track-record --apply
    uv run python scripts/trim_db.py --before 2026-12-01 --no-keep-latest --apply
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except ImportError:
    pass

from db import repository as repo  # noqa: E402
from db.engine import DEFAULT_SQLITE_PATH, get_database_url, get_session, init_db, vacuum_if_sqlite  # noqa: E402


def _sqlite_size_bytes() -> int | None:
    url = get_database_url()
    if not url.startswith("sqlite:///"):
        return None
    p = Path(url[len("sqlite:///") :])
    return p.stat().st_size if p.exists() else None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Trim historical runs/reports (and optionally track record) older than a selected date."
    )
    grp = ap.add_mutually_exclusive_group(required=True)
    grp.add_argument("--before", help="Delete records strictly older than this date (YYYY-MM-DD).")
    grp.add_argument("--older-than-days", type=int, help="Delete records older than N days ago.")
    ap.add_argument("--no-runs", action="store_true", help="Do not trim runs/reports/checklists.")
    ap.add_argument(
        "--include-track-record",
        action="store_true",
        help="Also trim track_record_recs and track_record_scores older than the cutoff date.",
    )
    ap.add_argument(
        "--no-keep-latest",
        action="store_true",
        help="Allow deleting even the single newest run if it is older than the cutoff date.",
    )
    ap.add_argument(
        "--apply",
        "--yes",
        dest="apply",
        action="store_true",
        help="Execute the deletion (default is a dry-run preview).",
    )
    ap.add_argument("--json", dest="as_json", action="store_true", help="Output result as JSON.")
    args = ap.parse_args(argv)

    if args.older_than_days is not None:
        if args.older_than_days < 0:
            ap.error("--older-than-days must be >= 0")
        before_date = (date.today() - timedelta(days=args.older_than_days)).isoformat()
    else:
        before_date = args.before

    init_db()
    size_before = _sqlite_size_bytes()

    with get_session() as s:
        res = repo.trim_historical_data(
            s,
            before_date=before_date,
            include_runs=not args.no_runs,
            include_track_record=bool(args.include_track_record),
            keep_latest_run=not args.no_keep_latest,
            dry_run=not args.apply,
        )

    vacuumed = False
    if args.apply and res["total_rows"] > 0:
        vacuumed = vacuum_if_sqlite()
    size_after = _sqlite_size_bytes()

    if args.as_json:
        out = dict(res)
        out["vacuumed"] = vacuumed
        if size_before is not None:
            out["sqlite_bytes_before"] = size_before
            out["sqlite_bytes_after"] = size_after
        print(json.dumps(out, indent=2))
        return 0

    mode_lbl = "APPLIED" if args.apply else "DRY-RUN PREVIEW"
    verb = "Deleted" if args.apply else "Would delete"
    print(f"[{mode_lbl}] Cutoff date: < {res['before_date']} (keep_latest_run={res['keep_latest_run']})")
    print(f"  {verb} runs:                 {res['runs']}")
    print(f"  {verb} run_reports:          {res['run_reports']}")
    print(f"  {verb} checklist_items:      {res['checklist_items']}")
    if args.include_track_record:
        print(f"  {verb} track_record_recs:    {res['track_record_recs']}")
        print(f"  {verb} track_record_scores:  {res['track_record_scores']}")
    print(f"  Total rows affected:         {res['total_rows']}")
    print(
        f"  Remaining in DB:             {res['remaining']['runs']} runs, "
        f"{res['remaining']['track_record_recs']} track-record recs, "
        f"{res['remaining']['track_record_scores']} watchlist scores"
    )
    if vacuumed and size_before is not None and size_after is not None:
        print(f"  SQLite VACUUM reclaimed:     {size_before / 1024:.1f} KB -> {size_after / 1024:.1f} KB")
    if not args.apply and res["total_rows"] > 0:
        print("\nRe-run with --apply to execute this trim.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
