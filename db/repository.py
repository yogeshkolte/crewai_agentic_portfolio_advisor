"""Repository layer: CRUD, bulk import (add/replace + dry-run diff), batch ops, runs, reports & checklists.

Used by both `api/server.py` (FastAPI) and `worker.py` (batch runner).
"""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import delete, desc, select
from sqlalchemy.orm import Session

from db.models import (
    AppSetting,
    CashAccount,
    ChecklistItem,
    Holding,
    OptionsWatchlistItem,
    Run,
    RunReport,
    TrackRecordRec,
    TrackRecordScore,
    WatchlistItem,
)

TICKER_RE = re.compile(r"^[A-Z0-9^][A-Z0-9.\-]{0,11}$")

DEFAULT_RISK_PROFILE: dict[str, Any] = {
    "max_position_pct": 10,
    "max_sector_pct": 30,
    "min_cash_pct": 5,
    "max_new_trades_per_week": 3,
    "hurdle_return_pct": 10,
    "covered_calls": {
        "min_shares": 100,
        "target_delta": [0.20, 0.30],
        "hard_delta_limit": [0.10, 0.40],
        "dte_range": [20, 60],
        "avoid_earnings": True,
    },
}


def _clean_symbol(raw: Any) -> str:
    s = str(raw or "").strip().upper().lstrip("$")
    return s


def _to_float(val: Any) -> Optional[float]:
    if val is None or val == "":
        return None
    s = str(val).strip().replace(",", "").replace("$", "")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _to_int(val: Any, default: Optional[int] = None) -> Optional[int]:
    f = _to_float(val)
    return int(round(f)) if f is not None else default


# ---------------------------------------------------------------------------
# Serialization helpers
# ---------------------------------------------------------------------------
def holding_to_dict(h: Holding) -> dict[str, Any]:
    return {
        "id": h.id,
        "symbol": h.symbol,
        "shares": h.shares,
        "avg_cost": h.avg_cost,
        "sector": h.sector,
        "option_type": h.option_type,
        "strike": h.strike,
        "expiry": h.expiry,
        "contracts": h.contracts,
        "updated_at": h.updated_at.isoformat() if h.updated_at else None,
    }


def cash_to_dict(c: CashAccount) -> dict[str, Any]:
    return {
        "id": c.id,
        "label": c.label,
        "amount": c.amount,
        "updated_at": c.updated_at.isoformat() if c.updated_at else None,
    }


def watchlist_to_dict(w: WatchlistItem) -> dict[str, Any]:
    return {
        "id": w.id,
        "symbol": w.symbol,
        "reason": w.reason,
        "added_at": w.added_at.isoformat() if w.added_at else None,
    }


def options_to_dict(o: OptionsWatchlistItem) -> dict[str, Any]:
    return {
        "id": o.id,
        "symbol": o.symbol,
        "bias": o.bias,
        "max_risk": o.max_risk,
        "target_dte": o.target_dte,
        "notes": o.notes,
        "updated_at": o.updated_at.isoformat() if o.updated_at else None,
    }


def _iso_utc(dt: Optional[datetime]) -> Optional[str]:
    """Format a datetime as an unambiguous UTC ISO-8601 string with trailing 'Z' (handles SQLite naive UTC)."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.isoformat().replace("+00:00", "Z")


def run_to_dict(r: Run, include_reports: bool = False) -> dict[str, Any]:
    d: dict[str, Any] = {
        "id": r.id,
        "mode": r.mode,
        "provider": r.provider,
        "status": r.status,
        "current_step": r.current_step,
        "started_at": _iso_utc(r.started_at),
        "finished_at": _iso_utc(r.finished_at),
        "duration_sec": r.duration_sec,
        "est_cost_usd": r.est_cost_usd,
        "tokens_in": r.tokens_in,
        "tokens_out": r.tokens_out,
        "degraded_count": r.degraded_count,
        "data_issues_count": r.data_issues_count,
        "error": r.error,
        "summary_md": r.summary_md,
        "tasks": json.loads(r.tasks_json) if r.tasks_json else [],
    }
    if include_reports:
        d["reports"] = {
            rep.report_key: {
                "markdown": rep.markdown,
                "parsed": json.loads(rep.parsed_json) if rep.parsed_json else None,
                "is_degraded": rep.is_degraded,
            }
            for rep in r.reports
        }
        d["checklist"] = [
            {"index": c.item_index, "label": c.label, "checked": c.checked}
            for c in sorted(r.checklist, key=lambda x: x.item_index)
        ]
    return d


# ---------------------------------------------------------------------------
# Smart CSV / Text Paste Parsers for Bulk Import
# ---------------------------------------------------------------------------
def parse_holdings_csv_text(csv_text: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Parse standard or brokerage CSV / pasted tab-or-comma rows into normalized holding dicts."""
    text = (csv_text or "").strip()
    if not text:
        return [], ["Empty input."]
    lines = [ln for ln in text.splitlines() if ln.strip()]
    first_low = lines[0].lower()
    has_header = any(k in first_low for k in ("symbol", "ticker", "shares", "quantity", "qty", "cost", "basis"))
    dialect = "excel-tab" if ("\t" in lines[0] and "," not in lines[0]) else "excel"

    items: list[dict[str, Any]] = []
    errors: list[str] = []
    if has_header:
        reader = csv.DictReader(io.StringIO("\n".join(lines)), dialect=dialect)
        for idx, raw in enumerate(reader, 2):
            norm = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
            sym = _clean_symbol(norm.get("symbol") or norm.get("ticker") or norm.get("stock") or "")
            shares = _to_float(norm.get("shares") or norm.get("quantity") or norm.get("qty"))
            avg_cost = _to_float(
                norm.get("avg_cost") or norm.get("average cost") or norm.get("cost_basis")
                or norm.get("cost basis per share") or norm.get("cost") or norm.get("price")
            )
            if not sym:
                errors.append(f"Row {idx}: missing symbol")
                continue
            items.append({
                "symbol": sym,
                "shares": shares,
                "avg_cost": avg_cost,
                "sector": norm.get("sector", ""),
                "option_type": norm.get("option_type", ""),
                "strike": _to_float(norm.get("strike")),
                "expiry": norm.get("expiry", ""),
                "contracts": _to_int(norm.get("contracts"), 0) or 0,
            })
    else:
        reader_list = csv.reader(io.StringIO("\n".join(lines)), dialect=dialect)
        for idx, cols in enumerate(reader_list, 1):
            cols = [c.strip() for c in cols]
            if not cols or not cols[0]:
                continue
            sym = _clean_symbol(cols[0])
            shares = _to_float(cols[1]) if len(cols) > 1 else None
            avg_cost = _to_float(cols[2]) if len(cols) > 2 else None
            sector = cols[3] if len(cols) > 3 else ""
            items.append({"symbol": sym, "shares": shares, "avg_cost": avg_cost, "sector": sector})
    return items, errors


def parse_watchlist_csv_text(csv_text: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Parse CSV OR plain comma/newline/space-separated ticker list into watchlist items."""
    text = (csv_text or "").strip()
    if not text:
        return [], ["Empty input."]
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    first_low = lines[0].lower()
    if any(k in first_low for k in ("symbol", "ticker")) and ("," in lines[0] or len(lines) > 1):
        reader = csv.DictReader(io.StringIO("\n".join(lines)))
        items = []
        for raw in reader:
            norm = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
            sym = _clean_symbol(norm.get("symbol") or norm.get("ticker") or "")
            if sym:
                items.append({"symbol": sym, "reason": norm.get("reason") or norm.get("notes") or ""})
        return items, []

    # Plain ticker paste: "AAPL, MSFT, NVDA" or one per line with optional ", reason"
    items = []
    for ln in lines:
        # If line looks like pure ticker list: "AAPL, MSFT, NVDA" or "AAPL MSFT"
        tokens = [t.strip() for t in re.split(r"[,;\s]+", ln) if t.strip()]
        if len(tokens) > 1 and all(TICKER_RE.match(_clean_symbol(t)) for t in tokens):
            for t in tokens:
                items.append({"symbol": _clean_symbol(t), "reason": ""})
        elif "," in ln:
            parts = [p.strip() for p in ln.split(",", 1)]
            sym = _clean_symbol(parts[0])
            if sym:
                items.append({"symbol": sym, "reason": parts[1] if len(parts) > 1 else ""})
        else:
            sym = _clean_symbol(ln)
            if sym:
                items.append({"symbol": sym, "reason": ""})
    return items, []


def parse_options_csv_text(csv_text: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Parse options CSV OR plain ticker paste into options_watchlist items."""
    text = (csv_text or "").strip()
    if not text:
        return [], ["Empty input."]
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    first_low = lines[0].lower()
    if any(k in first_low for k in ("symbol", "ticker")) and ("," in lines[0] or len(lines) > 1):
        reader = csv.DictReader(io.StringIO("\n".join(lines)))
        items = []
        for raw in reader:
            norm = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
            sym = _clean_symbol(norm.get("symbol") or norm.get("ticker") or "")
            if sym:
                items.append({
                    "symbol": sym,
                    "bias": norm.get("bias", ""),
                    "max_risk": norm.get("max_risk", ""),
                    "target_dte": _to_int(norm.get("target_dte")),
                    "notes": norm.get("notes", ""),
                })
        return items, []

    # Plain paste fallback
    wl_items, errs = parse_watchlist_csv_text(text)
    return [
        {"symbol": it["symbol"], "bias": "", "max_risk": "", "target_dte": None, "notes": it.get("reason", "")}
        for it in wl_items
    ], errs


# ---------------------------------------------------------------------------
# Validation helpers (matching guardrails.py safety rules)
# ---------------------------------------------------------------------------
def _validate_holding(item: dict[str, Any]) -> tuple[Optional[dict[str, Any]], Optional[str]]:
    sym = _clean_symbol(item.get("symbol"))
    if not sym or not TICKER_RE.match(sym):
        return None, f"Invalid ticker symbol: {item.get('symbol')!r}"
    shares = _to_float(item.get("shares"))
    avg_cost = _to_float(item.get("avg_cost"))
    if shares is None or shares <= 0:
        return None, f"{sym}: shares must be a positive number"
    if avg_cost is None or avg_cost <= 0:
        return None, f"{sym}: avg_cost must be a positive number"
    opt_type = str(item.get("option_type") or "").strip().lower()
    contracts = _to_int(item.get("contracts"), 0) or 0
    if opt_type == "call" and contracts * 100 > shares:
        return None, f"{sym}: {contracts} short calls exceed {shares:g} shares (uncovered)"
    return {
        "symbol": sym,
        "shares": shares,
        "avg_cost": avg_cost,
        "sector": str(item.get("sector") or "").strip(),
        "option_type": opt_type,
        "strike": _to_float(item.get("strike")),
        "expiry": str(item.get("expiry") or "").strip(),
        "contracts": max(0, contracts),
    }, None


def _validate_watchlist(item: dict[str, Any]) -> tuple[Optional[dict[str, Any]], Optional[str]]:
    sym = _clean_symbol(item.get("symbol"))
    if not sym or not TICKER_RE.match(sym):
        return None, f"Invalid ticker symbol: {item.get('symbol')!r}"
    return {"symbol": sym, "reason": str(item.get("reason") or "").strip()[:240]}, None


def _validate_option_item(item: dict[str, Any]) -> tuple[Optional[dict[str, Any]], Optional[str]]:
    sym = _clean_symbol(item.get("symbol"))
    if not sym or not TICKER_RE.match(sym):
        return None, f"Invalid ticker symbol: {item.get('symbol')!r}"
    tdte = _to_int(item.get("target_dte"))
    if tdte is not None and not (7 <= tdte <= 365):
        return None, f"{sym}: target_dte must be between 7 and 365"
    return {
        "symbol": sym,
        "bias": str(item.get("bias") or "").strip().lower()[:32],
        "max_risk": str(item.get("max_risk") or "").strip()[:32],
        "target_dte": tdte,
        "notes": str(item.get("notes") or "").strip()[:240],
    }, None


# ---------------------------------------------------------------------------
# Holdings CRUD + Bulk Import (add/replace + dry_run) + Batch Add/Delete
# ---------------------------------------------------------------------------
def list_holdings(session: Session) -> list[dict[str, Any]]:
    rows = session.scalars(select(Holding).order_by(Holding.symbol)).all()
    return [holding_to_dict(r) for r in rows]


def import_holdings(
    session: Session,
    items: list[dict[str, Any]],
    *,
    mode: str = "add",
    dry_run: bool = False,
) -> dict[str, Any]:
    if mode not in ("add", "replace"):
        raise ValueError("mode must be 'add' or 'replace'")
    cleaned: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    for raw in items:
        valid, err = _validate_holding(raw)
        if err:
            errors.append(err)
        elif valid:
            cleaned[valid["symbol"]] = valid

    existing = {h.symbol: h for h in session.scalars(select(Holding)).all()}
    added = sorted(s for s in cleaned if s not in existing)
    updated = sorted(s for s in cleaned if s in existing)
    removed = sorted(s for s in existing if s not in cleaned) if mode == "replace" else []

    if not dry_run and not errors:
        if mode == "replace" and removed:
            session.execute(delete(Holding).where(Holding.symbol.in_(removed)))
        for sym, data in cleaned.items():
            if sym in existing:
                obj = existing[sym]
                for k, v in data.items():
                    setattr(obj, k, v)
            else:
                session.add(Holding(**data))
        session.flush()

    return {
        "mode": mode,
        "dry_run": dry_run,
        "added": added,
        "updated": updated,
        "removed": removed,
        "errors": errors,
        "total_after": len(cleaned) if mode == "replace" else len(set(existing) | set(cleaned)),
    }


def batch_delete_holdings(session: Session, symbols: list[str]) -> list[str]:
    clean_syms = sorted({_clean_symbol(s) for s in symbols if _clean_symbol(s)})
    if not clean_syms:
        return []
    found = list(session.scalars(select(Holding.symbol).where(Holding.symbol.in_(clean_syms))).all())
    if found:
        session.execute(delete(Holding).where(Holding.symbol.in_(found)))
        session.flush()
    return sorted(found)


def update_holding(session: Session, original_symbol: str, item: dict[str, Any]) -> dict[str, Any]:
    orig = _clean_symbol(original_symbol)
    obj = session.scalar(select(Holding).where(Holding.symbol == orig))
    if obj is None:
        raise KeyError(f"Holding {orig!r} not found")
    payload = dict(item)
    if not payload.get("symbol"):
        payload["symbol"] = orig
    valid, err = _validate_holding(payload)
    if err or not valid:
        raise ValueError(err or "Invalid holding")
    if valid["symbol"] != orig:
        clash = session.scalar(select(Holding).where(Holding.symbol == valid["symbol"]))
        if clash is not None:
            raise ValueError(f"{valid['symbol']} already exists in portfolio")
    if not valid["option_type"]:
        valid["strike"] = None
        valid["expiry"] = ""
        valid["contracts"] = 0
    for k, v in valid.items():
        setattr(obj, k, v)
    session.flush()
    return holding_to_dict(obj)


def export_holdings_csv(session: Session) -> str:
    buf = io.StringIO()
    fields = ["symbol", "shares", "avg_cost", "sector", "option_type", "strike", "expiry", "contracts"]
    w = csv.DictWriter(buf, fieldnames=fields)
    w.writeheader()
    for h in list_holdings(session):
        w.writerow({
            "symbol": h["symbol"],
            "shares": f"{h['shares']:g}",
            "avg_cost": f"{h['avg_cost']:.2f}",
            "sector": h["sector"],
            "option_type": h["option_type"],
            "strike": "" if h["strike"] is None else f"{h['strike']:g}",
            "expiry": h["expiry"],
            "contracts": "" if not h["contracts"] else h["contracts"],
        })
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Watchlist CRUD + Bulk Import + Batch Add/Delete
# ---------------------------------------------------------------------------
def list_watchlist(session: Session) -> list[dict[str, Any]]:
    rows = session.scalars(select(WatchlistItem).order_by(WatchlistItem.symbol)).all()
    return [watchlist_to_dict(r) for r in rows]


def import_watchlist(
    session: Session,
    items: list[dict[str, Any]],
    *,
    mode: str = "add",
    dry_run: bool = False,
) -> dict[str, Any]:
    if mode not in ("add", "replace"):
        raise ValueError("mode must be 'add' or 'replace'")
    cleaned: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    for raw in items:
        valid, err = _validate_watchlist(raw)
        if err:
            errors.append(err)
        elif valid:
            cleaned[valid["symbol"]] = valid

    existing = {w.symbol: w for w in session.scalars(select(WatchlistItem)).all()}
    added = sorted(s for s in cleaned if s not in existing)
    updated = sorted(s for s in cleaned if s in existing and cleaned[s]["reason"] != existing[s].reason)
    unchanged = sorted(s for s in cleaned if s in existing and cleaned[s]["reason"] == existing[s].reason)
    removed = sorted(s for s in existing if s not in cleaned) if mode == "replace" else []

    if not dry_run and not errors:
        if mode == "replace" and removed:
            session.execute(delete(WatchlistItem).where(WatchlistItem.symbol.in_(removed)))
        for sym, data in cleaned.items():
            if sym in existing:
                if data["reason"]:
                    existing[sym].reason = data["reason"]
            else:
                session.add(WatchlistItem(**data))
        session.flush()

    return {
        "mode": mode,
        "dry_run": dry_run,
        "added": added,
        "updated": updated,
        "unchanged": unchanged,
        "removed": removed,
        "errors": errors,
        "total_after": len(cleaned) if mode == "replace" else len(set(existing) | set(cleaned)),
    }


def batch_delete_watchlist(session: Session, symbols: list[str]) -> list[str]:
    clean_syms = sorted({_clean_symbol(s) for s in symbols if _clean_symbol(s)})
    if not clean_syms:
        return []
    found = list(session.scalars(select(WatchlistItem.symbol).where(WatchlistItem.symbol.in_(clean_syms))).all())
    if found:
        session.execute(delete(WatchlistItem).where(WatchlistItem.symbol.in_(found)))
        session.flush()
    return sorted(found)


def update_watchlist_item(session: Session, original_symbol: str, item: dict[str, Any]) -> dict[str, Any]:
    orig = _clean_symbol(original_symbol)
    obj = session.scalar(select(WatchlistItem).where(WatchlistItem.symbol == orig))
    if obj is None:
        raise KeyError(f"Watchlist item {orig!r} not found")
    payload = dict(item)
    if not payload.get("symbol"):
        payload["symbol"] = orig
    valid, err = _validate_watchlist(payload)
    if err or not valid:
        raise ValueError(err or "Invalid watchlist item")
    if valid["symbol"] != orig:
        clash = session.scalar(select(WatchlistItem).where(WatchlistItem.symbol == valid["symbol"]))
        if clash is not None:
            raise ValueError(f"{valid['symbol']} already exists in watchlist")
    obj.symbol = valid["symbol"]
    obj.reason = valid["reason"]
    session.flush()
    return watchlist_to_dict(obj)


def export_watchlist_csv(session: Session) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=["symbol", "reason"])
    w.writeheader()
    for it in list_watchlist(session):
        w.writerow({"symbol": it["symbol"], "reason": it["reason"]})
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Options Watchlist CRUD + Bulk Import + Batch Add/Delete + Cross-List Copy
# ---------------------------------------------------------------------------
def list_options_watchlist(session: Session) -> list[dict[str, Any]]:
    rows = session.scalars(select(OptionsWatchlistItem).order_by(OptionsWatchlistItem.symbol)).all()
    return [options_to_dict(r) for r in rows]


def import_options_watchlist(
    session: Session,
    items: list[dict[str, Any]],
    *,
    mode: str = "add",
    dry_run: bool = False,
) -> dict[str, Any]:
    if mode not in ("add", "replace"):
        raise ValueError("mode must be 'add' or 'replace'")
    cleaned: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    for raw in items:
        valid, err = _validate_option_item(raw)
        if err:
            errors.append(err)
        elif valid:
            cleaned[valid["symbol"]] = valid

    existing = {o.symbol: o for o in session.scalars(select(OptionsWatchlistItem)).all()}
    added = sorted(s for s in cleaned if s not in existing)
    updated = sorted(s for s in cleaned if s in existing)
    removed = sorted(s for s in existing if s not in cleaned) if mode == "replace" else []

    if not dry_run and not errors:
        if mode == "replace" and removed:
            session.execute(delete(OptionsWatchlistItem).where(OptionsWatchlistItem.symbol.in_(removed)))
        for sym, data in cleaned.items():
            if sym in existing:
                obj = existing[sym]
                for k, v in data.items():
                    if k != "symbol" and (v not in ("", None) or mode == "replace"):
                        setattr(obj, k, v)
            else:
                session.add(OptionsWatchlistItem(**data))
        session.flush()

    return {
        "mode": mode,
        "dry_run": dry_run,
        "added": added,
        "updated": updated,
        "removed": removed,
        "errors": errors,
        "total_after": len(cleaned) if mode == "replace" else len(set(existing) | set(cleaned)),
    }


def batch_delete_options(session: Session, symbols: list[str]) -> list[str]:
    clean_syms = sorted({_clean_symbol(s) for s in symbols if _clean_symbol(s)})
    if not clean_syms:
        return []
    found = list(session.scalars(select(OptionsWatchlistItem.symbol).where(OptionsWatchlistItem.symbol.in_(clean_syms))).all())
    if found:
        session.execute(delete(OptionsWatchlistItem).where(OptionsWatchlistItem.symbol.in_(found)))
        session.flush()
    return sorted(found)


def update_option_item(session: Session, original_symbol: str, item: dict[str, Any]) -> dict[str, Any]:
    orig = _clean_symbol(original_symbol)
    obj = session.scalar(select(OptionsWatchlistItem).where(OptionsWatchlistItem.symbol == orig))
    if obj is None:
        raise KeyError(f"Options item {orig!r} not found")
    payload = dict(item)
    if not payload.get("symbol"):
        payload["symbol"] = orig
    valid, err = _validate_option_item(payload)
    if err or not valid:
        raise ValueError(err or "Invalid options item")
    if valid["symbol"] != orig:
        clash = session.scalar(select(OptionsWatchlistItem).where(OptionsWatchlistItem.symbol == valid["symbol"]))
        if clash is not None:
            raise ValueError(f"{valid['symbol']} already exists in options desk")
    for k, v in valid.items():
        setattr(obj, k, v)
    session.flush()
    return options_to_dict(obj)


def export_options_csv(session: Session) -> str:
    buf = io.StringIO()
    fields = ["symbol", "bias", "max_risk", "target_dte", "notes"]
    w = csv.DictWriter(buf, fieldnames=fields)
    w.writeheader()
    for it in list_options_watchlist(session):
        w.writerow({
            "symbol": it["symbol"],
            "bias": it["bias"],
            "max_risk": it["max_risk"],
            "target_dte": "" if it["target_dte"] is None else it["target_dte"],
            "notes": it["notes"],
        })
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Cash Accounts & App Settings
# ---------------------------------------------------------------------------
def list_cash(session: Session) -> tuple[list[dict[str, Any]], float]:
    rows = session.scalars(select(CashAccount).order_by(CashAccount.label)).all()
    items = [cash_to_dict(r) for r in rows]
    return items, round(sum(r.amount for r in rows), 2)


def upsert_cash(session: Session, label: str, amount: float) -> dict[str, Any]:
    clean_label = label.strip()[:80]
    if not clean_label:
        raise ValueError("Cash account label is required")
    if amount < 0:
        raise ValueError("Cash amount cannot be negative")
    if re.search(r"\b\d{6,}\b", clean_label):
        raise ValueError("Do not include account numbers in cash labels")
    obj = session.scalar(select(CashAccount).where(CashAccount.label == clean_label))
    if obj:
        obj.amount = float(amount)
    else:
        obj = CashAccount(label=clean_label, amount=float(amount))
        session.add(obj)
    session.flush()
    return cash_to_dict(obj)


def delete_cash(session: Session, label: str) -> bool:
    obj = session.scalar(select(CashAccount).where(CashAccount.label == label.strip()))
    if not obj:
        return False
    session.delete(obj)
    session.flush()
    return True


def get_setting(session: Session, key: str, default: Any = None) -> Any:
    row = session.get(AppSetting, key)
    if not row:
        return default
    try:
        return json.loads(row.value_json)
    except ValueError:
        return default


def set_setting(session: Session, key: str, value: Any) -> Any:
    payload = json.dumps(value)
    row = session.get(AppSetting, key)
    if row:
        row.value_json = payload
    else:
        session.add(AppSetting(key=key, value_json=payload))
    session.flush()
    return value


def get_all_settings(session: Session) -> dict[str, Any]:
    return {
        "risk_profile": get_setting(session, "risk_profile", DEFAULT_RISK_PROFILE),
        "model_provider": get_setting(session, "model_provider", "gemini"),
        "options_desk_enabled": bool(get_setting(session, "options_desk_enabled", True)),
        "covered_calls_enabled": bool(get_setting(session, "covered_calls_enabled", False)),
    }


# ---------------------------------------------------------------------------
# Runs, Reports & Persistent Checklist
# ---------------------------------------------------------------------------
def create_run(session: Session, *, run_id: str, mode: str, provider: str) -> dict[str, Any]:
    r = Run(id=run_id, mode=mode, provider=provider, status="queued", current_step="Queued")
    session.add(r)
    session.flush()
    return run_to_dict(r)


def update_run(session: Session, run_id: str, **fields: Any) -> Optional[dict[str, Any]]:
    r = session.get(Run, run_id)
    if not r:
        return None
    for k, v in fields.items():
        if k == "tasks" and isinstance(v, (list, dict)):
            r.tasks_json = json.dumps(v)
        elif hasattr(r, k):
            setattr(r, k, v)
    session.flush()
    return run_to_dict(r)


def save_run_report(
    session: Session,
    run_id: str,
    report_key: str,
    markdown: str,
    *,
    parsed: Any = None,
    is_degraded: bool = False,
) -> None:
    existing = session.scalar(
        select(RunReport).where(RunReport.run_id == run_id, RunReport.report_key == report_key)
    )
    pj = json.dumps(parsed) if parsed is not None else ""
    if existing:
        existing.markdown = markdown
        existing.parsed_json = pj
        existing.is_degraded = is_degraded
    else:
        session.add(
            RunReport(
                run_id=run_id,
                report_key=report_key,
                markdown=markdown,
                parsed_json=pj,
                is_degraded=is_degraded,
            )
        )
    # Sync checklist rows whenever action_plan is saved
    if report_key == "action_plan" and isinstance(parsed, dict):
        items = parsed.get("checklist_items") or []
        if items:
            prev = {
                c.item_index: c.checked
                for c in session.scalars(select(ChecklistItem).where(ChecklistItem.run_id == run_id)).all()
            }
            session.execute(delete(ChecklistItem).where(ChecklistItem.run_id == run_id))
            for idx, label in enumerate(items):
                session.add(ChecklistItem(run_id=run_id, item_index=idx, label=label, checked=prev.get(idx, False)))
    session.flush()


def list_runs(session: Session, limit: int = 30) -> list[dict[str, Any]]:
    rows = session.scalars(select(Run).order_by(desc(Run.started_at)).limit(limit)).all()
    return [run_to_dict(r, include_reports=False) for r in rows]


def get_run(session: Session, run_id: str) -> Optional[dict[str, Any]]:
    r = session.get(Run, run_id)
    if not r:
        return None
    _ = r.reports
    _ = r.checklist
    return run_to_dict(r, include_reports=True)


def get_latest_run(session: Session, mode: Optional[str] = None) -> Optional[dict[str, Any]]:
    q = select(Run).order_by(desc(Run.started_at))
    if mode:
        q = q.where(Run.mode == mode)
    r = session.scalars(q.limit(1)).first()
    if not r:
        return None
    _ = r.reports
    _ = r.checklist
    return run_to_dict(r, include_reports=True)


def toggle_checklist(session: Session, run_id: str, item_index: int, checked: bool) -> Optional[dict[str, Any]]:
    item = session.scalar(
        select(ChecklistItem).where(ChecklistItem.run_id == run_id, ChecklistItem.item_index == item_index)
    )
    if not item:
        return None
    item.checked = bool(checked)
    item.updated_at = datetime.now(timezone.utc)
    session.flush()
    return {"index": item.item_index, "label": item.label, "checked": item.checked}


# ---------------------------------------------------------------------------
# Track Record DB Ledger Helpers
# ---------------------------------------------------------------------------
def list_track_record_recs(session: Session) -> list[dict[str, Any]]:
    rows = session.scalars(select(TrackRecordRec).order_by(TrackRecordRec.date, TrackRecordRec.symbol)).all()
    return [
        {
            "date": r.date,
            "symbol": r.symbol,
            "action": r.action,
            "action_text": r.action_text,
            "level_low": r.level_low,
            "level_high": r.level_high,
            "stop": r.stop,
            "conviction": r.conviction,
            "degraded": r.degraded,
        }
        for r in rows
    ]


def upsert_track_record_recs(session: Session, recs: list[dict[str, Any]]) -> int:
    dedup: dict[tuple[str, str], dict[str, Any]] = {}
    for r in recs:
        dt, sym = str(r.get("date") or ""), _clean_symbol(r.get("symbol"))
        if dt and sym:
            dedup[(dt, sym)] = r
    count = 0
    for (dt, sym), r in dedup.items():
        existing = session.scalar(
            select(TrackRecordRec).where(TrackRecordRec.date == dt, TrackRecordRec.symbol == sym)
        )
        if existing:
            existing.action = str(r.get("action") or "")
            existing.action_text = str(r.get("action_text") or "")[:100]
            existing.level_low = _to_float(r.get("level_low"))
            existing.level_high = _to_float(r.get("level_high"))
            existing.stop = _to_float(r.get("stop"))
            existing.conviction = str(r.get("conviction") or "")[:8]
            existing.degraded = str(r.get("degraded") or "")[:8]
        else:
            session.add(
                TrackRecordRec(
                    date=dt,
                    symbol=sym,
                    action=str(r.get("action") or ""),
                    action_text=str(r.get("action_text") or "")[:100],
                    level_low=_to_float(r.get("level_low")),
                    level_high=_to_float(r.get("level_high")),
                    stop=_to_float(r.get("stop")),
                    conviction=str(r.get("conviction") or "")[:8],
                    degraded=str(r.get("degraded") or "")[:8],
                )
            )
        count += 1
    session.flush()
    return count


def list_track_record_scores(session: Session) -> list[dict[str, Any]]:
    rows = session.scalars(select(TrackRecordScore).order_by(TrackRecordScore.date, TrackRecordScore.symbol)).all()
    return [
        {
            "date": r.date,
            "symbol": r.symbol,
            "quality": r.quality,
            "valuation": r.valuation,
            "value_read": r.value_read,
            "catalyst": r.catalyst,
            "diversification": r.diversification,
            "total": r.total,
            "verdict": r.verdict,
            "degraded": r.degraded,
        }
        for r in rows
    ]


def upsert_track_record_scores(session: Session, scores: list[dict[str, Any]]) -> int:
    dedup: dict[tuple[str, str], dict[str, Any]] = {}
    for s in scores:
        dt, sym = str(s.get("date") or ""), _clean_symbol(s.get("symbol"))
        if dt and sym:
            dedup[(dt, sym)] = s
    count = 0
    for (dt, sym), s in dedup.items():
        existing = session.scalar(
            select(TrackRecordScore).where(TrackRecordScore.date == dt, TrackRecordScore.symbol == sym)
        )
        if existing:
            existing.quality = _to_float(s.get("quality"))
            existing.valuation = _to_float(s.get("valuation"))
            existing.value_read = str(s.get("value_read") or "")[:40]
            existing.catalyst = _to_float(s.get("catalyst"))
            existing.diversification = _to_float(s.get("diversification"))
            existing.total = _to_float(s.get("total"))
            existing.verdict = str(s.get("verdict") or "")[:32]
            existing.degraded = str(s.get("degraded") or "")[:8]
        else:
            session.add(
                TrackRecordScore(
                    date=dt,
                    symbol=sym,
                    quality=_to_float(s.get("quality")),
                    valuation=_to_float(s.get("valuation")),
                    value_read=str(s.get("value_read") or "")[:40],
                    catalyst=_to_float(s.get("catalyst")),
                    diversification=_to_float(s.get("diversification")),
                    total=_to_float(s.get("total")),
                    verdict=str(s.get("verdict") or "")[:32],
                    degraded=str(s.get("degraded") or "")[:8],
                )
            )
        count += 1
    session.flush()
    return count


# ---------------------------------------------------------------------------
# Database Maintenance: Trim Historical Data Older Than a Cutoff Date
# ---------------------------------------------------------------------------
def _parse_cutoff_date(before_date: str) -> tuple[str, datetime]:
    raw = str(before_date or "").strip()
    try:
        dt = datetime.strptime(raw, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError as exc:
        raise ValueError(f"before_date must be YYYY-MM-DD (got {before_date!r})") from exc
    return dt.strftime("%Y-%m-%d"), dt


def _as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def trim_historical_data(
    session: Session,
    *,
    before_date: str,
    include_runs: bool = True,
    include_track_record: bool = False,
    keep_latest_run: bool = True,
    dry_run: bool = True,
) -> dict[str, Any]:
    """Preview or delete historical runs/reports/checklists and/or track-record rows strictly older than before_date.

    Never touches live state tables (holdings, watchlist, options_watchlist, cash_accounts, app_settings)
    and never deletes currently active runs (queued/fetching/running).
    """
    cutoff_str, cutoff_dt = _parse_cutoff_date(before_date)
    if not include_runs and not include_track_record:
        raise ValueError("Select at least one data type to trim (include_runs and/or include_track_record)")

    all_runs = list(session.scalars(select(Run).order_by(desc(Run.started_at))).all())
    newest_run_id = all_runs[0].id if (all_runs and keep_latest_run) else None

    run_ids_to_delete: list[str] = []
    if include_runs:
        for r in all_runs:
            if r.id == newest_run_id:
                continue
            if r.status in ("queued", "fetching", "running"):
                continue
            started = _as_utc(r.started_at)
            if started is not None and started < cutoff_dt:
                run_ids_to_delete.append(r.id)

    reports_to_delete = 0
    checklists_to_delete = 0
    if run_ids_to_delete:
        reports_to_delete = len(
            session.scalars(select(RunReport.id).where(RunReport.run_id.in_(run_ids_to_delete))).all()
        )
        checklists_to_delete = len(
            session.scalars(select(ChecklistItem.id).where(ChecklistItem.run_id.in_(run_ids_to_delete))).all()
        )

    tr_recs_to_delete = 0
    tr_scores_to_delete = 0
    if include_track_record:
        tr_recs_to_delete = len(
            session.scalars(select(TrackRecordRec.id).where(TrackRecordRec.date < cutoff_str)).all()
        )
        tr_scores_to_delete = len(
            session.scalars(select(TrackRecordScore.id).where(TrackRecordScore.date < cutoff_str)).all()
        )

    if not dry_run:
        if run_ids_to_delete:
            session.execute(delete(RunReport).where(RunReport.run_id.in_(run_ids_to_delete)))
            session.execute(delete(ChecklistItem).where(ChecklistItem.run_id.in_(run_ids_to_delete)))
            session.execute(delete(Run).where(Run.id.in_(run_ids_to_delete)))
        if include_track_record:
            if tr_recs_to_delete:
                session.execute(delete(TrackRecordRec).where(TrackRecordRec.date < cutoff_str))
            if tr_scores_to_delete:
                session.execute(delete(TrackRecordScore).where(TrackRecordScore.date < cutoff_str))
        session.flush()

    remaining_runs = len(all_runs) - len(run_ids_to_delete)
    total_tr_recs = len(session.scalars(select(TrackRecordRec.id)).all())
    total_tr_scores = len(session.scalars(select(TrackRecordScore.id)).all())
    remaining_tr_recs = total_tr_recs - (tr_recs_to_delete if dry_run else 0)
    remaining_tr_scores = total_tr_scores - (tr_scores_to_delete if dry_run else 0)

    delete_set = set(run_ids_to_delete)
    kept_runs = [r for r in all_runs if r.id not in delete_set]
    oldest_remaining = kept_runs[-1].started_at.isoformat() if (kept_runs and kept_runs[-1].started_at) else None

    total_rows = (
        len(run_ids_to_delete)
        + reports_to_delete
        + checklists_to_delete
        + tr_recs_to_delete
        + tr_scores_to_delete
    )

    return {
        "before_date": cutoff_str,
        "dry_run": dry_run,
        "include_runs": include_runs,
        "include_track_record": include_track_record,
        "keep_latest_run": keep_latest_run,
        "runs": len(run_ids_to_delete),
        "run_ids": run_ids_to_delete,
        "run_reports": reports_to_delete,
        "checklist_items": checklists_to_delete,
        "track_record_recs": tr_recs_to_delete,
        "track_record_scores": tr_scores_to_delete,
        "total_rows": total_rows,
        "remaining": {
            "runs": remaining_runs,
            "track_record_recs": remaining_tr_recs,
            "track_record_scores": remaining_tr_scores,
        },
        "oldest_remaining_run": oldest_remaining,
    }
