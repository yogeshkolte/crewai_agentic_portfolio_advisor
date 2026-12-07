"""Batch valuation multiples for peer comparison (Yahoo Finance via yfinance).

Why this exists alongside tools/fundamentals.py:
    holdings_fundamental_review_task compares each holding against 2-3 peers on P/E,
    EV/EBITDA and P/FCF. Previously the agent called the single-ticker `fundamentals`
    tool 18 times in 3 tool rounds, injecting ~36,000 chars (~9,000 tokens) of full
    4-year financial statements and estimate sub-tables into gemini-4-neon's context.
    This batch tool fetches only `t.info` for up to 30 comma-separated peers in ONE
    tool call and returns a compact ~80-char/row table (~95% fewer tokens, 1 turn).
"""
from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import yfinance as yf
from crewai.tools import BaseTool
from pydantic import BaseModel, Field

try:
    import market_data as _md
except ImportError:
    _md = None

SOURCE = "Yahoo Finance via yfinance"
MAX_SYMBOLS = 30


class PeerMultiplesInput(BaseModel):
    symbols: str = Field(
        ...,
        description="Comma-separated peer ticker symbols, e.g. 'MSFT, META, CRWD, PANW' (up to 30 in one call).",
    )


def _ok(x: Any) -> bool:
    return x is not None and not (isinstance(x, float) and math.isnan(x))


def _money(x: Any) -> str:
    if not _ok(x):
        return "N/A"
    x = float(x)
    for unit, div in (("T", 1e12), ("B", 1e9), ("M", 1e6)):
        if abs(x) >= div:
            return f"{x / div:,.1f}{unit}"
    return f"{x:,.0f}"


def _ratio(x: Any, d: int = 1) -> str:
    return f"{float(x):,.{d}f}" if _ok(x) else "N/A"


def _pct(x: Any) -> str:
    return f"{float(x) * 100:+.1f}%" if _ok(x) else "N/A"


def _row_from_info(symbol: str, i: dict) -> str:
    """Format one compact markdown row from a yfinance info dict (pure; testable)."""
    if not i or not (i.get("longName") or i.get("shortName") or i.get("currentPrice") or i.get("regularMarketPrice")):
        return f"| {symbol} | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A |"
    price = i.get("currentPrice") or i.get("regularMarketPrice")
    mcap, fcf = i.get("marketCap"), i.get("freeCashflow")
    fcf_yield = (fcf / mcap) if _ok(fcf) and _ok(mcap) and mcap else None
    p_fcf = (mcap / fcf) if _ok(fcf) and _ok(mcap) and fcf > 0 else None
    pe = f"{_ratio(i.get('trailingPE'))} / {_ratio(i.get('forwardPE'))}"
    return (
        f"| {symbol} | {_ratio(price, 2)} | {_money(mcap)} | {pe} | "
        f"{_ratio(i.get('enterpriseToEbitda'))} | {_ratio(p_fcf)} | {_pct(fcf_yield)} | "
        f"{_pct(i.get('revenueGrowth'))} | {_pct(i.get('operatingMargins'))} |"
    )


def _fetch_one(symbol: str) -> str:
    try:
        info = yf.Ticker(symbol).info or {}
        return _row_from_info(symbol, info)
    except Exception as e:
        return f"| {symbol} | ERROR: {str(e)[:40]} | - | - | - | - | - | - | - |"


class PeerMultiplesTool(BaseTool):
    name: str = "peer_multiples"
    description: str = (
        "Batch valuation multiples for peer comparison. Pass up to 30 comma-separated tickers "
        "in ONE call (e.g. 'MSFT, META, CRWD, PANW') to get a compact table of price, market cap, "
        "trailing/forward P/E, EV/EBITDA, P/FCF, FCF yield, YoY revenue growth and operating margin. "
        "Always use this instead of calling fundamentals repeatedly for peers."
    )
    args_schema: type[BaseModel] = PeerMultiplesInput

    def _run(self, symbols: str) -> str:
        syms = list(dict.fromkeys(s.strip().upper() for s in symbols.replace(";", ",").split(",") if s.strip()))
        if not syms:
            return "ERROR: no symbols given."
        syms = syms[:MAX_SYMBOLS]
        key = {"symbols": ",".join(sorted(syms))}
        if _md is None:
            return self._fetch(syms)
        return _md.resilient("peer_multiples", key, 12 * 3600, lambda: self._fetch(syms))

    def _fetch(self, syms: list[str]) -> str:
        with ThreadPoolExecutor(max_workers=min(4, max(1, len(syms)))) as pool:
            rows = list(pool.map(_fetch_one, syms))
        now = datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d %H:%M ET")
        return "\n".join([
            f"## Peer valuation multiples ({len(syms)} symbols)",
            f"Source: {SOURCE}, retrieved {now}.",
            "",
            "| Symbol | Price | MCap | P/E trl/fwd | EV/EBITDA | P/FCF | FCF% | Rev grwth | Op margin |",
            "|---|---|---|---|---|---|---|---|---|",
            *rows,
        ])
