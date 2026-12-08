"""Unified FastAPI backend: Portfolio CRUD, Bulk Import, Batch Ops, Runs, Reports & Live Stock Chat.

Start locally:
    uv run uvicorn api.server:app --reload --host 127.0.0.1 --port 8000

Security model ("Locked Down to You Only"):
  - Localhost (`ENVIRONMENT=local`, default): allows unauthenticated local dev when `API_SHARED_SECRET` is unset.
  - Production (`ENVIRONMENT=production`): FAILS CLOSED on startup unless `API_SHARED_SECRET` (>=32 chars)
    is configured; every `/api/*` route requires `Authorization: Bearer <API_SHARED_SECRET>`.
  - Scheduled runs (`/api/runs/scheduled`) authenticate with a separate `CRON_SECRET`.
"""
from __future__ import annotations

import hmac
import logging
import os
import sys
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except ImportError:
    pass

from api.launcher import launch_run  # noqa: E402
from db import repository as repo  # noqa: E402
from db.engine import get_session, init_db, vacuum_if_sqlite  # noqa: E402
from db.seed import seed_all  # noqa: E402
import report_formatter as rf  # noqa: E402

log = logging.getLogger("portfolio_api")


# ---------------------------------------------------------------------------
# Security dependencies (fail-closed in production)
# ---------------------------------------------------------------------------
def _check_production_security() -> None:
    env = (os.getenv("ENVIRONMENT") or "local").strip().lower()
    secret = (os.getenv("API_SHARED_SECRET") or "").strip()
    if env == "production" and len(secret) < 32:
        raise RuntimeError(
            "REFUSING TO START IN PRODUCTION: API_SHARED_SECRET must be set (>= 32 chars) "
            "to keep advisor-api locked down."
        )


def require_api_auth(authorization: Optional[str] = Header(default=None)) -> None:
    secret = (os.getenv("API_SHARED_SECRET") or "").strip()
    env = (os.getenv("ENVIRONMENT") or "local").strip().lower()
    if not secret:
        if env == "production":
            raise HTTPException(status_code=503, detail="API auth misconfigured")
        return  # Local dev mode
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing bearer token")
    token = authorization[7:].strip()
    if not hmac.compare_digest(token, secret):
        raise HTTPException(status_code=403, detail="Invalid bearer token")


def require_cron_auth(authorization: Optional[str] = Header(default=None)) -> None:
    cron_secret = (os.getenv("CRON_SECRET") or os.getenv("API_SHARED_SECRET") or "").strip()
    if not cron_secret:
        raise HTTPException(status_code=503, detail="CRON_SECRET is not configured")
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing cron token")
    if not hmac.compare_digest(authorization[7:].strip(), cron_secret):
        raise HTTPException(status_code=403, detail="Invalid cron token")


# ---------------------------------------------------------------------------
# App lifecycle & CORS
# ---------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(_app: FastAPI):
    _check_production_security()
    init_db()
    if (os.getenv("AUTO_SEED") or "true").lower() != "false":
        try:
            seed_all(force=False)
        except Exception as exc:  # noqa: BLE001
            log.warning("Auto-seed skipped: %s", exc)
    yield


app = FastAPI(title="Portfolio Advisor API", version="1.0.0", lifespan=lifespan)

allowed_origins = [
    o.strip()
    for o in (os.getenv("ALLOWED_ORIGINS") or "http://localhost:3000,http://127.0.0.1:3000").split(",")
    if o.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

# Mount existing Live Stock Chat AG-UI endpoint cleanly at /chat (keeping / working too if needed)
try:
    from ag_ui_crewai import add_crewai_flow_fastapi_endpoint
    from chat.server import StockChatFlow

    add_crewai_flow_fastapi_endpoint(app=app, flow=StockChatFlow(), path="/chat")
except Exception as _chat_exc:  # noqa: BLE001
    log.warning("StockChatFlow mount skipped: %s", _chat_exc)


# ---------------------------------------------------------------------------
# Request Schemas
# ---------------------------------------------------------------------------
class BatchItemsRequest(BaseModel):
    items: list[dict[str, Any]] = Field(default_factory=list)


class BatchDeleteRequest(BaseModel):
    symbols: list[str] = Field(default_factory=list)


class BulkImportRequest(BaseModel):
    mode: Literal["add", "replace"] = "add"
    dry_run: bool = False
    csv_text: Optional[str] = None
    items: Optional[list[dict[str, Any]]] = None


class HoldingUpdateRequest(BaseModel):
    symbol: Optional[str] = None
    shares: float
    avg_cost: float
    sector: str = ""
    option_type: str = ""
    strike: Optional[float] = None
    expiry: str = ""
    contracts: int = 0


class WatchlistUpdateRequest(BaseModel):
    symbol: Optional[str] = None
    reason: str = ""


class OptionUpdateRequest(BaseModel):
    symbol: Optional[str] = None
    bias: str = ""
    max_risk: str = ""
    target_dte: Optional[int] = None
    notes: str = ""


class CashUpsertRequest(BaseModel):
    label: str
    amount: float


class SettingsUpdateRequest(BaseModel):
    risk_profile: Optional[dict[str, Any]] = None
    model_provider: Optional[str] = None
    options_desk_enabled: Optional[bool] = None
    covered_calls_enabled: Optional[bool] = None


class CreateRunRequest(BaseModel):
    mode: Literal["full_crew", "options_desk"] = "full_crew"
    provider: Optional[str] = None


class ChecklistToggleRequest(BaseModel):
    checked: bool


class TrimDatabaseRequest(BaseModel):
    before_date: str
    include_runs: bool = True
    include_track_record: bool = False
    keep_latest_run: bool = True
    dry_run: bool = True


# ---------------------------------------------------------------------------
# Health & Single-Request Bootstrap
# ---------------------------------------------------------------------------
@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True}


@app.get("/api/bootstrap", dependencies=[Depends(require_api_auth)])
def api_bootstrap() -> dict:
    """Return all initial dashboard data in a single DB session and HTTP round-trip."""
    with get_session() as s:
        cash_items, cash_total = repo.list_cash(s)
        latest_plan = repo.get_latest_run(s, mode="full_crew")
        latest_opts = repo.get_latest_run(s, mode="options_desk")
        return {
            "holdings": repo.list_holdings(s),
            "watchlist": repo.list_watchlist(s),
            "options": repo.list_options_watchlist(s),
            "cash_accounts": cash_items,
            "cash_total": cash_total,
            "settings": repo.get_all_settings(s),
            "runs": repo.list_runs(s, limit=30),
            "latest_plan_run": latest_plan,
            "latest_options_run": latest_opts,
        }


# ---------------------------------------------------------------------------
# Holdings: CRUD, Batch Add/Delete, Bulk Import (add/replace + dry_run), Export
# ---------------------------------------------------------------------------
@app.get("/api/holdings", dependencies=[Depends(require_api_auth)])
def api_list_holdings() -> dict:
    with get_session() as s:
        return {"items": repo.list_holdings(s)}


@app.post("/api/holdings/batch", dependencies=[Depends(require_api_auth)])
def api_batch_add_holdings(body: BatchItemsRequest) -> dict:
    with get_session() as s:
        res = repo.import_holdings(s, body.items, mode="add", dry_run=False)
        if res["errors"]:
            raise HTTPException(status_code=422, detail={"errors": res["errors"]})
        res["items"] = repo.list_holdings(s)
        return res


@app.delete("/api/holdings/batch", dependencies=[Depends(require_api_auth)])
def api_batch_delete_holdings(body: BatchDeleteRequest) -> dict:
    with get_session() as s:
        removed = repo.batch_delete_holdings(s, body.symbols)
        return {"removed": removed, "items": repo.list_holdings(s)}


@app.post("/api/holdings/import", dependencies=[Depends(require_api_auth)])
def api_import_holdings(body: BulkImportRequest) -> dict:
    parse_errors: list[str] = []
    if body.csv_text is not None:
        items, parse_errors = repo.parse_holdings_csv_text(body.csv_text)
    elif body.items is not None:
        items = body.items
    else:
        raise HTTPException(status_code=400, detail="Provide csv_text or items")

    with get_session() as s:
        res = repo.import_holdings(s, items, mode=body.mode, dry_run=body.dry_run)
        res["errors"] = parse_errors + res["errors"]
        if not body.dry_run and res["errors"]:
            raise HTTPException(status_code=422, detail=res)
        if not body.dry_run:
            res["items"] = repo.list_holdings(s)
        return res


@app.get("/api/holdings/export.csv", dependencies=[Depends(require_api_auth)])
def api_export_holdings() -> Response:
    with get_session() as s:
        csv_data = repo.export_holdings_csv(s)
    return Response(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="portfolio.csv"'},
    )


@app.put("/api/holdings/{symbol}", dependencies=[Depends(require_api_auth)])
def api_update_holding(symbol: str, body: HoldingUpdateRequest) -> dict:
    with get_session() as s:
        try:
            updated = repo.update_holding(s, symbol, body.model_dump())
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"item": updated, "items": repo.list_holdings(s)}


# ---------------------------------------------------------------------------
# Watchlist: CRUD, Batch Add/Delete, Bulk Import (add/replace + dry_run), Export
# ---------------------------------------------------------------------------
@app.get("/api/watchlist", dependencies=[Depends(require_api_auth)])
def api_list_watchlist() -> dict:
    with get_session() as s:
        return {"items": repo.list_watchlist(s)}


@app.post("/api/watchlist/batch", dependencies=[Depends(require_api_auth)])
def api_batch_add_watchlist(body: BatchItemsRequest) -> dict:
    with get_session() as s:
        res = repo.import_watchlist(s, body.items, mode="add", dry_run=False)
        if res["errors"]:
            raise HTTPException(status_code=422, detail={"errors": res["errors"]})
        res["items"] = repo.list_watchlist(s)
        return res


@app.delete("/api/watchlist/batch", dependencies=[Depends(require_api_auth)])
def api_batch_delete_watchlist(body: BatchDeleteRequest) -> dict:
    with get_session() as s:
        removed = repo.batch_delete_watchlist(s, body.symbols)
        return {"removed": removed, "items": repo.list_watchlist(s)}


@app.post("/api/watchlist/import", dependencies=[Depends(require_api_auth)])
def api_import_watchlist(body: BulkImportRequest) -> dict:
    parse_errors: list[str] = []
    if body.csv_text is not None:
        items, parse_errors = repo.parse_watchlist_csv_text(body.csv_text)
    elif body.items is not None:
        items = body.items
    else:
        raise HTTPException(status_code=400, detail="Provide csv_text or items")

    with get_session() as s:
        res = repo.import_watchlist(s, items, mode=body.mode, dry_run=body.dry_run)
        res["errors"] = parse_errors + res["errors"]
        if not body.dry_run and res["errors"]:
            raise HTTPException(status_code=422, detail=res)
        if not body.dry_run:
            res["items"] = repo.list_watchlist(s)
        return res


@app.get("/api/watchlist/export.csv", dependencies=[Depends(require_api_auth)])
def api_export_watchlist() -> Response:
    with get_session() as s:
        csv_data = repo.export_watchlist_csv(s)
    return Response(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="watchlist.csv"'},
    )


@app.put("/api/watchlist/{symbol}", dependencies=[Depends(require_api_auth)])
def api_update_watchlist(symbol: str, body: WatchlistUpdateRequest) -> dict:
    with get_session() as s:
        try:
            updated = repo.update_watchlist_item(s, symbol, body.model_dump())
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"item": updated, "items": repo.list_watchlist(s)}


# ---------------------------------------------------------------------------
# Options Desk Watchlist: CRUD, Batch Add/Delete, Bulk Import, Copy-From, Export
# ---------------------------------------------------------------------------
@app.get("/api/options", dependencies=[Depends(require_api_auth)])
def api_list_options() -> dict:
    with get_session() as s:
        return {"items": repo.list_options_watchlist(s)}


@app.post("/api/options/batch", dependencies=[Depends(require_api_auth)])
def api_batch_add_options(body: BatchItemsRequest) -> dict:
    with get_session() as s:
        res = repo.import_options_watchlist(s, body.items, mode="add", dry_run=False)
        if res["errors"]:
            raise HTTPException(status_code=422, detail={"errors": res["errors"]})
        res["items"] = repo.list_options_watchlist(s)
        return res


@app.delete("/api/options/batch", dependencies=[Depends(require_api_auth)])
def api_batch_delete_options(body: BatchDeleteRequest) -> dict:
    with get_session() as s:
        removed = repo.batch_delete_options(s, body.symbols)
        return {"removed": removed, "items": repo.list_options_watchlist(s)}


@app.post("/api/options/copy-from", dependencies=[Depends(require_api_auth)])
def api_copy_to_options(body: BatchDeleteRequest) -> dict:
    items = [{"symbol": sym} for sym in body.symbols]
    with get_session() as s:
        res = repo.import_options_watchlist(s, items, mode="add", dry_run=False)
        if res["errors"]:
            raise HTTPException(status_code=422, detail={"errors": res["errors"]})
        res["items"] = repo.list_options_watchlist(s)
        return res


@app.post("/api/options/import", dependencies=[Depends(require_api_auth)])
def api_import_options(body: BulkImportRequest) -> dict:
    parse_errors: list[str] = []
    if body.csv_text is not None:
        items, parse_errors = repo.parse_options_csv_text(body.csv_text)
    elif body.items is not None:
        items = body.items
    else:
        raise HTTPException(status_code=400, detail="Provide csv_text or items")

    with get_session() as s:
        res = repo.import_options_watchlist(s, items, mode=body.mode, dry_run=body.dry_run)
        res["errors"] = parse_errors + res["errors"]
        if not body.dry_run and res["errors"]:
            raise HTTPException(status_code=422, detail=res)
        if not body.dry_run:
            res["items"] = repo.list_options_watchlist(s)
        return res


@app.get("/api/options/export.csv", dependencies=[Depends(require_api_auth)])
def api_export_options() -> Response:
    with get_session() as s:
        csv_data = repo.export_options_csv(s)
    return Response(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="options.csv"'},
    )


@app.put("/api/options/{symbol}", dependencies=[Depends(require_api_auth)])
def api_update_option(symbol: str, body: OptionUpdateRequest) -> dict:
    with get_session() as s:
        try:
            updated = repo.update_option_item(s, symbol, body.model_dump())
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"item": updated, "items": repo.list_options_watchlist(s)}


# ---------------------------------------------------------------------------
# Cash & Settings
# ---------------------------------------------------------------------------
@app.get("/api/cash", dependencies=[Depends(require_api_auth)])
def api_list_cash() -> dict:
    with get_session() as s:
        items, total = repo.list_cash(s)
        return {"items": items, "total": total}


@app.put("/api/cash", dependencies=[Depends(require_api_auth)])
def api_upsert_cash(body: CashUpsertRequest) -> dict:
    try:
        with get_session() as s:
            item = repo.upsert_cash(s, body.label, body.amount)
            items, total = repo.list_cash(s)
            return {"item": item, "items": items, "total": total}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@app.delete("/api/cash/{label}", dependencies=[Depends(require_api_auth)])
def api_delete_cash(label: str) -> dict:
    with get_session() as s:
        ok = repo.delete_cash(s, label)
        if not ok:
            raise HTTPException(status_code=404, detail="Cash account not found")
        items, total = repo.list_cash(s)
        return {"items": items, "total": total}


@app.get("/api/settings", dependencies=[Depends(require_api_auth)])
def api_get_settings() -> dict:
    with get_session() as s:
        return repo.get_all_settings(s)


@app.put("/api/settings", dependencies=[Depends(require_api_auth)])
def api_update_settings(body: SettingsUpdateRequest) -> dict:
    with get_session() as s:
        if body.risk_profile is not None:
            rp = body.risk_profile
            if not (0 < float(rp.get("max_position_pct", 10)) <= 25):
                raise HTTPException(status_code=422, detail="max_position_pct must be between 1 and 25")
            if not (0 < float(rp.get("max_sector_pct", 30)) <= 60):
                raise HTTPException(status_code=422, detail="max_sector_pct must be between 1 and 60")
            merged = {**repo.get_setting(s, "risk_profile", repo.DEFAULT_RISK_PROFILE), **rp}
            repo.set_setting(s, "risk_profile", merged)
        if body.model_provider is not None:
            prov = body.model_provider.strip().lower()
            if prov not in ("gemini", "deepseek", "openai", "anthropic"):
                raise HTTPException(status_code=422, detail=f"Unsupported provider: {prov}")
            repo.set_setting(s, "model_provider", prov)
        if body.options_desk_enabled is not None:
            repo.set_setting(s, "options_desk_enabled", bool(body.options_desk_enabled))
        if body.covered_calls_enabled is not None:
            repo.set_setting(s, "covered_calls_enabled", bool(body.covered_calls_enabled))
        return repo.get_all_settings(s)


# ---------------------------------------------------------------------------
# Runs, Reports, HTML Briefing & Persistent Pre-Trade Checklist
# ---------------------------------------------------------------------------
def _trigger_run(mode: str, provider_override: Optional[str]) -> dict:
    with get_session() as s:
        settings = repo.get_all_settings(s)
        prov = (provider_override or settings.get("model_provider") or "gemini").strip().lower()
        run_id = f"run-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"
        run = repo.create_run(s, run_id=run_id, mode=mode, provider=prov)
    try:
        dispatch = launch_run(run_id)
    except Exception as exc:  # noqa: BLE001
        with get_session() as s:
            repo.update_run(s, run_id, status="failed", current_step="Launch failed", error=str(exc))
        raise HTTPException(status_code=500, detail=f"Failed to launch worker: {exc}") from None
    return {"run": run, "dispatch": dispatch}


@app.get("/api/runs", dependencies=[Depends(require_api_auth)])
def api_list_runs(limit: int = Query(default=30, ge=1, le=100)) -> dict:
    with get_session() as s:
        return {"items": repo.list_runs(s, limit=limit)}


@app.post("/api/admin/trim", dependencies=[Depends(require_api_auth)])
def api_trim_database(body: TrimDatabaseRequest) -> dict:
    with get_session() as s:
        try:
            res = repo.trim_historical_data(
                s,
                before_date=body.before_date,
                include_runs=body.include_runs,
                include_track_record=body.include_track_record,
                keep_latest_run=body.keep_latest_run,
                dry_run=body.dry_run,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not body.dry_run and res["total_rows"] > 0:
        try:
            res["vacuumed"] = vacuum_if_sqlite()
        except Exception:  # noqa: BLE001
            res["vacuumed"] = False
    return res


@app.get("/api/runs/latest", dependencies=[Depends(require_api_auth)])
def api_latest_run(mode: Optional[str] = Query(default=None)) -> dict:
    with get_session() as s:
        run = repo.get_latest_run(s, mode=mode)
        if not run:
            return {"run": None}
        return {"run": run}


@app.get("/api/runs/{run_id}", dependencies=[Depends(require_api_auth)])
def api_get_run(run_id: str) -> dict:
    with get_session() as s:
        run = repo.get_run(s, run_id)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found")
        return {"run": run}


@app.get("/api/runs/{run_id}/action-plan.html", dependencies=[Depends(require_api_auth)])
def api_run_html_briefing(run_id: str) -> Response:
    with get_session() as s:
        run = repo.get_run(s, run_id)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found")
        rep = (run.get("reports") or {}).get("action_plan")
        if not rep:
            raise HTTPException(status_code=404, detail="No action plan in this run")
        html_doc = rf.render_action_plan_html(rep["markdown"])
    return Response(
        content=html_doc,
        media_type="text/html",
        headers={"Content-Disposition": f'attachment; filename="{run_id}_action_plan.html"'},
    )


@app.post("/api/runs", status_code=202, dependencies=[Depends(require_api_auth)])
def api_start_run(body: CreateRunRequest) -> dict:
    return _trigger_run(body.mode, body.provider)


@app.post("/api/runs/scheduled", status_code=202, dependencies=[Depends(require_cron_auth)])
def api_scheduled_run(body: CreateRunRequest) -> dict:
    return _trigger_run(body.mode, body.provider)


@app.patch("/api/runs/{run_id}/checklist/{item_index}", dependencies=[Depends(require_api_auth)])
def api_toggle_checklist(run_id: str, item_index: int, body: ChecklistToggleRequest) -> dict:
    with get_session() as s:
        updated = repo.toggle_checklist(s, run_id, item_index, body.checked)
        if not updated:
            raise HTTPException(status_code=404, detail="Checklist item not found")
        return {"item": updated}


@app.get("/api/track-record", dependencies=[Depends(require_api_auth)])
def api_track_record() -> dict:
    with get_session() as s:
        recs = repo.list_track_record_recs(s)
        scores = repo.list_track_record_scores(s)
        return {
            "recommendations_count": len(recs),
            "scores_count": len(scores),
            "recent_recommendations": recs[-30:][::-1],
        }
