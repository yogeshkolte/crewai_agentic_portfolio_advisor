"""Deterministic formatter for Portfolio Action Plan reports.

Normalizes `*_07_action_plan.md` into a consistent, high-scannability Gemini-style layout
regardless of which LLM (Gemini, DeepSeek, OpenAI, Anthropic) generated the draft:

  1. Preserves any `> **DEGRADED REPORT**` banner at line 1.
  2. Adds an **At a Glance — Don't Miss** executive callout box summarizing active trades,
     watchlist removals, risk/limit breaches, immediate catalysts, data warnings, and next review.
  3. Standardizes numbered headings (`## 1. Executive Summary` .. `## 10. Data Gaps`) with `---`
     section dividers and consistent table headers & numeric alignment.
  4. Styles tracked ticker symbols and ISO dates as code pills (`` `GOOGL` ``, `` `2026-12-09` ``),
     adds color-coded action/verdict badges (safe for `track_record.py` parsing), converts
     bulleted Upcoming Events into a scannable 3-column table, and renders the Pre-Trade
     Checklist as interactive Markdown checkboxes (`- [ ]`).
  5. Idempotent: formatting an already-formatted report returns the exact same text.

Wired automatically into `guardrails.check_action_plan` for every future crew run, and usable
directly from the CLI on any existing report (with optional standalone HTML export):

    uv run python report_formatter.py                         # preview latest report on stdout
    uv run python report_formatter.py -i                      # format latest report in place
    uv run python report_formatter.py path/to/plan.md -i      # format a specific report in place
    uv run python report_formatter.py path/to/plan.md --html  # also write a standalone .html view
    uv run python report_formatter.py --all -i                # format all output/*_07_action_plan.md
"""
from __future__ import annotations

import argparse
import csv
from datetime import date
import html
import re
import sys
import webbrowser
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "output"
DISCLAIMER = "This is research output, not investment advice. Verify before trading."
DEGRADED_MARKER = "DEGRADED REPORT"
AT_A_GLANCE_HEADER = "> ### ⚡ At a Glance — Don't Miss"

# Benchmarks / market symbols that are safe to pill in prose (never single-letter words like "Q").
_BASE_PROSE_TICKERS = {
    "SPY", "QQQ", "IWM", "RSP", "MAGS",
    "XLK", "XLV", "XLI", "XLC", "XLY", "XLP", "XLF", "XLB", "XLU", "XLE", "XLRE",
    "HYG", "IEF",
}
# Common financial / English abbreviations that must never be pill-wrapped in prose even if they
# happen to collide with a short ticker.
_NON_TICKER_WORDS = {
    "A", "I", "Q", "M", "H", "L", "S", "V", "C", "D", "N", "P", "R", "T", "X", "Y",
    "AI", "AM", "PM", "ET", "US", "UK", "EU", "OK", "NO", "OR", "IN", "ON", "AT", "TO", "OF", "BY",
    "BE", "NOW", "ALL", "ADD", "BUY", "NEW", "MAX", "MIN", "NET", "ARM", "LOW",
    "PE", "PB", "PS", "EV", "RO", "NA", "IR", "QT", "QE",
    "EPS", "FCF", "DMA", "SMA", "EMA", "RSI", "ATR", "PEG", "ROE", "ROA", "SBC", "TTM", "YOY",
    "QOQ", "AMC", "BMO", "CPI", "PPI", "GDP", "NFP", "PCE", "FOMC", "FED", "BLS", "BEA", "SEC",
    "VIX", "OAS", "DXY", "USD", "TTM", "ROIC", "EBITDA", "CAPEX", "OPEX", "MACD", "GAAP", "YTD",
    "HIGH", "FAIR", "RICH", "HOLD", "TRIM", "EXIT", "SELL", "KEEP", "WARN", "RISK", "CASH", "DEBT",
    "CORE", "BULL", "BEAR", "NEXT", "LAST", "OPEN", "FULL", "NONE", "DATA", "PLAN", "TECH", "RATE",
}
# Multi-letter portfolio/watchlist tickers that collide with common English words (e.g. ARM, NET,
# BE, NOW, PM, MO, ALL, Q). We still pill them in Symbol columns and when explicitly uppercase in
# clearly ticker contexts, but exclude them from broad prose pilling unless uppercase-only safe.
_AMBIGUOUS_ENGLISH_TICKERS = {"Q", "BE", "NOW", "PM", "MO", "ARM", "NET", "ALL", "LOW", "ON", "SO", "IT", "A"}

_SEP_RE = re.compile(r"^\|?[\s:\-|\u2014]+$")
_ISO_DATE_RE = re.compile(r"\b(20\d{2}-\d{2}-\d{2})\b")
_LEADING_BADGE_RE = re.compile(r"^(?:[🔴🟠🟢⚪❌⚠️⚡📅]+\s*)+")
_SECTION_NUM_RE = re.compile(r"^\s*\d+\.\s*")
_CODE_SPAN_RE = re.compile(r"(`[^`]*`)")

# Canonical section registry: (number, canonical_title, matching_patterns)
_CANONICAL_SECTIONS: list[tuple[int, str, tuple[str, ...]]] = [
    (1, "Executive Summary", (r"executive\s+summary", r"^summary$")),
    (2, "Top Actions", (r"top\s*\d*\s*actions", r"priority\s+actions", r"recommended\s+actions")),
    (3, "Holdings Table", (r"^holdings\b", r"portfolio\s+holdings")),
    (4, "Watchlist Table", (r"^watchlist\b",)),
    (5, "Covered Call Actions", (r"covered\s+call",)),
    (6, "Upcoming Events", (r"upcoming\s+events", r"events\s+calendar", r"^events\b")),
    (7, "Risks and Conflicts Resolved", (r"risks?\s*(?:and|&)\s*conflicts?", r"conflicts?\s*resolved")),
    (8, "Pre-Trade Checklist", (r"pre[- ]?trade\s+checklist", r"^checklist$")),
    (9, "Next Review & Early-Review Triggers", (r"next\s+review", r"date\s+to\s+next\s+review")),
    (10, "Data Gaps", (r"data\s+gaps?",)),
]


def _load_tracked_tickers() -> set[str]:
    tickers = set(_BASE_PROSE_TICKERS)
    for rel in ("data/portfolio.csv", "data/watchlist.csv"):
        p = ROOT / rel
        if not p.exists():
            continue
        try:
            with p.open(newline="") as f:
                for row in csv.DictReader(f):
                    sym = (row.get("symbol") or "").strip().upper()
                    if sym and re.fullmatch(r"[A-Z0-9][A-Z0-9.\-]{0,9}", sym):
                        tickers.add(sym)
        except Exception:  # noqa: BLE001
            continue
    return tickers


def _strip_md(text: str) -> str:
    s = _LEADING_BADGE_RE.sub("", text.strip())
    s = re.sub(r"[*_`]", "", s)
    return s.strip()


def _cells(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def _is_table_sep(line: str) -> bool:
    s = line.strip()
    return "|" in s and "-" in s and bool(_SEP_RE.match(s))


def _parse_first_table(text: str) -> tuple[list[str], list[dict[str, str]], int, int]:
    """Return (raw_headers, row_dicts_by_lower_header, start_line_idx, end_line_idx) or empty."""
    lines = text.splitlines()
    for i in range(len(lines) - 1):
        if "|" in lines[i] and _is_table_sep(lines[i + 1]):
            raw_headers = _cells(lines[i])
            keys = [_strip_md(h).lower() for h in raw_headers]
            rows: list[dict[str, str]] = []
            j = i + 2
            while j < len(lines) and "|" in lines[j] and lines[j].strip():
                vals = _cells(lines[j])
                # Pad or merge overflow cells cleanly.
                if len(vals) < len(keys):
                    vals += [""] * (len(keys) - len(vals))
                elif len(vals) > len(keys) and keys:
                    vals = vals[: len(keys) - 1] + [" | ".join(vals[len(keys) - 1 :])]
                rows.append(dict(zip(keys, vals)))
                j += 1
            return raw_headers, rows, i, j
    return [], [], -1, -1


def _col(row: dict[str, str], names: str) -> str:
    alts = [a.strip().lower() for a in names.split("/")]
    for a in alts:
        for k, v in row.items():
            if k == a or a in k:
                return v.strip()
    return ""


def _clean_symbol(cell: str) -> str:
    raw = _strip_md(cell).upper()
    m = re.search(r"[A-Z0-9^][A-Z0-9.\-=^]*", raw)
    return m.group(0) if m else ""


def _pill_symbol(sym: str) -> str:
    clean = _clean_symbol(sym)
    return f"`{clean}`" if clean else sym.strip()


def _apply_pills(text: str, prose_tickers: set[str]) -> str:
    """Wrap ISO dates (`YYYY-MM-DD`) and unambiguous tracked tickers in backtick code pills.

    Never touches content already inside backticks or Markdown link URLs.
    """
    if not text:
        return text
    # Build regex for unambiguous multi-char tracked tickers (case-sensitive uppercase only).
    safe = sorted(t for t in prose_tickers if len(t) >= 2 and t not in _NON_TICKER_WORDS and t not in _AMBIGUOUS_ENGLISH_TICKERS)
    ticker_re = re.compile(r"(?<![A-Za-z0-9_`$.])(" + "|".join(re.escape(t) for t in safe) + r")(?![A-Za-z0-9_`])") if safe else None

    def _transform_plain(chunk: str) -> str:
        # Don't mangle markdown links [label](url) or bare https:// URLs.
        parts = re.split(r"(\[[^\]]+\]\([^)]+\)|https?://\S+)", chunk)
        out = []
        for idx, p in enumerate(parts):
            if idx % 2 == 1:
                out.append(p)
                continue
            p = _ISO_DATE_RE.sub(r"`\1`", p)
            if ticker_re is not None:
                p = ticker_re.sub(r"`\1`", p)
            out.append(p)
        return "".join(out)

    # Split by existing `...` code spans so we never double-wrap.
    segments = _CODE_SPAN_RE.split(text)
    for idx in range(0, len(segments), 2):
        segments[idx] = _transform_plain(segments[idx])
    return "".join(segments)


def _style_action_cell(raw_action: str) -> str:
    clean = _strip_md(raw_action)
    low = clean.lower()
    if "exit" in low or "sell all" in low:
        return f"🔴 **{clean}**"
    if "trim" in low or "reduce" in low or "sell" in low:
        return f"🟠 **{clean}**"
    if "buy" in low or "add" in low:
        return f"🟢 **{clean}**"
    if "remove" in low:
        return f"❌ **{clean}**"
    if "hold" in low:
        return f"⚪ **{clean}**"
    return f"**{clean}**" if clean else "—"


def _style_conviction_cell(raw_conv: str) -> str:
    # CRITICAL: track_record._parse_plan strips [*_`] then takes [:1].upper().
    # Never place an emoji or prefix before H/M/L!
    clean = _strip_md(raw_conv).upper()
    if not clean:
        return "—"
    letter = clean[0]
    if letter in ("H", "M", "L"):
        rest = clean[1:].strip()
        return f"**{letter}**" + (f" {rest}" if rest else "")
    return f"**{clean}**"


def _style_decision_cell(raw_decision: str, prose_tickers: set[str]) -> str:
    """Highlight the leading decision verb in the Holdings table cleanly and idempotently."""
    s = _LEADING_BADGE_RE.sub("", raw_decision.strip())
    # Match optional ** around the leading verb (\b must precede the closing \*{0,2}).
    m = re.match(r"^\*{0,2}(Exit|Trim|Add|Buy(?:\s+at\s+level|\s+now)?|Hold|Remove)\b\*{0,2}(.*)$", s, re.I)
    if m:
        verb = m.group(1)
        rest = _apply_pills(m.group(2), prose_tickers)
        badge = _style_action_cell(verb)
        return f"{badge}{rest}"
    return _apply_pills(s, prose_tickers)


def _style_verdict_cell(raw_verdict: str) -> str:
    clean = _strip_md(raw_verdict)
    low = clean.lower()
    if "buy" in low:
        return f"🟢 **{clean}**"
    if "remove" in low:
        return f"❌ **{clean}**"
    if "watch" in low:
        return f"⚪ {clean}"
    return f"**{clean}**" if clean else "—"


def _verdict_sort_key(raw_verdict: str) -> int:
    low = _strip_md(raw_verdict).lower()
    if "buy now" in low:
        return 0
    if "buy" in low:
        return 1
    if "remove" in low:
        return 2
    return 3


def _classify_section(heading_text: str) -> tuple[Optional[int], str, str]:
    """Map an arbitrary LLM `## ...` heading to (canonical_num, canonical_title, suffix_note)."""
    stripped = _SECTION_NUM_RE.sub("", heading_text.strip())
    # Preserve informative parenthetical suffix on Top Actions or Upcoming Events.
    suffix = ""
    base = stripped
    m = re.search(r"\s*(\([^)]+\))\s*$", stripped)
    if m:
        suffix = m.group(1)
        base = stripped[: m.start()].strip()

    low = base.lower()
    for num, canon, patterns in _CANONICAL_SECTIONS:
        if any(re.search(pat, low) for pat in patterns):
            keep_suffix = suffix if num in (2, 6) else ""
            return num, canon, keep_suffix
    return None, stripped, ""


def _split_sections(body: str) -> tuple[str, list[tuple[str, str]]]:
    """Split body into (preamble_before_first_h2, [(h2_heading_text, section_body), ...])."""
    lines = body.splitlines()
    preamble: list[str] = []
    sections: list[tuple[str, list[str]]] = []
    current_head: Optional[str] = None
    current_lines: list[str] = []

    for line in lines:
        if re.match(r"^##\s+", line):
            if current_head is not None:
                sections.append((current_head, current_lines))
            current_head = re.sub(r"^##\s+", "", line).strip()
            current_lines = []
        else:
            if current_head is None:
                preamble.append(line)
            else:
                current_lines.append(line)
    if current_head is not None:
        sections.append((current_head, current_lines))

    return "\n".join(preamble), [(h, "\n".join(ls)) for h, ls in sections]


def _extract_title_and_date(preamble: str, fallback_date: Optional[str]) -> tuple[str, Optional[str]]:
    date_str = fallback_date
    for line in preamble.splitlines():
        m = _ISO_DATE_RE.search(line)
        if m:
            date_str = m.group(1)
            break
    title = f"# Portfolio Action Plan — {date_str}" if date_str else "# Portfolio Action Plan"
    return title, date_str


def _strip_existing_at_a_glance(preamble: str) -> str:
    """Remove any previously generated At-a-Glance blockquote so formatting is idempotent."""
    lines = preamble.splitlines()
    out: list[str] = []
    skipping = False
    for line in lines:
        if line.strip().startswith("> ### ⚡ At a Glance") or line.strip().startswith("> **⚡ At a Glance"):
            skipping = True
            continue
        if skipping:
            if line.strip().startswith(">"):
                continue
            skipping = False
            if not line.strip():
                continue
        out.append(line)
    return "\n".join(out)


def _strip_trailing_hr_and_disclaimer(text: str) -> tuple[str, bool]:
    """Remove standalone trailing `---` lines and the disclaimer so we place one clean footer."""
    has_disclaimer = DISCLAIMER.lower() in text.lower()
    lines = text.splitlines()
    out: list[str] = []
    for line in lines:
        if DISCLAIMER.lower() in line.lower():
            continue
        out.append(line)
    while out and out[-1].strip() in ("", "---", "***"):
        out.pop()
    return "\n".join(out), has_disclaimer


def _clean_section_edges(text: str) -> str:
    lines = text.splitlines()
    while lines and lines[0].strip() in ("", "---", "***"):
        lines.pop(0)
    while lines and lines[-1].strip() in ("", "---", "***"):
        lines.pop()
    return "\n".join(lines)


def _format_top_actions_section(body: str, prose_tickers: set[str]) -> tuple[str, list[dict[str, str]]]:
    _, rows, start, end = _parse_first_table(body)
    if not rows:
        return _apply_pills(_clean_section_edges(body), prose_tickers), []

    lines = body.splitlines()
    before = _clean_section_edges("\n".join(lines[:start]))
    after = _clean_section_edges("\n".join(lines[end:]))

    table_lines = [
        "| Priority | Symbol | Action | Size | Price/Level | Stop | Rationale | Conviction |",
        "|---:|---|---|---|---|---|---|---|",
    ]
    parsed_actions: list[dict[str, str]] = []
    for idx, r in enumerate(rows, 1):
        prio = _strip_md(_col(r, "priority")) or str(idx)
        sym = _clean_symbol(_col(r, "symbol/ticker"))
        act_raw = _strip_md(_col(r, "action"))
        size = _apply_pills(_col(r, "size") or "—", prose_tickers)
        level = _apply_pills(_col(r, "price/level") or "—", prose_tickers)
        stop = _apply_pills(_col(r, "stop") or "—", prose_tickers)
        rationale = _apply_pills(_col(r, "rationale/reason") or "", prose_tickers)
        conv = _style_conviction_cell(_col(r, "conviction"))
        if not sym and not act_raw:
            continue
        table_lines.append(
            f"| {prio} | {_pill_symbol(sym)} | {_style_action_cell(act_raw)} | {size} | {level} | {stop} | {rationale} | {conv} |"
        )
        parsed_actions.append({
            "priority": prio,
            "symbol": sym,
            "action": act_raw,
            "size": _strip_md(_col(r, "size")),
            "level": _strip_md(_col(r, "price/level")),
            "stop": _strip_md(_col(r, "stop")),
            "conviction": _strip_md(_col(r, "conviction"))[:1].upper(),
        })

    parts = []
    if before:
        parts.append(_apply_pills(before, prose_tickers))
    parts.append("\n".join(table_lines))
    if after:
        parts.append(_apply_pills(after, prose_tickers))
    return "\n\n".join(parts), parsed_actions


def _format_holdings_section(body: str, prose_tickers: set[str]) -> str:
    _, rows, start, end = _parse_first_table(body)
    if not rows:
        return _apply_pills(_clean_section_edges(body), prose_tickers)

    lines = body.splitlines()
    before = _clean_section_edges("\n".join(lines[:start]))
    after = _clean_section_edges("\n".join(lines[end:]))

    table_lines = [
        "| Symbol | Weight | Thesis | Technical | Decision |",
        "|---|---:|---|---|---|",
    ]
    for r in rows:
        sym = _clean_symbol(_col(r, "symbol/ticker"))
        weight = _col(r, "weight") or "—"
        thesis = _apply_pills(_col(r, "thesis") or "—", prose_tickers)
        tech = _apply_pills(_col(r, "technical") or "—", prose_tickers)
        decision = _style_decision_cell(_col(r, "decision") or "—", prose_tickers)
        if not sym:
            continue
        table_lines.append(f"| {_pill_symbol(sym)} | {weight} | {thesis} | {tech} | {decision} |")

    parts = []
    if before:
        parts.append(_apply_pills(before, prose_tickers))
    parts.append("\n".join(table_lines))
    if after:
        parts.append(_apply_pills(after, prose_tickers))
    return "\n\n".join(parts)


def _format_watchlist_section(body: str, prose_tickers: set[str]) -> tuple[str, list[str]]:
    _, rows, start, end = _parse_first_table(body)
    if not rows:
        return _apply_pills(_clean_section_edges(body), prose_tickers), []

    lines = body.splitlines()
    before = _clean_section_edges("\n".join(lines[:start]))
    after = _clean_section_edges("\n".join(lines[end:]))

    indexed_rows = list(enumerate(rows))
    indexed_rows.sort(key=lambda pair: (_verdict_sort_key(_col(pair[1], "verdict")), pair[0]))

    table_lines = [
        "| Symbol | Verdict | Entry Level | Trigger to Act |",
        "|---|---|---|---|",
    ]
    removals: list[str] = []
    for _, r in indexed_rows:
        sym = _clean_symbol(_col(r, "symbol/ticker"))
        verdict_raw = _strip_md(_col(r, "verdict"))
        entry = _apply_pills(_col(r, "entry/level") or "—", prose_tickers)
        trigger = _apply_pills(_col(r, "trigger/action/rationale") or "—", prose_tickers)
        if not sym:
            continue
        if "remove" in verdict_raw.lower():
            removals.append(sym)
        table_lines.append(f"| {_pill_symbol(sym)} | {_style_verdict_cell(verdict_raw)} | {entry} | {trigger} |")

    # Polish the "Keep watching (N names): ..." trailing line cleanly.
    if after:
        polished_after_lines = []
        for ln in after.splitlines():
            m = re.match(r"^\*{0,2}(Keep watching[^:]*):\*{0,2}\s*(.+)$", ln.strip(), re.I)
            if m:
                polished_after_lines.append(f"**{m.group(1).strip()}:** {m.group(2).strip()}")
            else:
                polished_after_lines.append(_apply_pills(ln, prose_tickers))
        after = "\n".join(polished_after_lines)

    parts = []
    if before:
        parts.append(_apply_pills(before, prose_tickers))
    parts.append("\n".join(table_lines))
    if after:
        parts.append(after)
    return "\n\n".join(parts), removals


def _format_events_section(body: str, prose_tickers: set[str]) -> tuple[str, list[tuple[str, str]]]:
    """Normalize Upcoming Events into a crisp 3-column table whether the LLM wrote a table or bullets."""
    cleaned = _clean_section_edges(body)
    raw_headers, rows, start, end = _parse_first_table(cleaned)
    catalysts: list[tuple[str, str]] = []

    if rows:
        lines = cleaned.splitlines()
        before = _clean_section_edges("\n".join(lines[:start]))
        after = _clean_section_edges("\n".join(lines[end:]))
        # Support both 3-col (Date | Event / Symbol | Planned Action) and 4-col (Date | Event | Affected Symbols | Planned Action).
        has_affected = any("affected" in _strip_md(h).lower() for h in raw_headers)
        if has_affected:
            table_lines = [
                "| Date | Event | Affected Symbols | Planned Action |",
                "|---|---|---|---|",
            ]
        else:
            table_lines = [
                "| Date | Event / Symbol | Planned Action |",
                "|---|---|---|",
            ]
        for r in rows:
            date_c = _apply_pills(_strip_md(_col(r, "date")) or "—", prose_tickers)
            ev_c = _apply_pills(_col(r, "event/symbol") or "—", prose_tickers)
            act_c = _apply_pills(_col(r, "planned/action") or "—", prose_tickers)
            if has_affected:
                aff_c = _apply_pills(_col(r, "affected") or "—", prose_tickers)
                table_lines.append(f"| {date_c} | {ev_c} | {aff_c} | {act_c} |")
            else:
                table_lines.append(f"| {date_c} | {ev_c} | {act_c} |")
            catalysts.append((_strip_md(_col(r, "date")), _strip_md(_col(r, "event/symbol"))))
        parts = []
        if before:
            parts.append(_apply_pills(before, prose_tickers))
        parts.append("\n".join(table_lines))
        if after:
            parts.append(_apply_pills(after, prose_tickers))
        return "\n\n".join(parts), catalysts

    # Bullet list -> 3-column table conversion (e.g. DeepSeek's bulleted events section).
    bullet_rows: list[tuple[str, str, str]] = []
    other_lines: list[str] = []
    for line in cleaned.splitlines():
        m = re.match(r"^\s*[-*]\s+(.+)$", line)
        if not m:
            if line.strip():
                other_lines.append(_apply_pills(line.strip(), prose_tickers))
            continue
        item = m.group(1).strip()
        # Pattern: **2026-12-09 FOMC + AVGO AMC:** action...
        m_bold = re.match(r"^\*\*(.+?):?\*\*:?\s*(.*)$", item)
        if m_bold:
            head = m_bold.group(1).rstrip(":").strip()
            action = m_bold.group(2).strip()
        elif ":" in item:
            head, _, action = item.partition(":")
            head, action = head.strip(), action.strip()
        else:
            head, action = item, "Monitor."

        m_date = re.match(r"^(`?20\d{2}-\d{2}-\d{2}(?:\s*[–—-]\s*(?:20\d{2}-)?\d{2}(?:-\d{2})?)?`?)\s+(.+)$", head)
        if m_date:
            date_part = m_date.group(1).strip("`")
            event_part = m_date.group(2).strip()
        else:
            date_part = "Window"
            event_part = head

        if action and action[0].islower():
            action = action[0].upper() + action[1:]
        bullet_rows.append((date_part, event_part, action or "—"))
        catalysts.append((date_part, event_part))

    if not bullet_rows:
        return _apply_pills(cleaned, prose_tickers), []

    table_lines = [
        "| Date | Event / Symbol | Planned Action |",
        "|---|---|---|",
    ]
    for d, ev, act in bullet_rows:
        table_lines.append(
            f"| {_apply_pills(d, prose_tickers)} | {_apply_pills(ev, prose_tickers)} | {_apply_pills(act, prose_tickers)} |"
        )
    parts = ["\n".join(table_lines)]
    if other_lines:
        parts.append("\n".join(other_lines))
    return "\n\n".join(parts), catalysts


def _format_checklist_section(body: str, prose_tickers: set[str]) -> str:
    """Convert numbered or bulleted Pre-Trade Checklist items into `- [ ]` Markdown checkboxes."""
    cleaned = _clean_section_edges(body)
    out: list[str] = []
    for line in cleaned.splitlines():
        s = line.strip()
        if not s:
            continue
        m_cb = re.match(r"^[-*]\s+\[[ xX]\]\s+(.+)$", s)
        m_num = re.match(r"^\d+[.)]\s+(.+)$", s)
        m_bul = re.match(r"^[-*]\s+(.+)$", s)
        if m_cb:
            item = m_cb.group(1).strip()
            out.append(f"- [ ] {_apply_pills(item, prose_tickers)}")
        elif m_num:
            item = m_num.group(1).strip()
            out.append(f"- [ ] {_apply_pills(item, prose_tickers)}")
        elif m_bul:
            item = m_bul.group(1).strip()
            out.append(f"- [ ] {_apply_pills(item, prose_tickers)}")
        else:
            out.append(_apply_pills(s, prose_tickers))
    return "\n".join(out)


def _format_data_gaps_section(body: str, prose_tickers: set[str]) -> tuple[str, list[str]]:
    """Format Data Gaps and extract concrete warning snippets for the At-a-Glance callout."""
    cleaned = _clean_section_edges(body)
    warnings: list[str] = []
    out_lines: list[str] = []
    for line in cleaned.splitlines():
        s = line.strip()
        if not s:
            continue
        # Strip leading warning emoji if already formatted.
        m_b = re.match(r"^[-*]\s+(.*)$", s)
        raw_item = _LEADING_BADGE_RE.sub("", m_b.group(1).strip()) if m_b else _LEADING_BADGE_RE.sub("", s)
        low = raw_item.lower()
        is_none = (
            low in ("none", "none.")
            or low.startswith("none of the")
            or re.match(r"^(?:\*\*)?degraded\s+reports?:?\*?\*?\s*none\.?$", low) is not None
            or "no provided report started with" in low
        )
        is_issue = (not is_none) and any(
            kw in low for kw in ("fail", "unavailable", "n/a", "backup", "degraded", "missing", "unverified")
        )
        styled = _apply_pills(raw_item, prose_tickers)
        if m_b:
            prefix = "- ⚠️ " if is_issue else "- "
            out_lines.append(f"{prefix}{styled}")
        else:
            out_lines.append(f"- ⚠️ {styled}" if is_issue else styled)

        if is_issue:
            # Take the crisp first clause for the At-a-Glance strip.
            snippet = re.split(r"(?<=[.;])\s+", raw_item)[0].rstrip(".; ")
            warnings.append(_truncate_idempotent(_apply_pills(snippet, prose_tickers), 130))
    return "\n".join(out_lines), warnings


def _format_risks_section(body: str, prose_tickers: set[str]) -> str:
    """Highlight open-item statuses (Still stands / Changed / Dropped) and apply pills."""
    cleaned = _clean_section_edges(body)
    text = _apply_pills(cleaned, prose_tickers)
    # Bold standard open-item status phrases if unstyled.
    text = re.sub(
        r"(?<!\*)\b(Still stands|Changed to Hold|Changed|Dropped)\b(?!\*)",
        r"**\1**",
        text,
    )
    return text


def _truncate_idempotent(text: str, limit: int) -> str:
    """Truncate already-pilled text cleanly at a word boundary without splitting backticks."""
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:")
    if cut.count("`") % 2 == 1:
        cut = cut.rsplit("`", 1)[0].rstrip(" ,;:")
    return cut + "…"


def _extract_risk_alert(exec_body: str, risks_body: str, prose_tickers: set[str]) -> str:
    """Extract a concise risk/breach summary line for the At-a-Glance callout."""
    candidates: list[str] = []
    for block in (exec_body, risks_body):
        for line in block.splitlines():
            s = re.sub(r"^\s*[-*]\s+", "", line).strip()
            if not s:
                continue
            low = s.lower()
            if any(k in low for k in ("breach", "exceeds", "unverified", "cluster", "over 30%", ">30%", ">10%")):
                # Strip leading label like "**Portfolio health:**"
                s = re.sub(r"^\*\*[^*]+:\*\*\s*", "", s)
                candidates.append(s)
    if not candidates:
        return ""
    return _truncate_idempotent(_apply_pills(candidates[0], prose_tickers), 240)


def _extract_next_review(next_review_body: str, prose_tickers: set[str]) -> str:
    cleaned = _clean_section_edges(next_review_body)
    if not cleaned:
        return ""
    first = re.sub(r"^\s*[-*]\s+", "", cleaned.splitlines()[0]).strip()
    first = re.sub(
        r"^(?:\*\*)?(?:Next\s+(?:Scheduled\s+)?Review|Scheduled):?(?:\*\*)?:?\s*",
        "",
        first,
        flags=re.I,
    )
    # Keep the crisp first sentence (target date + anchor event) when multiple sentences exist.
    first_sent = re.split(r"(?<=\.)\s+", first)[0]
    return _truncate_idempotent(_apply_pills(first_sent, prose_tickers), 160)


def _build_at_a_glance(
    actions: list[dict[str, str]],
    removals: list[str],
    risk_alert: str,
    catalysts: list[tuple[str, str]],
    data_warnings: list[str],
    next_review: str,
    prose_tickers: set[str],
) -> str:
    lines = [AT_A_GLANCE_HEADER]

    if actions:
        chips = []
        for a in actions:
            badge = _style_action_cell(a["action"])
            sym = _pill_symbol(a["symbol"])
            bits = []
            if a["size"] and a["size"] not in ("—", "-"):
                # Keep size compact (e.g. first chunk before parentheses if long).
                sz = a["size"]
                if len(sz) > 28:
                    sz = sz.split("(")[0].strip()
                bits.append(sz)
            if a["level"] and a["level"] not in ("—", "-"):
                lv = a["level"]
                if len(lv) > 28:
                    lv = re.sub(r"\s*\([^)]*\)", "", lv).strip()
                bits.append(f"@ {lv}")
            if a["conviction"]:
                bits.append(f"**{a['conviction']}**")
            detail = f" ({', '.join(bits)})" if bits else ""
            chips.append(f"{badge} {sym}{detail}")
        lines.append(f"> - **Active Trades ({len(actions)}):** " + " · ".join(chips))
    else:
        lines.append("> - **Active Trades (0):** None this week — Hold / Watch.")

    if removals:
        lines.append(f"> - **Watchlist Removals ({len(removals)}):** " + ", ".join(_pill_symbol(s) for s in removals))

    if risk_alert:
        lines.append(f"> - **Risk & Limit Alerts:** {risk_alert}")

    # Pick high-impact catalysts (macro + earnings + OpEx), up to 5 chips.
    key_cats = []
    for d, ev in catalysts:
        low = ev.lower()
        if any(k in low for k in ("fomc", "cpi", "ppi", "jobs", "employment", "nfp", "pce", "earning", "amc", "bmo", "opex")):
            d_clean = _apply_pills(d, prose_tickers) if d and d.lower() != "window" else ""
            ev_clean = _apply_pills(ev, prose_tickers)
            key_cats.append(f"{d_clean} {ev_clean}".strip())
    if key_cats:
        lines.append("> - **Next Catalysts:** " + " · ".join(key_cats[:5]))

    if data_warnings:
        lines.append("> - **Data Warnings:** " + " · ".join(data_warnings[:3]))
    else:
        lines.append("> - **Data Warnings:** None — all data feeds verified.")

    if next_review:
        lines.append(f"> - **Next Review:** {next_review}")

    return "\n".join(lines)


def format_action_plan(text: str, *, report_date: Optional[str] = None) -> str:
    """Format any Portfolio Action Plan markdown into the canonical Gemini-inspired layout."""
    if not text or not text.strip():
        return text

    # 1. Preserve leading HTML comment and/or DEGRADED REPORT banner verbatim at the very top.
    prefix_parts: list[str] = []
    rest = text
    m_comment = re.match(r"^(<!--.*?-->\s*)", rest, flags=re.S)
    if m_comment:
        prefix_parts.append(m_comment.group(1).rstrip())
        rest = rest[m_comment.end() :]
    if rest.lstrip().startswith(f"> **{DEGRADED_MARKER}**"):
        banner, _, remainder = rest.lstrip().partition("\n\n")
        prefix_parts.append(banner.rstrip())
        rest = remainder

    # 2. Strip disclaimer from body (re-added cleanly at the bottom).
    body, had_disclaimer = _strip_trailing_hr_and_disclaimer(rest)

    # 3. Split preamble and H2 sections.
    preamble, raw_sections = _split_sections(body)
    if not raw_sections:
        # Not a recognizable multi-section action plan — return original untouched.
        return text

    preamble = _strip_existing_at_a_glance(preamble)
    title, _ = _extract_title_and_date(preamble, report_date)

    # 4. Build known ticker set (CSV holdings/watchlist + symbols found in action/holdings/watchlist tables).
    prose_tickers = _load_tracked_tickers()
    for raw_head, sec_body in raw_sections:
        num, _, _ = _classify_section(raw_head)
        if num not in (2, 3, 4):
            continue
        _, rows, _, _ = _parse_first_table(sec_body)
        for r in rows:
            sym = _clean_symbol(_col(r, "symbol/ticker"))
            if sym and re.fullmatch(r"[A-Z]{2,5}(?:\.[A-Z])?", sym) and sym not in _NON_TICKER_WORDS:
                prose_tickers.add(sym)

    # 5. Format each section according to its canonical slot.
    formatted_sections: list[tuple[Optional[int], str, str]] = []
    actions: list[dict[str, str]] = []
    removals: list[str] = []
    catalysts: list[tuple[str, str]] = []
    data_warnings: list[str] = []
    exec_body_raw = ""
    risks_body_raw = ""
    next_review_raw = ""

    for raw_head, sec_body in raw_sections:
        num, canon_title, suffix = _classify_section(raw_head)
        heading = f"## {num}. {canon_title}" + (f" {suffix}" if suffix else "") if num is not None else f"## {canon_title}"

        if num == 1:
            exec_body_raw = _clean_section_edges(sec_body)
            content = _apply_pills(exec_body_raw, prose_tickers)
        elif num == 2:
            content, actions = _format_top_actions_section(sec_body, prose_tickers)
        elif num == 3:
            content = _format_holdings_section(sec_body, prose_tickers)
        elif num == 4:
            content, removals = _format_watchlist_section(sec_body, prose_tickers)
        elif num == 5:
            c = _clean_section_edges(sec_body)
            content = "*Switched off for now.*" if c.lower().strip("*_ .") == "switched off for now" else _apply_pills(c, prose_tickers)
        elif num == 6:
            content, catalysts = _format_events_section(sec_body, prose_tickers)
        elif num == 7:
            risks_body_raw = _clean_section_edges(sec_body)
            content = _format_risks_section(sec_body, prose_tickers)
        elif num == 8:
            content = _format_checklist_section(sec_body, prose_tickers)
        elif num == 9:
            next_review_raw = _clean_section_edges(sec_body)
            content = _apply_pills(next_review_raw, prose_tickers)
        elif num == 10:
            content, data_warnings = _format_data_gaps_section(sec_body, prose_tickers)
        else:
            content = _apply_pills(_clean_section_edges(sec_body), prose_tickers)

        formatted_sections.append((num, heading, content))

    risk_alert = _extract_risk_alert(exec_body_raw, risks_body_raw, prose_tickers)
    next_review = _extract_next_review(next_review_raw, prose_tickers)
    at_a_glance = _build_at_a_glance(
        actions=actions,
        removals=removals,
        risk_alert=risk_alert,
        catalysts=catalysts,
        data_warnings=data_warnings,
        next_review=next_review,
        prose_tickers=prose_tickers,
    )

    # 6. Assemble final document.
    chunks: list[str] = []
    if prefix_parts:
        chunks.append("\n\n".join(prefix_parts))
    chunks.append(title)
    chunks.append(at_a_glance)
    for idx, (_, heading, content) in enumerate(formatted_sections):
        if idx > 0:
            chunks.append("---")
        chunks.append(f"{heading}\n\n{content}" if content else heading)
    if had_disclaimer:
        chunks.append("---")
        chunks.append(f"*{DISCLAIMER}*")

    return "\n\n".join(chunks) + "\n"


def _parse_iso_date(text: str) -> Optional[date]:
    m = _ISO_DATE_RE.search(text or "")
    if not m:
        return None
    try:
        return date.fromisoformat(m.group(1))
    except ValueError:
        return None


def parse_action_plan(md_text: str, *, report_date: Optional[str] = None) -> dict:
    """Parse any action plan (raw or formatted) into a structured dict for UI cards/filters/HTML."""
    formatted = format_action_plan(md_text, report_date=report_date)
    rest = formatted
    degraded_banner = ""
    m_comment = re.match(r"^(<!--.*?-->\s*)", rest, flags=re.S)
    if m_comment:
        rest = rest[m_comment.end() :]
    if rest.lstrip().startswith(f"> **{DEGRADED_MARKER}**"):
        degraded_banner, _, rest = rest.lstrip().partition("\n\n")

    body, _ = _strip_trailing_hr_and_disclaimer(rest)
    preamble, raw_sections = _split_sections(body)
    title_raw = next((ln.strip() for ln in preamble.splitlines() if ln.strip().startswith("# ")), "# Portfolio Action Plan")
    title = title_raw.lstrip("# ").strip()
    rep_date_str = report_date or ((_ISO_DATE_RE.search(title).group(1)) if _ISO_DATE_RE.search(title) else "")
    ref_date = _parse_iso_date(rep_date_str) or date.today()

    at_a_glance_lines: list[str] = []
    risk_alert = ""
    data_warnings: list[str] = []
    next_review = ""
    for ln in preamble.splitlines():
        s = ln.strip()
        if s.startswith("> - "):
            item = s[4:].strip()
            at_a_glance_lines.append(item)
            if item.startswith("**Risk & Limit Alerts:**"):
                risk_alert = item.split(":**", 1)[1].strip()
            elif item.startswith("**Data Warnings:**"):
                dw = item.split(":**", 1)[1].strip()
                if not dw.lower().startswith("none"):
                    data_warnings = [p.strip() for p in dw.split(" · ") if p.strip()]
            elif item.startswith("**Next Review:**"):
                next_review = item.split(":**", 1)[1].strip()

    top_actions: list[dict[str, str]] = []
    holdings_rows: list[dict] = []
    watchlist_rows: list[dict] = []
    watchlist_keep_watching = ""
    events_rows: list[dict] = []
    checklist_items: list[str] = []
    sections: list[dict] = []

    for raw_head, sec_body in raw_sections:
        num, canon_title, suffix = _classify_section(raw_head)
        cleaned = _clean_section_edges(sec_body)
        sections.append({"num": num, "heading": raw_head.strip(), "title": canon_title, "suffix": suffix, "body": cleaned})

        if num == 2:
            _, rows, _, _ = _parse_first_table(cleaned)
            for idx, r in enumerate(rows, 1):
                sym = _clean_symbol(_col(r, "symbol/ticker"))
                act = _strip_md(_col(r, "action"))
                if not sym and not act:
                    continue
                top_actions.append({
                    "priority": _strip_md(_col(r, "priority")) or str(idx),
                    "symbol": sym,
                    "action": act,
                    "size": _col(r, "size") or "—",
                    "level": _col(r, "price/level") or "—",
                    "stop": _col(r, "stop") or "—",
                    "rationale": _col(r, "rationale/reason") or "",
                    "conviction": _strip_md(_col(r, "conviction"))[:1].upper() or "—",
                })
        elif num == 3:
            _, rows, _, _ = _parse_first_table(cleaned)
            for r in rows:
                sym = _clean_symbol(_col(r, "symbol/ticker"))
                if not sym:
                    continue
                dec = _col(r, "decision") or "—"
                dec_low = _strip_md(dec).lower()
                is_actionable = any(w in dec_low for w in ("exit", "trim", "add", "buy", "sell", "remove"))
                holdings_rows.append({
                    "symbol": sym,
                    "weight": _col(r, "weight") or "—",
                    "thesis": _col(r, "thesis") or "—",
                    "technical": _col(r, "technical") or "—",
                    "decision": dec,
                    "is_actionable": is_actionable,
                })
        elif num == 4:
            _, rows, _, end = _parse_first_table(cleaned)
            for r in rows:
                sym = _clean_symbol(_col(r, "symbol/ticker"))
                if not sym:
                    continue
                verdict = _strip_md(_col(r, "verdict"))
                v_low = verdict.lower()
                is_actionable = ("buy" in v_low) or ("remove" in v_low)
                watchlist_rows.append({
                    "symbol": sym,
                    "verdict": verdict,
                    "entry": _col(r, "entry/level") or "—",
                    "trigger": _col(r, "trigger/action/rationale") or "—",
                    "is_actionable": is_actionable,
                })
            if end >= 0:
                tail = _clean_section_edges("\n".join(cleaned.splitlines()[end:]))
                for ln in tail.splitlines():
                    if "keep watching" in ln.lower():
                        watchlist_keep_watching = ln.strip()
                        break
        elif num == 6:
            _, rows, _, _ = _parse_first_table(cleaned)
            for r in rows:
                d_raw = _col(r, "date") or "—"
                ev_raw = _col(r, "event/symbol") or "—"
                aff_raw = _col(r, "affected")
                act_raw = _col(r, "planned/action") or "—"
                ev_date = _parse_iso_date(d_raw)
                days_away = (ev_date - ref_date).days if ev_date is not None else None
                combined_low = f"{ev_raw} {act_raw}".lower()
                is_key = any(k in combined_low for k in ("fomc", "cpi", "ppi", "jobs", "employment", "nfp", "pce", "earning", "amc", "bmo", "opex"))
                is_overlap = ("overlap" in combined_low) or (
                    ("fomc" in combined_low or "cpi" in combined_low) and ("amc" in combined_low or "earning" in combined_low)
                )
                events_rows.append({
                    "date": d_raw,
                    "event": ev_raw,
                    "affected": aff_raw,
                    "action": act_raw,
                    "days_away": days_away,
                    "is_overlap": is_overlap,
                    "is_key_catalyst": is_key,
                })
        elif num == 8:
            for ln in cleaned.splitlines():
                m = re.match(r"^\s*[-*]\s+\[[ xX]\]\s+(.+)$", ln)
                if m:
                    checklist_items.append(m.group(1).strip())
                elif re.match(r"^\s*\d+[.)]\s+(.+)$", ln):
                    checklist_items.append(re.sub(r"^\s*\d+[.)]\s+", "", ln).strip())

    return {
        "formatted_md": formatted,
        "degraded_banner": degraded_banner,
        "title": title,
        "report_date": rep_date_str,
        "at_a_glance_lines": at_a_glance_lines,
        "risk_alert": risk_alert,
        "data_warnings": data_warnings,
        "next_review": next_review,
        "top_actions": top_actions,
        "holdings_rows": holdings_rows,
        "watchlist_rows": watchlist_rows,
        "watchlist_keep_watching": watchlist_keep_watching,
        "events_rows": events_rows,
        "checklist_items": checklist_items,
        "sections": sections,
    }


# ---------------------------------------------------------------------------
# Optional standalone HTML briefing export (stdlib-only, offline, print-ready)
# ---------------------------------------------------------------------------
def _action_html_badge(action_text: str) -> str:
    clean = _strip_md(action_text)
    low = clean.lower()
    if "exit" in low or "sell all" in low or "remove" in low:
        cls = "badge red"
    elif "trim" in low or "reduce" in low or "sell" in low:
        cls = "badge orange"
    elif "buy" in low or "add" in low:
        cls = "badge green"
    else:
        cls = "badge gray"
    return f'<span class="{cls}">{html.escape(clean.upper())}</span>'


def _conviction_html_badge(conv: str) -> str:
    c = _strip_md(conv).upper()[:1]
    if c == "H":
        return '<span class="badge violet">HIGH</span>'
    if c == "M":
        return '<span class="badge blue">MED</span>'
    if c == "L":
        return '<span class="badge gray">LOW</span>'
    return f'<span class="badge gray">{html.escape(conv)}</span>'


def _inline_md_to_html(text: str) -> str:
    s = html.escape(text)
    # Links [label](url)
    s = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r'<a href="\2" target="_blank" rel="noopener">\1</a>', s)
    # Action badges emitted by format_action_plan
    s = re.sub(r"🔴\s*\*\*([^*]+)\*\*", lambda m: _action_html_badge(m.group(1)), s)
    s = re.sub(r"🟠\s*\*\*([^*]+)\*\*", lambda m: _action_html_badge(m.group(1)), s)
    s = re.sub(r"🟢\s*\*\*([^*]+)\*\*", lambda m: _action_html_badge(m.group(1)), s)
    s = re.sub(r"❌\s*\*\*([^*]+)\*\*", lambda m: _action_html_badge(m.group(1)), s)
    s = re.sub(r"⚪\s*\*\*([^*]+)\*\*", lambda m: _action_html_badge(m.group(1)), s)
    # Code pills: ISO dates in blue, tickers in green
    def _code_pill(m: re.Match) -> str:
        val = m.group(1)
        if re.fullmatch(r"20\d{2}-\d{2}-\d{2}(?:[–—-](?:20\d{2}-)?\d{2}(?:-\d{2})?)?", val):
            return f'<code class="pill-date">{val}</code>'
        return f'<code class="pill-ticker">{val}</code>'
    s = re.sub(r"`([^`]+)`", _code_pill, s)
    # Bold + italic
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", s)
    # Inline breach/weakening emphasis
    s = re.sub(r"\b(Weakening)\b", r'<span class="txt-orange">\1</span>', s)
    s = re.sub(r"\b(Broken|BREACH|breaches?)\b", r'<span class="txt-red">\1</span>', s)
    return s


def _render_trade_cards_html(actions: list[dict[str, str]]) -> str:
    if not actions:
        return ""
    cards = ['<div class="trade-grid">']
    for a in actions:
        cards.append(
            '<div class="trade-card">'
            f'<div class="tc-head"><span class="tc-prio">#{html.escape(a["priority"])}</span>'
            f'<code class="pill-ticker tc-sym">{html.escape(a["symbol"])}</code>'
            f'{_action_html_badge(a["action"])}'
            f'<span class="tc-conv">{_conviction_html_badge(a["conviction"])}</span></div>'
            '<div class="tc-metrics">'
            f'<div><span class="tc-lbl">Size</span><div class="tc-val">{_inline_md_to_html(a["size"])}</div></div>'
            f'<div><span class="tc-lbl">Level</span><div class="tc-val">{_inline_md_to_html(a["level"])}</div></div>'
            f'<div><span class="tc-lbl">Stop</span><div class="tc-val">{_inline_md_to_html(a["stop"])}</div></div>'
            '</div>'
            f'<p class="tc-why">{_inline_md_to_html(a["rationale"])}</p>'
            '</div>'
        )
    cards.append("</div>")
    return "".join(cards)


def render_action_plan_html(md_text: str, *, title: Optional[str] = None) -> str:
    """Render any action plan Markdown document as a self-contained, color-coded HTML briefing."""
    parsed = parse_action_plan(md_text)
    lines = parsed["formatted_md"].splitlines()
    page_title = title or parsed["title"] or "Portfolio Action Plan"
    nav_items: list[tuple[str, str]] = []
    body_html: list[str] = []
    in_section_2 = False
    cards_inserted = False

    i = 0
    while i < len(lines):
        line = lines[i]
        s = line.strip()
        if not s:
            i += 1
            continue
        if s == "---":
            body_html.append("<hr>")
            i += 1
            continue
        if s.startswith("# "):
            page_title = s[2:].strip()
            body_html.append(f"<h1>{_inline_md_to_html(page_title)}</h1>")
            i += 1
            continue
        if s.startswith("## "):
            h_text = s[3:].strip()
            slug = re.sub(r"[^a-z0-9]+", "-", h_text.lower()).strip("-")
            nav_items.append((slug, h_text))
            body_html.append(f'<h2 id="{slug}">{_inline_md_to_html(h_text)}</h2>')
            in_section_2 = h_text.startswith("2.")
            if in_section_2 and parsed["top_actions"] and not cards_inserted:
                body_html.append(_render_trade_cards_html(parsed["top_actions"]))
                cards_inserted = True
            i += 1
            continue
        # Blockquote (At a Glance or DEGRADED banner)
        if s.startswith(">"):
            bq: list[str] = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                bq.append(re.sub(r"^>\s?", "", lines[i].strip()))
                i += 1
            joined = "\n".join(bq)
            cls = "callout degraded" if DEGRADED_MARKER in joined else "callout glance"
            inner: list[str] = []
            in_ul = False
            for bl in bq:
                if bl.startswith("### "):
                    if in_ul:
                        inner.append("</ul>")
                        in_ul = False
                    inner.append(f"<h3>{_inline_md_to_html(bl[4:])}</h3>")
                elif bl.startswith("- "):
                    if not in_ul:
                        inner.append("<ul>")
                        in_ul = True
                    inner.append(f"<li>{_inline_md_to_html(bl[2:])}</li>")
                elif bl:
                    if in_ul:
                        inner.append("</ul>")
                        in_ul = False
                    inner.append(f"<p>{_inline_md_to_html(bl)}</p>")
            if in_ul:
                inner.append("</ul>")
            body_html.append(f'<div class="{cls}">' + "".join(inner) + "</div>")
            continue
        # Table
        if "|" in s and i + 1 < len(lines) and _is_table_sep(lines[i + 1]):
            headers = _cells(lines[i])
            seps = _cells(lines[i + 1])
            aligns = ["right" if c.endswith(":") and not c.startswith(":") else "left" for c in seps]
            conv_col = next((idx for idx, h in enumerate(headers) if "conviction" in h.lower()), -1)
            i += 2
            tbl = ['<div class="table-wrap"><table><thead><tr>']
            for idx, h in enumerate(headers):
                al = aligns[idx] if idx < len(aligns) else "left"
                tbl.append(f'<th style="text-align:{al}">{_inline_md_to_html(h)}</th>')
            tbl.append("</tr></thead><tbody>")
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                vals = _cells(lines[i])
                tbl.append("<tr>")
                for idx, v in enumerate(vals):
                    al = aligns[idx] if idx < len(aligns) else "left"
                    cell_html = _conviction_html_badge(v) if idx == conv_col else _inline_md_to_html(v)
                    tbl.append(f'<td style="text-align:{al}">{cell_html}</td>')
                tbl.append("</tr>")
                i += 1
            tbl.append("</tbody></table></div>")
            if in_section_2 and cards_inserted:
                body_html.append("<details class=\"tbl-fold\"><summary>Full Top Actions Table</summary>" + "".join(tbl) + "</details>")
            else:
                body_html.append("".join(tbl))
            continue
        # Checklist or bullet list
        if re.match(r"^[-*]\s+", s):
            is_check = s.startswith("- [ ] ") or s.startswith("- [x] ")
            ul_cls = ' class="checklist"' if is_check else ""
            items = [f"<ul{ul_cls}>"]
            while i < len(lines) and re.match(r"^\s*[-*]\s+", lines[i]):
                item_raw = re.sub(r"^\s*[-*]\s+", "", lines[i]).strip()
                m_cb = re.match(r"^\[([ xX])\]\s+(.+)$", item_raw)
                if m_cb:
                    checked = " checked" if m_cb.group(1).lower() == "x" else ""
                    items.append(
                        f'<li><label><input type="checkbox"{checked}> <span>{_inline_md_to_html(m_cb.group(2))}</span></label></li>'
                    )
                else:
                    items.append(f"<li>{_inline_md_to_html(item_raw)}</li>")
                i += 1
            items.append("</ul>")
            body_html.append("".join(items))
            continue
        # Paragraph
        para = [s]
        i += 1
        while i < len(lines) and lines[i].strip() and not re.match(r"^(#{1,3}\s|>|---|[-*]\s|\|)", lines[i].strip()):
            para.append(lines[i].strip())
            i += 1
        body_html.append(f"<p>{_inline_md_to_html(' '.join(para))}</p>")

    nav_html = "".join(f'<a href="#{slug}">{html.escape(label)}</a>' for slug, label in nav_items)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(page_title)}</title>
<style>
  :root {{
    --bg: #ffffff; --fg: #111827; --muted: #4b5563; --border: #e5e7eb;
    --card: #f8fafc; --glance-bg: #eff6ff; --glance-border: #2563eb;
    --warn-bg: #fef2f2; --warn-border: #dc2626;
    --ticker-bg: #ecfdf5; --ticker-fg: #047857;
    --date-bg: #eff6ff; --date-fg: #1d4ed8;
    --row-alt: #f9fafb; --th-bg: #f3f4f6;
  }}
  @media (prefers-color-scheme: dark) {{
    :root {{
      --bg: #0b1120; --fg: #e5e7eb; --muted: #9ca3af; --border: #1f2937;
      --card: #111827; --glance-bg: #0f1f3d; --glance-border: #3b82f6;
      --warn-bg: #2a1215; --warn-border: #ef4444;
      --ticker-bg: #064e3b; --ticker-fg: #6ee7b7;
      --date-bg: #1e3a8a; --date-fg: #93c5fd;
      --row-alt: #111827; --th-bg: #1f2937;
    }}
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
          background: var(--bg); color: var(--fg); line-height: 1.55; }}
  nav.toc {{ position: sticky; top: 0; z-index: 10; background: var(--card); border-bottom: 1px solid var(--border);
             padding: 0.6rem 1.25rem; display: flex; flex-wrap: wrap; gap: 0.6rem 1rem; font-size: 0.85rem; }}
  nav.toc a {{ color: var(--muted); text-decoration: none; font-weight: 500; }}
  nav.toc a:hover {{ color: var(--glance-border); text-decoration: underline; }}
  main {{ max-width: 1140px; margin: 0 auto; padding: 1.5rem 1.5rem 3rem; }}
  h1 {{ font-size: 1.75rem; margin: 0 0 1rem; letter-spacing: -0.02em; }}
  h2 {{ font-size: 1.25rem; margin: 1.75rem 0 0.75rem; scroll-margin-top: 3.5rem; }}
  hr {{ border: 0; border-top: 1px solid var(--border); margin: 1.5rem 0; }}
  code.pill-ticker {{ background: var(--ticker-bg); color: var(--ticker-fg); padding: 0.12rem 0.42rem;
                      border-radius: 5px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.88em; font-weight: 600; }}
  code.pill-date {{ background: var(--date-bg); color: var(--date-fg); padding: 0.12rem 0.42rem;
                    border-radius: 5px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.86em; font-weight: 600; }}
  .badge {{ display: inline-block; padding: 0.12rem 0.48rem; border-radius: 999px; font-size: 0.75rem;
            font-weight: 700; letter-spacing: 0.03em; white-space: nowrap; }}
  .badge.red {{ background: #fee2e2; color: #b91c1c; }}
  .badge.orange {{ background: #ffedd5; color: #c2410c; }}
  .badge.green {{ background: #dcfce7; color: #15803d; }}
  .badge.blue {{ background: #dbeafe; color: #1d4ed8; }}
  .badge.violet {{ background: #ede9fe; color: #6d28d9; }}
  .badge.gray {{ background: #f3f4f6; color: #374151; }}
  @media (prefers-color-scheme: dark) {{
    .badge.red {{ background: #7f1d1d; color: #fecaca; }}
    .badge.orange {{ background: #7c2d12; color: #fed7aa; }}
    .badge.green {{ background: #14532d; color: #bbf7d0; }}
    .badge.blue {{ background: #1e3a8a; color: #bfdbfe; }}
    .badge.violet {{ background: #4c1d95; color: #ddd6fe; }}
    .badge.gray {{ background: #374151; color: #e5e7eb; }}
  }}
  .txt-red {{ color: #dc2626; font-weight: 600; }}
  .txt-orange {{ color: #d97706; font-weight: 600; }}
  .callout {{ border-left: 4px solid var(--glance-border); background: var(--glance-bg);
              padding: 0.9rem 1.1rem; border-radius: 8px; margin: 1rem 0 1.4rem; }}
  .callout.degraded {{ border-left-color: var(--warn-border); background: var(--warn-bg); }}
  .callout h3 {{ margin: 0 0 0.5rem; font-size: 1.05rem; }}
  .callout ul {{ margin: 0.25rem 0 0; padding-left: 1.25rem; }}
  .callout li {{ margin: 0.3rem 0; }}
  .trade-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(310px, 1fr)); gap: 0.9rem; margin: 0.75rem 0 1rem; }}
  .trade-card {{ background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 0.9rem 1rem; }}
  .tc-head {{ display: flex; align-items: center; gap: 0.5rem; margin-bottom: 0.65rem; flex-wrap: wrap; }}
  .tc-prio {{ color: var(--muted); font-weight: 700; font-size: 0.85rem; }}
  .tc-sym {{ font-size: 1rem; }}
  .tc-conv {{ margin-left: auto; }}
  .tc-metrics {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 0.5rem; margin-bottom: 0.65rem;
                 padding: 0.5rem 0.6rem; background: var(--bg); border: 1px solid var(--border); border-radius: 7px; }}
  .tc-lbl {{ font-size: 0.72rem; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted); font-weight: 600; }}
  .tc-val {{ font-size: 0.85rem; font-weight: 600; margin-top: 0.1rem; }}
  .tc-why {{ margin: 0; font-size: 0.88rem; color: var(--muted); }}
  details.tbl-fold {{ margin-top: 0.5rem; }}
  details.tbl-fold summary {{ cursor: pointer; font-size: 0.88rem; color: var(--muted); font-weight: 600; }}
  .table-wrap {{ overflow-x: auto; margin: 0.75rem 0; border: 1px solid var(--border); border-radius: 8px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.92rem; }}
  th, td {{ padding: 0.55rem 0.75rem; border-bottom: 1px solid var(--border); vertical-align: top; }}
  th {{ background: var(--th-bg); font-weight: 600; white-space: nowrap; }}
  tbody tr:nth-child(even) {{ background: var(--row-alt); }}
  ul {{ padding-left: 1.35rem; }}
  li {{ margin: 0.35rem 0; }}
  ul.checklist {{ list-style: none; padding-left: 0.2rem; }}
  ul.checklist li label {{ display: flex; gap: 0.55rem; align-items: flex-start; cursor: pointer; }}
  ul.checklist input[type="checkbox"] {{ margin-top: 0.3rem; transform: scale(1.1); }}
  ul.checklist input[type="checkbox"]:checked + span {{ text-decoration: line-through; opacity: 0.6; }}
  @media print {{ nav.toc {{ display: none; }} main {{ max-width: none; padding: 0; }} }}
</style>
</head>
<body>
<nav class="toc">{nav_html}</nav>
<main>
{"".join(body_html)}
</main>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _date_from_filename(path: Path) -> Optional[str]:
    m = re.match(r"(\d{4})(\d{2})(\d{2})_", path.name)
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else None


def _latest_action_plan() -> Optional[Path]:
    plans = sorted(OUTPUT.glob("*_07_action_plan.md"))
    return plans[-1] if plans else None


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Format Portfolio Action Plan markdown into a consistent, scannable layout.")
    parser.add_argument("paths", nargs="*", help="Action plan .md path(s). Defaults to the latest output/*_07_action_plan.md.")
    parser.add_argument("-i", "--in-place", action="store_true", help="Overwrite input markdown file(s) in place.")
    parser.add_argument("-o", "--output", help="Write formatted markdown to this path (single input only).")
    parser.add_argument("--all", action="store_true", help="Process all output/*_07_action_plan.md files.")
    parser.add_argument("--html", action="store_true", help="Also write a standalone .html briefing next to each report.")
    parser.add_argument("--open", action="store_true", help="Open generated .html in the default browser (implies --html).")
    args = parser.parse_args(argv)

    if args.open:
        args.html = True

    targets: list[Path]
    if args.all:
        targets = sorted(OUTPUT.glob("*_07_action_plan.md"))
    elif args.paths:
        targets = [Path(p) for p in args.paths]
    else:
        latest = _latest_action_plan()
        if not latest:
            print("No output/*_07_action_plan.md files found.", file=sys.stderr)
            return 1
        targets = [latest]

    if args.output and len(targets) != 1:
        print("--output can only be used with a single input file.", file=sys.stderr)
        return 2

    for path in targets:
        if not path.exists():
            print(f"Not found: {path}", file=sys.stderr)
            return 1
        raw = path.read_text(encoding="utf-8", errors="replace")
        formatted = format_action_plan(raw, report_date=_date_from_filename(path))

        if args.in_place:
            path.write_text(formatted, encoding="utf-8")
            print(f"Formatted: {path}")
        elif args.output:
            out_p = Path(args.output)
            out_p.write_text(formatted, encoding="utf-8")
            print(f"Wrote: {out_p}")
        elif not args.html:
            sys.stdout.write(formatted)

        if args.html:
            html_path = path.with_suffix(".html")
            html_path.write_text(render_action_plan_html(formatted), encoding="utf-8")
            print(f"HTML briefing: {html_path}")
            if args.open:
                webbrowser.open(html_path.resolve().as_uri())

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
