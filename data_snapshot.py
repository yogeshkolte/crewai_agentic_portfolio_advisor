"""Fetch all market data once, before any agent runs.

WHY
    Previously each agent fetched its own data with its tools. If an agent failed, the data
    it had gathered was lost to every task after it, and agents sometimes saw slightly
    different prices. Now the input check (guardrails.validate_inputs) calls build() once at
    the start of the run. The results go to every task as inputs, so no task depends on
    another one to get its numbers. Agents keep their tools to refresh anything missing.

WHAT IS FETCHED (the same tools the agents use, so the same retries, cache and backups apply)
    events_calendar      all holdings and watchlist symbols    -> {data_events}
    price_indicators     SPY, QQQ, IWM + 11 sector ETFs         -> {data_market}
    market_internals     breadth, credit spreads, leadership     -> appended to {data_market}
    price_indicators     every holding and watchlist symbol     -> {data_prices}
    fundamentals         holdings / watchlist                   -> {data_fundamentals_holdings} / {data_fundamentals_watchlist}
    portfolio_analytics  holdings with your risk limits         -> {data_portfolio}
    track_record         past plans/screens scored vs SPY       -> {data_track_record} / {data_track_record_scores}
    a status table of what worked and what didn't              -> {data_status}

    Everything is also saved as output/<YYYYMMDD>_00_data_snapshot.md, so you can check any
    figure an agent used against the raw data.

    SNAPSHOT_WORKERS (default 3) sets how many fetches run at once; more is faster but more
    likely to hit Yahoo's rate limit.
"""
import importlib.util
import logging
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
log = logging.getLogger("portfolio_crew.data")

SLICES = ("data_events", "data_market", "data_prices", "data_fundamentals_holdings",
          "data_fundamentals_watchlist", "data_portfolio", "data_track_record", "data_track_record_scores",
          "data_status")
# Broad market, then the 11 SPDR sector ETFs (for the market briefing's sector rotation table).
BENCHMARKS = ("SPY", "QQQ", "IWM",
              "XLK", "XLF", "XLE", "XLV", "XLI", "XLY", "XLP", "XLU", "XLB", "XLRE", "XLC")


def _tool(name: str):
    """Load tools/<name>.py the way CrewAI does and return an instance of its tool class."""
    from crewai.tools import BaseTool

    spec = importlib.util.spec_from_file_location(f"snapshot_tools.{name}", ROOT / "tools" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for attr in dir(module):
        obj = getattr(module, attr)
        if isinstance(obj, type) and issubclass(obj, BaseTool) and obj is not BaseTool:
            return obj()
    raise RuntimeError(f"no tool class in tools/{name}.py")


def _status(out: str) -> str:
    first = out.strip().splitlines()[0] if out.strip() else "empty result"
    if out.startswith("ERROR"):
        return "FAILED: " + first[:140]
    if "backup source" in out:
        return "OK (backup source used)"
    if "WARNING" in out:
        warn = next(l for l in out.splitlines() if "WARNING" in l)
        return "PARTIAL: " + warn[:140]
    return "OK"


# Diversification score and Yahoo sector per watchlist name, computed by portfolio_fit()
# (read by guardrails.assemble_watchlist_report and guardrails.watchlist_scores).
FIT: dict[str, int] = {}
FIT_SECTOR: dict[str, str] = {}
# Factual technical indicators per symbol, captured by compact_prices_table()
# (read by guardrails.assemble_technicals_report so technical_analyst skips copying 330+ cells).
PRICE_FACTS: dict[str, dict[str, str]] = {}


# Map Yahoo Finance sector names to their SPDR sector ETF so technicals get RS vs sector ETF
# automatically in data_snapshot without the technical analyst making 50+ tool calls.
SECTOR_ETF = {
    "technology": "XLK",
    "financial services": "XLF", "financials": "XLF",
    "energy": "XLE",
    "healthcare": "XLV", "health care": "XLV",
    "industrials": "XLI",
    "consumer cyclical": "XLY", "consumer discretionary": "XLY",
    "consumer defensive": "XLP", "consumer staples": "XLP",
    "utilities": "XLU",
    "basic materials": "XLB", "materials": "XLB",
    "real estate": "XLRE",
    "communication services": "XLC",
}


def sector_etf_for(sector: str) -> str | None:
    return SECTOR_ETF.get((sector or "").strip().lower())


def _sector_industry(fundamentals: str) -> tuple[str, str]:
    m = re.search(r"\| Name / sector / industry \| (.*) / (.*?) / (.*?) \|", fundamentals or "")
    return (m.group(2).strip(), m.group(3).strip()) if m else ("N/A", "N/A")


def portfolio_fit(held: list[str], watched: list[str], results: dict[str, str], max_sector_pct: float) -> str:
    """Diversification score (1-5) for every watchlist name, by fixed rule, as a table for the screener.

    Sectors come from Yahoo for holdings and candidates alike, so both use one classification
    (portfolio.csv labels can differ). Holding weights come from portfolio_analytics.
    5 = sector not held; 4 = held, under half the limit; 3 = held, room under the limit;
    2 = sector at Warn (over 80% of the limit); 1 = sector over the limit.
    Same industry as a holding caps the score at 2 (it duplicates an existing exposure).
    """
    import guardrails  # table helpers; already loaded, since guardrails calls build()
    FIT.clear()
    FIT_SECTOR.clear()
    weights = {}
    for r in guardrails._table_with(results.get("Portfolio analytics", ""), "symbol", "weight") or []:
        weights[guardrails._col(r, "symbol").upper()] = guardrails._num(guardrails._col(r, "weight")) or 0.0
    sector_w: dict[str, float] = {}
    industry_of: dict[str, list[str]] = {}
    for s in held:
        sec, ind = _sector_industry(results.get(f"Fundamentals {s}", ""))
        sector_w[sec] = sector_w.get(sec, 0.0) + weights.get(s, 0.0)
        industry_of.setdefault(ind, []).append(s)
    lim = max_sector_pct
    lines = [f"## Portfolio fit: Diversification score for every watchlist name ({len(watched)} names)",
             f"Computed at run start. Sectors from Yahoo for holdings and candidates; sector limit {lim:g}%. "
             "Copy Sector and Diversification into your table exactly as given.", "",
             "| Symbol | Sector | Industry | Portfolio weight in sector | Same industry as | Diversification |",
             "|---|---|---|---|---|---|"]
    for s in watched:
        sec, ind = _sector_industry(results.get(f"Fundamentals {s}", ""))
        w = sector_w.get(sec, 0.0)
        if sec == "N/A":
            score = 3  # unknown sector: neutral
        elif w <= 0:
            score = 5
        elif w > lim:
            score = 1
        elif w > 0.8 * lim:
            score = 2
        elif w < 0.5 * lim:
            score = 4
        else:
            score = 3
        same = industry_of.get(ind, []) if ind != "N/A" else []
        if same:
            score = min(score, 2)
        FIT[s] = score
        FIT_SECTOR[s] = sec
        lines.append(f"| {s} | {sec} | {ind} | {w:.1f}% | {', '.join(same) or '-'} | {score} |")
    return "\n".join(lines)


def _kv(md: str) -> dict[str, str]:
    """Extract '| Key | Value |' pairs from a vertical tool output table."""
    out = {}
    for line in (md or "").splitlines():
        if line.startswith("|") and "---" not in line:
            parts = [c.strip() for c in line.strip("|").split("|")]
            if len(parts) == 2 and parts[0].lower() != "metric":
                out[parts[0]] = parts[1]
    return out


def compact_prices_table(symbols: list[str], results: dict[str, str], prefix: str = "Prices",
                         title: str = "Technical indicators (all symbols)") -> str:
    """Collapse per-symbol vertical price_indicators tables into ONE compact horizontal table.

    Cuts ~45K chars (~11.3K tokens) for 60 symbols down to ~10K chars (~2.5K tokens)
    without dropping any indicator needed by technical_analyst or market_context.
    Also records factual columns in PRICE_FACTS (for prefix='Prices') so guardrails can
    merge them into technical_analysis_task's compact output.
    """
    if prefix == "Prices":
        PRICE_FACTS.clear()
    asof = ""
    for s in symbols:
        m = re.search(r"Data as of (\d{4}-\d{2}-\d{2})", results.get(f"{prefix} {s}", ""))
        if m:
            asof = f" (close as of {m.group(1)}; Yahoo Finance)"
            break
    lines = [
        f"## {title}{asof}",
        "| Sym | Close | Trend D/W | SMA 20/50/200 | vs 20/50/200 | RSI | MACD | ATR | 20d S/R | 60d S/R | Vol 20/50 | Ret 1m/3m/6m/12m | RS SPY | RS Sector |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for s in symbols:
        raw = results.get(f"{prefix} {s}", "")
        if not raw or raw.startswith("ERROR"):
            err = (raw.splitlines()[0][:70] if raw else "N/A (missing)")
            if prefix == "Prices":
                PRICE_FACTS[s] = {"trend": "N/A", "rsi": "N/A", "vs_ma": "N/A", "rs": "N/A",
                                  "support": "N/A", "resistance": "N/A"}
            lines.append(f"| {s} | {err} | - | - | - | - | - | - | - | - | - | - | - | - |")
            continue
        kv = _kv(raw)
        close = kv.get("Last close", "N/A").split(" on ")[0]
        td = kv.get("Daily trend (price vs 50/200 SMA)", "?")
        tw = kv.get("Weekly trend (10/30-week)", "?")
        macd = kv.get("MACD / signal / histogram", "N/A")
        m_cross = "bull" if "bullish" in macd else "bear" if "bearish" in macd else ""
        macd_short = macd.split(" / ")[0] + (f" ({m_cross})" if m_cross else "")
        atr = kv.get("ATR(14)", "N/A").replace(" of price", "")
        rs_spy = kv.get("Relative strength vs SPY", "N/A")
        rs_sec = "-"
        sec_short = ""
        for k, v in kv.items():
            if k.startswith("Relative strength vs ") and k != "Relative strength vs SPY":
                etf = k.replace("Relative strength vs ", "")
                rs_sec = f"{etf}: {v}"
                m1 = re.search(r"1m\s*([+-]?[\d.]+%|N/A)", v)
                sec_short = f"; {etf} {m1.group(1)}" if m1 else ""
                break
        vs_parts = kv.get("Price vs SMA 20 / 50 / 200", "N/A").split(" / ")
        vs_50_200 = f"{vs_parts[1]} / {vs_parts[2]}" if len(vs_parts) >= 3 else kv.get("Price vs SMA 20 / 50 / 200", "N/A")
        sr20 = kv.get("Support / resistance (20d)", "N/A / N/A").split(" / ")
        sr60 = kv.get("Support / resistance (60d)", "N/A / N/A").split(" / ")
        sup = f"{sr20[0]} / {sr60[0]}" if len(sr20) >= 2 and len(sr60) >= 2 else "N/A"
        res = f"{sr20[1]} / {sr60[1]}" if len(sr20) >= 2 and len(sr60) >= 2 else "N/A"
        spy_1m = re.search(r"1m\s*([+-]?[\d.]+%|N/A)", rs_spy)
        spy_3m = re.search(r"3m\s*([+-]?[\d.]+%|N/A)", rs_spy)
        rs_compact = (f"{spy_1m.group(1)} / {spy_3m.group(1)}{sec_short}"
                      if spy_1m and spy_3m else rs_spy)
        if prefix == "Prices":
            PRICE_FACTS[s] = {
                "trend": f"{td.capitalize()}/{tw.capitalize()}",
                "rsi": kv.get("RSI(14)", "N/A"),
                "vs_ma": vs_50_200,
                "rs": rs_compact,
                "support": sup,
                "resistance": res,
            }
        lines.append(
            f"| {s} | {close} | {td}/{tw} | {kv.get('SMA 20 / 50 / 200', 'N/A')} | "
            f"{kv.get('Price vs SMA 20 / 50 / 200', 'N/A')} | {kv.get('RSI(14)', 'N/A')} | {macd_short} | "
            f"{atr} | {kv.get('Support / resistance (20d)', 'N/A')} | {kv.get('Support / resistance (60d)', 'N/A')} | "
            f"{kv.get('Volume 20d vs 50d avg', 'N/A')} | {kv.get('Return 1m / 3m / 6m / 12m', 'N/A')} | "
            f"{rs_spy} | {rs_sec} |"
        )
    return "\n".join(lines)


def _extract_subtable(md: str, heading: str) -> list[list[str]]:
    """Return data rows (list of cell lists) for the markdown table immediately under `heading`."""
    idx = md.find(heading)
    if idx == -1:
        return []
    rows = []
    in_table = False
    for line in md[idx:].splitlines()[1:]:
        s = line.strip()
        if not s:
            if in_table:
                break
            continue
        if s.startswith("|"):
            if "---" in s:
                in_table = True
                continue
            if in_table:
                rows.append([c.strip() for c in s.strip("|").split("|")])
        elif in_table:
            break
    return rows


def _pct_float(s: str) -> float | None:
    m = re.search(r"([+-]?\d+(?:\.\d+)?)\s*%", s or "")
    return float(m.group(1)) if m else None


def compact_watchlist_table(watched: list[str], results: dict[str, str]) -> str:
    """Collapse 48 multi-table watchlist fundamentals (~97K chars) into ONE screening table (~13K chars).

    Pre-computes 4y revenue/margin trends, 90-day EPS estimate revision %, and automatic
    deterioration flags ('rev down', 'est cut', 'margin down') so watchlist_screener never
    confuses a 'Cheap for a reason' stock with an undervalued bargain.
    """
    lines = [
        f"## Watchlist fundamentals screening summary ({len(watched)} names; Yahoo Finance)",
        "Compact screening view of all watchlist names. Flags highlight falling revenue, shrinking operating margin, "
        "or cut EPS estimates (potential 'Cheap for a reason').",
        "",
        "| Sym | Price / MCap | P/E trl/fwd | EV/EBITDA / PEG | FCF% | Grwth Rev/EPS | Margins G/O | NetDebt | ROE | 4y Rev/OpM trend | Fwd EPS grwth (0y/+1y) | EPS rev 90d (0y/+1y) | Target | Flags |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for s in watched:
        raw = results.get(f"Fundamentals {s}", "")
        if not raw or raw.startswith("ERROR"):
            err = (raw.splitlines()[0][:65] if raw else "N/A (missing)")
            lines.append(f"| {s} | {err} | - | - | - | - | - | - | - | - | - | - | - | ERROR |")
            continue
        if "SEC EDGAR" in raw[:200]:
            lines.append(f"| {s} | SEC EDGAR backup (see snapshot) | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | backup |")
            continue
        kv = _kv(raw)
        pm = " / ".join(kv.get("Price / market cap / EV", "N/A").split(" / ")[:2])
        pe = kv.get("P/E trailing / forward", "N/A")
        mult = kv.get("PEG / EV-EBITDA / P-S / P-B", "N/A").split(" / ")
        ev_peg = f"{mult[1] if len(mult) > 1 else 'N/A'} / {mult[0] if mult else 'N/A'}"
        fcf_parts = kv.get("FCF (TTM) / FCF yield", "N/A").split(" / ")
        fcf_y = fcf_parts[1] if len(fcf_parts) > 1 else "N/A"
        gr = kv.get("Revenue growth (YoY qtr) / earnings growth", "N/A")
        mgn = " / ".join(kv.get("Gross / operating / net margin", "N/A").split(" / ")[:2])
        nd_parts = kv.get("Cash / debt / net debt", "N/A").split(" / ")
        net_debt = nd_parts[2] if len(nd_parts) > 2 else "N/A"
        roe = kv.get("ROE / ROA", "N/A").split(" / ")[0]
        tgt_m = re.search(r"implies\s*([+-]?[\d.]+%|N/A)", kv.get("Analyst target mean / low / high", ""))
        tgt = tgt_m.group(1) if tgt_m else "N/A"

        # Annual trend (newest first -> show latest rev growth & op margin vs oldest)
        ann = _extract_subtable(raw, "### Annual history")
        flags = []
        if ann:
            lat_rg = ann[0][2] if len(ann[0]) > 2 else "N/A"
            lat_om = ann[0][3] if len(ann[0]) > 3 else "N/A"
            old_om = ann[-1][3] if len(ann) > 1 and len(ann[-1]) > 3 else None
            ann_str = f"rev {lat_rg}, opM {old_om}→{lat_om}" if old_om else f"rev {lat_rg}, opM {lat_om}"
            rg_v = _pct_float(lat_rg)
            if rg_v is not None and rg_v < 0:
                flags.append("rev down")
            om_new, om_old = _pct_float(lat_om), _pct_float(old_om or "")
            if om_new is not None and om_old is not None and om_new < om_old - 2.0:
                flags.append("margin down")
        else:
            ann_str = "N/A"

        # Quarterly YoY rev growth check too
        q_rg = _pct_float(gr.split(" / ")[0])
        if q_rg is not None and q_rg < 0 and "rev down" not in flags:
            flags.append("qtr rev down")

        # Forward EPS growth (0y / +1y)
        eps_rows = {r[0]: r for r in _extract_subtable(raw, "**EPS estimates**") if r}
        g0 = eps_rows["0y"][-1] if "0y" in eps_rows else "N/A"
        g1 = eps_rows["+1y"][-1] if "+1y" in eps_rows else "N/A"
        fwd_gr = f"{g0} / {g1}"
        if (_pct_float(g0) or 0) < 0:
            flags.append("0y EPS down")

        # 90d EPS revisions (supports both new compact table with 90d chg col and legacy 5-col table)
        tr_rows = {r[0]: r for r in _extract_subtable(raw, "**EPS estimate trend (revisions)**") if r}
        def _rev90(per: str) -> tuple[str, float | None]:
            r = tr_rows.get(per)
            if not r:
                return "N/A", None
            if len(r) >= 6 and "%" in r[5]:
                return r[5], _pct_float(r[5])
            # Legacy format: Period | current | 7d | 30d | 60d | 90d
            try:
                cur, d90 = float(r[1].replace(",", "")), float(r[-1].replace(",", ""))
                if abs(d90) > 1e-9:
                    pct = (cur / d90 - 1) * 100
                    return f"{pct:+.1f}%", pct
            except (ValueError, IndexError):
                pass
            return "N/A", None

        r0_s, r0_v = _rev90("0y")
        r1_s, r1_v = _rev90("+1y")
        rev_str = f"{r0_s} / {r1_s}"
        if (r0_v is not None and r0_v < -2.0) or (r1_v is not None and r1_v < -2.0):
            flags.append("est cut")

        lines.append(
            f"| {s} | {pm} | {pe} | {ev_peg} | {fcf_y} | {gr} | {mgn} | {net_debt} | {roe} | "
            f"{ann_str} | {fwd_gr} | {rev_str} | {tgt} | {', '.join(flags) or '-'} |"
        )
    return "\n".join(lines)


def _safe_fit(held, watched, results, max_sector_pct) -> str:
    try:
        return portfolio_fit(held, watched, results, max_sector_pct)
    except Exception as e:  # noqa: BLE001 - the screener can still score fit itself
        log.warning("Portfolio fit table failed: %s", e)
        FIT.clear()
        FIT_SECTOR.clear()
        return f"Portfolio fit table: N/A (failed: {e}). Score Diversification yourself from the portfolio sector weights."


def build(holdings: list[dict], watchlist: list[dict], risk_profile: dict, inputs: dict) -> dict:
    """Fetch everything and return {placeholder name: text} for the task descriptions."""
    started = time.time()
    held = [r["symbol"].upper() for r in holdings]
    watched = [r["symbol"].upper() for r in watchlist if r["symbol"].upper() not in held]
    everyone = held + watched

    events, prices, funds, portfolio = (_tool("events_calendar"), _tool("price_indicators"),
                                        _tool("fundamentals"), _tool("portfolio_analytics"))
    sectors = ", ".join(f"{r['symbol'].upper()}:{r['sector']}" for r in holdings if r.get("sector"))
    pos = ", ".join(f"{r['symbol'].upper()}:{r['shares']}" for r in holdings)

    # One batched 2y OHLCV download for every ticker used by price_indicators, market_internals,
    # portfolio_analytics and events_calendar (eliminates ~150+ redundant Yahoo requests).
    import market_data as _md
    import market_internals
    all_price_tickers = (list(BENCHMARKS) + list(market_internals.BREADTH)
                         + list(market_internals.CREDIT) + list(market_internals.MACRO) + everyone)
    _md.prefetch_ohlcv(all_price_tickers, period="2y")

    jobs: dict[str, callable] = {
        "Events calendar": lambda: events._run(symbols=",".join(everyone),
                                              days_ahead=int(inputs.get("events_days") or 14)),
        "Portfolio analytics": lambda: portfolio._run(
            holdings=pos, cash=float(inputs.get("cash") or 0), sectors=sectors or None,
            max_position_pct=float(risk_profile.get("max_position_pct", 10)),
            max_sector_pct=float(risk_profile.get("max_sector_pct", 30)),
            min_cash_pct=float(risk_profile.get("min_cash_pct", 5))),
        # Pre-fetch 7-day Finnhub/Yahoo headlines compactly (no long redirect URLs;
        # 2 per holding, 1 per watchlist name -> cuts data_market by ~15-20 KB).
        "News holdings": lambda: _md.recent_news_table(held, days=7, max_per_symbol=2, include_urls=False),
        "News watchlist": lambda: _md.recent_news_table(watched, days=7, max_per_symbol=1, include_urls=False),
    }
    for s in ("SPY", "QQQ", "IWM"):
        jobs[f"Benchmark {s}"] = (lambda s=s: prices._run(symbol=s))
    # Breadth, credit spreads, macro (VIX/10Y/DXY) and relative leadership (market_internals.py).
    jobs["Market internals"] = lambda: market_internals.build(held, watched)
    # How past plans and watchlist scores turned out (track_record.py; also updates the ledger).
    import track_record
    jobs["Track record"] = lambda: track_record.build(datetime.now().strftime("%Y-%m-%d"))
    for s in everyone:
        # Holdings also get returns on capital, capital allocation and debt/dividend safety.
        jobs[f"Fundamentals {s}"] = (lambda s=s: funds._run(symbol=s, capital=s in held))

    workers = max(1, int(os.getenv("SNAPSHOT_WORKERS", "3")))
    results: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {name: pool.submit(fn) for name, fn in jobs.items()}
        for name, fut in futures.items():
            try:
                results[name] = fut.result()
            except Exception as e:  # tools catch their own errors; this is a last resort
                results[name] = f"ERROR fetching {name}: {e}. Report figures as N/A (unavailable)."
    # Compute price_indicators AFTER fundamentals so every symbol gets its Yahoo sector ETF
    # for RS vs sector ETF (using the already-prefetched OHLCV cache — zero extra Yahoo calls).
    for s in everyone:
        sec, _ = _sector_industry(results.get(f"Fundamentals {s}", ""))
        sec_etf = sector_etf_for(sec)
        try:
            results[f"Prices {s}"] = prices._run(symbol=s, sector_etf=sec_etf)
        except Exception as e:
            results[f"Prices {s}"] = f"ERROR fetching Prices {s}: {e}. Report figures as N/A (unavailable)."
    track = results.pop("Track record")
    if isinstance(track, str):  # the job failed: give both inputs the error
        track = {"data_track_record": track, "data_track_record_scores": track}
    results["Track record"] = track["data_track_record"]

    secs = time.time() - started
    status_rows = [(name, _status(out)) for name, out in results.items()]
    non_ok = [(n, st) for n, st in status_rows if st != "OK"]
    failed = [n for n, st in status_rows if not st.startswith("OK")]
    for n in failed:
        log.warning("Data snapshot: %s -> %s", n, dict(status_rows)[n])

    # Only list non-OK rows in data_status (previously emitted ~130 OK rows, ~800 tokens,
    # pasted into both risk_assessment_task and portfolio_action_plan_task).
    status_lines = [
        f"Data snapshot fetched at {datetime.now():%H:%M} in {secs:.0f}s: "
        f"{len(results) - len(failed)} of {len(results)} items OK."
        + (f" Problems: {', '.join(failed)}." if failed else " All items OK.")
    ]
    if non_ok:
        status_lines += ["", "| Data | Result |", "|---|---|"] + [f"| {n} | {st} |" for n, st in non_ok]
    status = "\n".join(status_lines)

    def join(names: list[str]) -> str:
        return "\n\n".join(results[n] for n in names) or "None."

    # Compact horizontal tables cut prompt tokens by ~70-85% for benchmarks, prices, and watchlist.
    # SPY/QQQ/IWM get the compact benchmark table; the 11 sector ETFs are already in Market internals.
    core_benchmarks = compact_prices_table(["SPY", "QQQ", "IWM"], results, prefix="Benchmark",
                                           title="Broad index benchmarks (SPY, QQQ, IWM)")
    compact_prices = compact_prices_table(everyone, results, prefix="Prices",
                                          title=f"Technical indicators ({len(everyone)} holdings & watchlist)")
    compact_watch = compact_watchlist_table(watched, results)

    out = {
        "data_events": results["Events calendar"],
        "data_market": "\n\n".join([core_benchmarks, results["Market internals"],
                                    results["News holdings"], results["News watchlist"]]),
        "data_prices": compact_prices,
        "data_fundamentals_holdings": join([f"Fundamentals {s}" for s in held] + ["News holdings"]),
        "data_fundamentals_watchlist": (
            _safe_fit(held, watched, results, float(risk_profile.get("max_sector_pct", 30)))
            + "\n\n" + compact_watch),
        "data_portfolio": results["Portfolio analytics"],
        "data_track_record": track["data_track_record"],
        "data_track_record_scores": track["data_track_record_scores"],
        "data_status": status,
    }

    # Keep the raw data with the reports (observability copies it into the run folder).
    try:
        folder = ROOT / "output"
        folder.mkdir(exist_ok=True)
        titles = {"data_status": "Status", "data_events": "Events calendar", "data_market": "Benchmarks",
                  "data_prices": "Prices and indicators", "data_fundamentals_holdings": "Fundamentals: holdings",
                  "data_fundamentals_watchlist": "Fundamentals: watchlist", "data_portfolio": "Portfolio analytics",
                  "data_track_record": "Track record: action plans", "data_track_record_scores": "Track record: watchlist scores"}
        body = "\n\n".join(f"# {titles[k]}\n\n{out[k]}" for k in titles)
        (folder / f"{inputs.get('file_date', 'snapshot')}_00_data_snapshot.md").write_text(
            f"<!-- Raw data fetched at run start by data_snapshot.py; every task received the relevant part. -->\n\n{body}\n")
    except Exception as e:
        log.warning("Could not save the data snapshot file: %s", e)
    return out
