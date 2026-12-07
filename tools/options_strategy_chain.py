"""Full-chain options strategy analytics and batch pre-fetcher (Yahoo Finance via yfinance).

Computes full Black-Scholes Greeks (Delta, Gamma, Theta/day, Vega) for BOTH calls and puts,
solves IV from mid prices when Yahoo's IV is missing/stale, computes HV20/HV60/52w HV rank,
IV/HV ratio, term structure, 25-delta skew, 1-sigma expected move, technical S/R levels,
earnings/ex-dividend dates, and official macro catalysts.

Note: Deliberately omits `from __future__ import annotations` because CrewAI's dynamic JSON
tool loader inspects `BaseTool.args_schema` via Pydantic v2 at import time.
"""

import csv
import math
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import yfinance as yf
from crewai.tools import BaseTool
from pydantic import BaseModel, Field

try:
    import market_data as _md
except ImportError:
    _md = None

ROOT = Path(__file__).resolve().parent.parent
SOURCE = "Yahoo Finance via yfinance"
DEFAULT_RATE = 0.04


class OptionsStrategyChainInput(BaseModel):
    symbol: str = Field(..., description="Underlying ticker, e.g. AAPL or MSFT")
    target_dte: int = Field(38, description="Preferred core days-to-expiry (default ~38 DTE, 30-45d sweet spot)")
    bias: str = Field("", description="Optional directional bias override (bullish, bearish, neutral, income)")
    max_risk: str = Field("", description="Optional max dollar risk override per trade")
    notes: str = Field("", description="Optional user notes for this symbol")


# ---------------------------------------------------------------------------
# Black-Scholes pricing, IV bisection, and Greeks (Calls & Puts)
# ---------------------------------------------------------------------------
def _ncdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _npdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def bs_price(opt_type: str, s: float, k: float, t: float, r: float, q: float, sigma: float) -> float:
    if t <= 0 or sigma <= 0 or s <= 0 or k <= 0:
        return max(0.0, s - k) if opt_type == "call" else max(0.0, k - s)
    sqt = math.sqrt(t)
    d1 = (math.log(s / k) + (r - q + 0.5 * sigma * sigma) * t) / (sigma * sqt)
    d2 = d1 - sigma * sqt
    if opt_type == "call":
        return s * math.exp(-q * t) * _ncdf(d1) - k * math.exp(-r * t) * _ncdf(d2)
    return k * math.exp(-r * t) * _ncdf(-d2) - s * math.exp(-q * t) * _ncdf(-d1)


def solve_iv(opt_type: str, price: float, s: float, k: float, t: float, r: float, q: float) -> Optional[float]:
    """Bisection implied-volatility solver for calls or puts."""
    if price <= 0 or t <= 0 or s <= 0 or k <= 0:
        return None
    lo, hi = 1e-4, 5.0
    p_lo = bs_price(opt_type, s, k, t, r, q, lo)
    p_hi = bs_price(opt_type, s, k, t, r, q, hi)
    if not (p_lo <= price <= p_hi):
        return None
    for _ in range(70):
        mid = 0.5 * (lo + hi)
        if bs_price(opt_type, s, k, t, r, q, mid) > price:
            hi = mid
        else:
            lo = mid
    return 0.5 * (lo + hi)


def bs_greeks(opt_type: str, s: float, k: float, t: float, r: float, q: float, sigma: Optional[float]) -> Dict[str, Optional[float]]:
    """Return Delta, Gamma, Theta (per calendar day), Vega (per 1% IV change)."""
    if not sigma or sigma <= 0 or t <= 0 or s <= 0 or k <= 0:
        return {"delta": None, "gamma": None, "theta": None, "vega": None}
    sqt = math.sqrt(t)
    d1 = (math.log(s / k) + (r - q + 0.5 * sigma * sigma) * t) / (sigma * sqt)
    d2 = d1 - sigma * sqt
    eqt = math.exp(-q * t)
    ert = math.exp(-r * t)
    pdf = _npdf(d1)
    gamma = (eqt * pdf) / (s * sigma * sqt)
    vega = (s * eqt * pdf * sqt) / 100.0  # $ change per +1% IV
    if opt_type == "call":
        delta = eqt * _ncdf(d1)
        theta_ann = -(s * eqt * pdf * sigma) / (2.0 * sqt) - r * k * ert * _ncdf(d2) + q * s * eqt * _ncdf(d1)
    else:
        delta = eqt * (_ncdf(d1) - 1.0)
        theta_ann = -(s * eqt * pdf * sigma) / (2.0 * sqt) + r * k * ert * _ncdf(-d2) - q * s * eqt * _ncdf(-d1)
    return {"delta": delta, "gamma": gamma, "theta": theta_ann / 365.0, "vega": vega}


# ---------------------------------------------------------------------------
# Market, Volatility & Technical helpers
# ---------------------------------------------------------------------------
def _risk_free() -> float:
    def _fetch() -> float:
        try:
            irx = yf.Ticker("^IRX").history(period="5d")["Close"].dropna()
            return float(irx.iloc[-1]) / 100.0 if len(irx) else DEFAULT_RATE
        except Exception:
            return DEFAULT_RATE

    if _md is not None:
        val = _md.resilient("risk_free_irx", {"sym": "^IRX"}, 3600, lambda: f"{_fetch():.6f}")
        try:
            return float(val)
        except Exception:
            return DEFAULT_RATE
    return _fetch()


def _history_df(symbol: str) -> pd.DataFrame:
    if _md is not None:
        try:
            df = _md.get_ohlcv(symbol, period="2y")
            if df is not None and not df.empty:
                return df.tail(252)
        except Exception:
            pass
    try:
        df = yf.Ticker(symbol).history(period="1y", interval="1d", auto_adjust=True)
        return df if df is not None else pd.DataFrame()
    except Exception:
        return pd.DataFrame()


def _vol_and_tech_summary(symbol: str, hist: pd.DataFrame) -> Dict[str, object]:
    if hist is None or hist.empty or len(hist) < 25:
        return {}
    close = hist["Close"].dropna()
    high = hist["High"].dropna()
    low = hist["Low"].dropna()
    spot = float(close.iloc[-1])
    asof = close.index[-1].strftime("%Y-%m-%d")

    log_ret = np.log(close / close.shift(1)).dropna()
    hv20_series = log_ret.rolling(20).std() * math.sqrt(252)
    hv20 = float(hv20_series.iloc[-1]) if len(hv20_series.dropna()) else None
    hv60 = float(log_ret.tail(60).std() * math.sqrt(252)) if len(log_ret) >= 60 else None
    hv_valid = hv20_series.dropna()
    hv_rank = None
    if hv20 is not None and len(hv_valid) >= 30:
        hv_rank = float((hv_valid <= hv20).mean() * 100.0)

    sma20 = float(close.tail(20).mean())
    sma50 = float(close.tail(50).mean()) if len(close) >= 50 else None
    sma200 = float(close.tail(200).mean()) if len(close) >= 200 else None

    # Daily trend
    if sma50 is not None:
        if spot > sma20 > sma50:
            trend = "Up"
        elif spot < sma20 < sma50:
            trend = "Down"
        else:
            trend = "Sideways"
    else:
        trend = "Up" if spot > sma20 else "Down"

    # RSI(14) Wilder
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    rsi = float((100 - 100 / (1 + rs)).iloc[-1]) if len(rs.dropna()) else None

    # ATR(14)%
    prev_c = close.shift(1)
    tr = pd.concat([(high - low), (high - prev_c).abs(), (low - prev_c).abs()], axis=1).max(axis=1)
    atr14 = float(tr.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean().iloc[-1]) if len(tr.dropna()) >= 14 else None
    atr_pct = (atr14 / spot) if (atr14 and spot > 0) else None

    sup20, res20 = float(low.tail(20).min()), float(high.tail(20).max())
    sup60 = float(low.tail(60).min()) if len(low) >= 60 else sup20
    res60 = float(high.tail(60).max()) if len(high) >= 60 else res20

    return {
        "spot": spot,
        "asof": asof,
        "hv20": hv20,
        "hv60": hv60,
        "hv_rank": hv_rank,
        "sma20": sma20,
        "sma50": sma50,
        "sma200": sma200,
        "trend": trend,
        "rsi": rsi,
        "atr_pct": atr_pct,
        "sup20": sup20,
        "res20": res20,
        "sup60": sup60,
        "res60": res60,
    }


def _is_third_friday(d: date) -> bool:
    return d.weekday() == 4 and 15 <= d.day <= 21


def _select_expiries(expiries: List[str], today: date, target_dte: int = 38) -> List[Tuple[str, str, int]]:
    """Pick up to 4 representative expiry buckets: front, core, back, leaps."""
    parsed = []
    for exp in expiries:
        try:
            d = date.fromisoformat(exp)
        except ValueError:
            continue
        dte = (d - today).days
        if dte >= 10:
            parsed.append((exp, d, dte))
    if not parsed:
        return []

    chosen: List[Tuple[str, str, int]] = []
    used: set = set()

    def _pick(label: str, lo: int, hi: int, ideal: int) -> None:
        cands = [x for x in parsed if lo <= x[2] <= hi and x[0] not in used]
        if not cands:
            return
        # Prefer standard 3rd-Friday monthly when within 7 days of ideal.
        cands.sort(key=lambda x: (abs(x[2] - ideal) - (5 if _is_third_friday(x[1]) else 0), abs(x[2] - ideal)))
        best = cands[0]
        used.add(best[0])
        chosen.append((label, best[0], best[2]))

    _pick("Front", 12, 27, 21)
    _pick("Core", max(28, target_dte - 12), max(55, target_dte + 17), target_dte)
    _pick("Back", 56, 120, 75)
    _pick("LEAPS", 170, 420, 240)

    if not chosen:
        # Fallback to first 2 available expiries >= 10 DTE
        for exp, _, dte in parsed[:2]:
            chosen.append(("Avail", exp, dte))
    return chosen


def _quote_mid(row: pd.Series) -> Tuple[Optional[float], Optional[float], str]:
    bid = float(row.get("bid") or 0)
    ask = float(row.get("ask") or 0)
    last = float(row.get("lastPrice") or 0)
    if bid > 0 and ask > 0 and ask >= bid:
        mid = 0.5 * (bid + ask)
        sprd = (ask - bid) / mid if mid > 0 else None
        return mid, sprd, "mid"
    if last > 0:
        return last, None, "stale"
    return None, None, "none"


def _enrich_side(df: pd.DataFrame, opt_type: str, spot: float, dte: int, r: float, q: float) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    t = max(dte, 1) / 365.0
    rows = []
    for _, row in df.iterrows():
        k = float(row["strike"])
        mid, sprd, basis = _quote_mid(row)
        iv_raw = row.get("impliedVolatility")
        iv = float(iv_raw) if iv_raw is not None and not pd.isna(iv_raw) else None
        if (iv is None or iv < 0.03 or iv > 4.0) and mid:
            iv = solve_iv(opt_type, mid, spot, k, t, r, q)
        g = bs_greeks(opt_type, spot, k, t, r, q, iv)
        oi = int(row.get("openInterest") or 0) if not pd.isna(row.get("openInterest")) else 0
        vol = int(row.get("volume") or 0) if not pd.isna(row.get("volume")) else 0
        rows.append({
            "strike": k,
            "bid": float(row.get("bid") or 0),
            "ask": float(row.get("ask") or 0),
            "mid": mid,
            "sprd": sprd,
            "basis": basis,
            "iv": iv,
            "delta": g["delta"],
            "gamma": g["gamma"],
            "theta": g["theta"],
            "vega": g["vega"],
            "oi": oi,
            "vol": vol,
        })
    out = pd.DataFrame(rows)
    return out[out["mid"].notna() & out["delta"].notna()] if not out.empty else out


def _curate_strikes(df: pd.DataFrame, target_deltas: List[float]) -> pd.DataFrame:
    """Pick the closest liquid strike for each target delta (deduplicated, sorted by strike)."""
    if df.empty:
        return df
    picked_idx: List[int] = []
    seen_strikes: set = set()
    for td in target_deltas:
        # Small preference for strikes with real open interest & tighter spreads when delta is nearly tied.
        score = (df["delta"] - td).abs() + np.where(df["oi"] < 25, 0.04, 0.0) + np.where(df["basis"] == "stale", 0.03, 0.0)
        best_i = score.idxmin()
        k = float(df.loc[best_i, "strike"])
        if k not in seen_strikes and abs(float(df.loc[best_i, "delta"]) - td) <= 0.14:
            seen_strikes.add(k)
            picked_idx.append(best_i)
    if not picked_idx:
        return pd.DataFrame()
    return df.loc[picked_idx].sort_values("strike")


def _atm_iv(calls: pd.DataFrame, puts: pd.DataFrame, spot: float) -> Optional[float]:
    ivs = []
    for side in (calls, puts):
        if side.empty:
            continue
        idx = (side["strike"] - spot).abs().idxmin()
        v = side.loc[idx, "iv"]
        if v is not None and not pd.isna(v):
            ivs.append(float(v))
    return float(np.mean(ivs)) if ivs else None


def _delta_iv(df: pd.DataFrame, target_delta: float) -> Optional[float]:
    if df.empty:
        return None
    idx = (df["delta"] - target_delta).abs().idxmin()
    if abs(float(df.loc[idx, "delta"]) - target_delta) > 0.12:
        return None
    v = df.loc[idx, "iv"]
    return float(v) if v is not None and not pd.isna(v) else None


def _f(val, fmt: str) -> str:
    if val is None or (isinstance(val, float) and (math.isnan(val) or math.isinf(val))):
        return "N/A"
    return format(val, fmt)


def _format_chain_table(df: pd.DataFrame) -> List[str]:
    if df.empty:
        return ["*No liquid strikes in target delta buckets.*"]
    lines = [
        "| Strike | Bid | Ask | Mid | Sprd | IV | Delta | Theta/d | Vega | OI | Vol |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for _, r in df.iterrows():
        sprd_s = _f(r["sprd"], ".0%") if r["sprd"] is not None else r["basis"]
        lines.append(
            f"| {r['strike']:g} | {r['bid']:.2f} | {r['ask']:.2f} | {r['mid']:.2f} | {sprd_s} | "
            f"{_f(r['iv'], '.0%')} | {_f(r['delta'], '+.2f')} | {_f(r['theta'], '+.3f')} | "
            f"{_f(r['vega'], '.3f')} | {int(r['oi']):,} | {int(r['vol']):,} |"
        )
    return lines


def _symbol_events(t: yf.Ticker, today: date) -> Tuple[Optional[date], Optional[date], Optional[float]]:
    earnings = None
    ex_div = None
    div_amt = None
    try:
        cal = t.calendar or {}
        edates = [d for d in cal.get("Earnings Date", []) if isinstance(d, date) and d >= today]
        if edates:
            earnings = min(edates)
        ex = cal.get("Ex-Dividend Date")
        if isinstance(ex, date) and ex >= today:
            ex_div = ex
    except Exception:
        pass
    try:
        info = t.info or {}
        rate = info.get("dividendRate")
        if rate:
            div_amt = float(rate) / 4.0  # approximate quarterly dividend
        if not ex_div and info.get("exDividendDate"):
            ts = info.get("exDividendDate")
            if isinstance(ts, (int, float)) and ts > 0:
                d = datetime.fromtimestamp(ts, tz=ZoneInfo("UTC")).date()
                if d >= today:
                    ex_div = d
    except Exception:
        pass
    return earnings, ex_div, div_amt


# ---------------------------------------------------------------------------
# Public Tool + Batch Dossier Prefetcher
# ---------------------------------------------------------------------------
def _build_symbol_dossier(
    symbol: str,
    target_dte: int = 38,
    bias: str = "",
    max_risk: str = "",
    notes: str = "",
    holding_info: Optional[Dict[str, object]] = None,
) -> str:
    symbol = symbol.strip().upper()
    today = date.today()
    now = datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d %H:%M ET")

    hist = _history_df(symbol)
    vt = _vol_and_tech_summary(symbol, hist)
    try:
        t = yf.Ticker(symbol)
        expiries = list(t.options or [])
        info = t.info or {}
    except Exception as e:
        return f"## {symbol} Options Dossier\nERROR fetching options for {symbol}: {e}. Mark as NO TRADE / N/A (unavailable)."

    if not vt:
        try:
            h5 = t.history(period="5d", auto_adjust=False)["Close"].dropna()
            spot = float(h5.iloc[-1])
            asof = h5.index[-1].strftime("%Y-%m-%d")
            vt = {"spot": spot, "asof": asof}
        except Exception as e:
            return f"## {symbol} Options Dossier\nERROR fetching spot price for {symbol}: {e}."

    spot = float(vt["spot"])
    div_rate = float(info.get("dividendRate") or 0)
    q = div_rate / spot if (div_rate and spot > 0) else 0.0
    r = _risk_free()
    earnings, ex_div, qtr_div = _symbol_events(t, today)

    if not expiries:
        return (
            f"## {symbol} Options Dossier\n"
            f"Spot `${spot:,.2f}` ({vt.get('asof', 'N/A')}). **No listed options on Yahoo Finance** -> recommend `NO TRADE`."
        )

    selected = _select_expiries(expiries, today, target_dte=target_dte)
    bucket_data: List[Tuple[str, str, int, pd.DataFrame, pd.DataFrame, Optional[float]]] = []
    for label, exp, dte in selected:
        try:
            ch = t.option_chain(exp)
            calls = _enrich_side(ch.calls, "call", spot, dte, r, q)
            puts = _enrich_side(ch.puts, "put", spot, dte, r, q)
            atm = _atm_iv(calls, puts, spot)
            bucket_data.append((label, exp, dte, calls, puts, atm))
        except Exception:
            continue

    if not bucket_data:
        return f"## {symbol} Options Dossier\nSpot `${spot:,.2f}` — ERROR loading option chains. Mark as NO TRADE."

    # Pick Core bucket (or first available) for vol regime, skew, expected move
    core = next((b for b in bucket_data if b[0] == "Core"), bucket_data[0])
    _, core_exp, core_dte, core_calls, core_puts, core_iv = core
    front_iv = next((b[5] for b in bucket_data if b[0] == "Front"), None)
    back_iv = next((b[5] for b in bucket_data if b[0] == "Back"), None)

    hv20 = vt.get("hv20")
    hv60 = vt.get("hv60")
    hv_rank = vt.get("hv_rank")
    iv_hv = (core_iv / hv20) if (core_iv and hv20 and hv20 > 0) else None
    if iv_hv is not None:
        vol_regime = "Rich (sell vol)" if iv_hv >= 1.15 else ("Cheap (buy vol)" if iv_hv <= 0.90 else "Fair / Neutral")
    else:
        vol_regime = "Unknown"

    # Term structure
    if front_iv and back_iv:
        diff_ts = back_iv - front_iv
        term_struct = f"{'Contango' if diff_ts >= 0.02 else ('Backwardation' if diff_ts <= -0.02 else 'Flat')} (Front {_f(front_iv, '.0%')} -> Core {_f(core_iv, '.0%')} -> Back {_f(back_iv, '.0%')})"
    elif core_iv:
        term_struct = f"Core ATM IV {_f(core_iv, '.0%')}"
    else:
        term_struct = "N/A"

    # 25-delta skew on core expiry
    c25_iv = _delta_iv(core_calls, 0.25)
    p25_iv = _delta_iv(core_puts, -0.25)
    skew = (p25_iv - c25_iv) if (p25_iv is not None and c25_iv is not None) else None
    exp_move_pct = (core_iv * math.sqrt(core_dte / 365.0)) if core_iv else None
    exp_move_dlr = (spot * exp_move_pct) if exp_move_pct else None

    # Build compact Markdown dossier
    out = [f"## {symbol} Options Dossier (retrieved {now})"]
    sector = info.get("sector") or "ETF / N/A"
    out.append(
        f"- **Market & Tech:** Spot **${spot:,.2f}** (close {vt.get('asof', 'N/A')}) | Sector: {sector} | "
        f"Trend: **{vt.get('trend', 'N/A')}** (SMA20 {_f(vt.get('sma20'), ',.2f')}, SMA50 {_f(vt.get('sma50'), ',.2f')}, SMA200 {_f(vt.get('sma200'), ',.2f')}) | "
        f"RSI(14): {_f(vt.get('rsi'), '.1f')} | ATR14: {_f(vt.get('atr_pct'), '.1%')} | "
        f"Support 20d/60d: {_f(vt.get('sup20'), ',.2f')}/{_f(vt.get('sup60'), ',.2f')} | "
        f"Resistance 20d/60d: {_f(vt.get('res20'), ',.2f')}/{_f(vt.get('res60'), ',.2f')}"
    )
    out.append(
        f"- **Volatility Regime:** **{vol_regime}** | Core ATM IV ({core_exp}, {core_dte}d): {_f(core_iv, '.1%')} | "
        f"HV20: {_f(hv20, '.1%')} | HV60: {_f(hv60, '.1%')} | 52w HV Rank: {_f(hv_rank, '.0f')}% | "
        f"IV/HV20: {_f(iv_hv, '.2f')}x | 25Δ Put−Call Skew: {_f(skew, '+.1%')} | "
        f"1σ Expected Move ({core_dte}d): ±${_f(exp_move_dlr, ',.2f')} (±{_f(exp_move_pct, '.1%')})"
    )
    out.append(f"- **Term Structure:** {term_struct} | Risk-free: {r:.2%} | Div yield: {q:.2%}")
    out.append(
        f"- **Events:** Next earnings: **{earnings or 'N/A (none scheduled)'}** | "
        f"Next ex-div: **{ex_div or 'None'}**" + (f" (~${qtr_div:.2f}/sh est)" if (ex_div and qtr_div) else "")
    )
    if holding_info:
        sh = int(holding_info.get("shares") or 0)
        avg = holding_info.get("avg_cost")
        out.append(
            f"- **Current Holding:** Own **{sh:,} shares** (avg cost ${_f(avg, ',.2f')}) -> eligible for {sh // 100} covered call / collar contract(s)."
        )
    else:
        out.append("- **Current Holding:** Not currently held in portfolio.csv (0 shares).")

    prefs = []
    if bias:
        prefs.append(f"Bias={bias}")
    if max_risk:
        prefs.append(f"MaxRisk={max_risk}")
    if target_dte != 38:
        prefs.append(f"TargetDTE={target_dte}")
    if notes:
        prefs.append(f"Notes={notes}")
    if prefs:
        out.append("- **User Preferences (options.csv):** " + " | ".join(prefs))

    # Curated strike tables per expiry bucket
    for label, exp, dte, calls, puts, atm in bucket_data:
        spans_earn = bool(earnings and today <= earnings <= date.fromisoformat(exp))
        spans_div = bool(ex_div and today <= ex_div <= date.fromisoformat(exp))
        flags = []
        if spans_earn:
            flags.append("⚠️ SPANS EARNINGS")
        if spans_div:
            flags.append("EX-DIV IN EXPIRY")
        flag_s = (" | " + ", ".join(flags)) if flags else ""
        out.append(f"\n### {symbol} — {label} Expiry `{exp}` ({dte} DTE, ATM IV {_f(atm, '.1%')}{flag_s})")

        if label == "LEAPS":
            c_sub = _curate_strikes(calls, [0.80, 0.70, 0.55])
            out.append("**Calls (LEAPS / PMCC long leg candidates):**")
            out.extend(_format_chain_table(c_sub))
        else:
            c_sub = _curate_strikes(calls, [0.75, 0.55, 0.35, 0.25, 0.15, 0.10])
            p_sub = _curate_strikes(puts, [-0.50, -0.35, -0.25, -0.15, -0.10])
            out.append("**Calls:**")
            out.extend(_format_chain_table(c_sub))
            out.append("**Puts:**")
            out.extend(_format_chain_table(p_sub))

    return "\n".join(out)


class OptionsStrategyChainTool(BaseTool):
    name: str = "options_strategy_chain"
    description: str = (
        "Full calls+puts options strategy dossier for ONE ticker: spot, technical S/R, HV20/HV60/52w HV rank, "
        "ATM IV, IV/HV ratio, term structure, 25-delta skew, 1-sigma expected move, earnings/ex-div dates, "
        "and curated Front/Core/Back/LEAPS call & put strike ladders with Bid/Ask/Mid, Spread%, IV, Delta, Theta, Vega, OI, Vol."
    )
    args_schema: type[BaseModel] = OptionsStrategyChainInput

    def _run(
        self,
        symbol: str,
        target_dte: int = 38,
        bias: str = "",
        max_risk: str = "",
        notes: str = "",
    ) -> str:
        args = dict(symbol=symbol.strip().upper(), target_dte=target_dte, bias=bias, max_risk=max_risk, notes=notes)
        if _md is None:
            return _build_symbol_dossier(**args)
        return _md.resilient("options_strategy_chain", args, 900, lambda: _build_symbol_dossier(**args))


def load_options_csv(path: Optional[Path] = None) -> List[Dict[str, str]]:
    """Load data/options.csv (supports single 'symbol' column plus optional bias/max_risk/target_dte/notes)."""
    p = path or (ROOT / "data" / "options.csv")
    if not p.exists():
        raise FileNotFoundError(f"Options watchlist file not found: {p}")
    rows: List[Dict[str, str]] = []
    seen: set = set()
    with p.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for r in reader:
            norm = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items()}
            sym = (norm.get("symbol") or norm.get("ticker") or "").upper()
            if not sym or sym in seen:
                continue
            seen.add(sym)
            rows.append({
                "symbol": sym,
                "bias": norm.get("bias", ""),
                "max_risk": norm.get("max_risk", ""),
                "target_dte": norm.get("target_dte", ""),
                "notes": norm.get("notes", ""),
            })
    return rows


def _load_portfolio_and_cash() -> Tuple[Dict[str, Dict[str, object]], float]:
    holdings: Dict[str, Dict[str, object]] = {}
    pf = ROOT / "data" / "portfolio.csv"
    if pf.exists():
        try:
            with pf.open(newline="", encoding="utf-8-sig") as f:
                for r in csv.DictReader(f):
                    sym = (r.get("symbol") or "").strip().upper()
                    if not sym:
                        continue
                    try:
                        sh = int(float(r.get("shares") or 0))
                    except ValueError:
                        sh = 0
                    try:
                        avg = float(r.get("avg_cost") or 0)
                    except ValueError:
                        avg = 0.0
                    holdings[sym] = {"shares": sh, "avg_cost": avg}
        except Exception:
            pass

    cash = 0.0
    cf = ROOT / "data" / "cash.csv"
    if cf.exists():
        try:
            with cf.open(newline="", encoding="utf-8-sig") as f:
                for r in csv.DictReader(f):
                    try:
                        cash += float((r.get("amount") or "0").replace(",", "").replace("$", ""))
                    except ValueError:
                        continue
        except Exception:
            pass
    return holdings, cash


def _macro_window_table(days: int = 45) -> str:
    """Load official Fed/BLS/BEA macro catalysts covering the next `days` from data/macro_calendar.csv."""
    macro_csv = ROOT / "data" / "macro_calendar.csv"
    if not macro_csv.exists():
        return "*Macro calendar file not available.*"
    today = date.today()
    end = today + timedelta(days=days)
    rows = []
    try:
        with macro_csv.open(newline="", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                try:
                    d = date.fromisoformat((r.get("date") or "").strip())
                except ValueError:
                    continue
                if today <= d <= end:
                    rows.append((r["date"].strip(), (r.get("time_et") or "").strip(), (r.get("event") or "").strip()))
    except Exception:
        return "*Macro calendar could not be read.*"
    if not rows:
        return "*No scheduled FOMC/CPI/PPI/PCE/NFP events in local calendar window.*"
    lines = ["| Date | Time ET | Macro Event |", "|---|---|---|"]
    for d, tm, ev in rows:
        lines.append(f"| {d} | {tm} | {ev} |")
    return "\n".join(lines)


def build_options_dossier(rows: List[Dict[str, str]], max_workers: int = 4) -> Tuple[str, List[str]]:
    """Parallel batch pre-fetcher for all symbols in options.csv (used by both standalone & crew runs)."""
    holdings, cash = _load_portfolio_and_cash()
    today = date.today().isoformat()
    default_cap = cash * 0.02 if cash > 0 else 2500.0

    # Batch prefetch 2y OHLCV once if market_data is available (shares cache with main crew).
    symbols = [r["symbol"] for r in rows]
    if _md is not None and symbols:
        try:
            _md.prefetch_ohlcv(symbols, period="2y")
        except Exception:
            pass

    results: Dict[str, str] = {}
    issues: List[str] = []

    def _one(row: Dict[str, str]) -> Tuple[str, str]:
        sym = row["symbol"]
        try:
            tdte = int(row["target_dte"]) if row.get("target_dte") else 38
        except ValueError:
            tdte = 38
        args = dict(
            symbol=sym,
            target_dte=tdte,
            bias=row.get("bias", ""),
            max_risk=row.get("max_risk", ""),
            notes=row.get("notes", ""),
        )
        h_info = holdings.get(sym)
        if _md is not None:
            cache_args = {**args, "held_sh": int(h_info["shares"]) if h_info else 0}
            text = _md.resilient(
                "options_strategy_chain",
                cache_args,
                900,
                lambda: _build_symbol_dossier(**args, holding_info=h_info),
            )
        else:
            text = _build_symbol_dossier(**args, holding_info=h_info)
        return sym, text

    with ThreadPoolExecutor(max_workers=max(1, min(max_workers, len(rows) or 1))) as ex:
        futs = [ex.submit(_one, r) for r in rows]
        for fut in as_completed(futs):
            sym, txt = fut.result()
            results[sym] = txt
            if "ERROR" in txt:
                issues.append(f"{sym}: error fetching options chain")

    header = [
        f"# Pre-Fetched Options Strategy Dossier — {today}",
        f"- **Account Context:** Available Cash: **${cash:,.0f}** | Default per-trade risk cap (2% cash): **${default_cap:,.0f}** | Margin level: **Level 4 (Full Options Desk)**",
        f"- **Tracked Symbols ({len(symbols)}):** {', '.join(symbols)}",
        "\n## Upcoming US Macro Catalysts (Next 45 Days)",
        _macro_window_table(45),
        "",
    ]
    body = [results[s] for s in symbols if s in results]
    return "\n\n---\n\n".join(["\n".join(header)] + body), issues
