"""Render-time Streamlit Markdown styling for Portfolio Advisor reports.

Keeps saved `.md` files 100% pure portable Markdown while applying Streamlit 1.66+
native color badges, separate ticker (green) vs. date (blue) styling, tab-specific
status highlights, and cross-tab symbol spotlight / table filtering in `ui/app.py`.
"""
from __future__ import annotations

import re
from typing import Optional

_SEP_RE = re.compile(r"^\|?[\s:\-|\u2014]+$")
_CODE_SPAN_RE = re.compile(r"(`[^`]*`)")
_ISO_DATE_PILL_RE = re.compile(r"`(20\d{2}-\d{2}-\d{2}(?:[–—-](?:20\d{2}-)?\d{2}(?:-\d{2})?)?)`")
_BARE_ISO_DATE_RE = re.compile(r"(?<![`\w])(20\d{2}-\d{2}-\d{2})(?![`\w])")
_DIRECTIVE_RE = re.compile(r"(:[a-z]+(?:-(?:badge|background))?\[[^\]]*\])")


def _strip_md(text: str) -> str:
    s = re.sub(r"^(?:[🔴🟠🟢⚪❌⚠️⚡📅]+\s*)+", "", text.strip())
    return re.sub(r"[*_`]", "", s).strip()


def action_badge(action_text: str) -> str:
    """Native Streamlit pill badge for a trade action or verdict."""
    clean = _strip_md(action_text)
    if not clean:
        return "—"
    low = clean.lower()
    label = clean.upper()
    if "exit" in low or "sell all" in low or "remove" in low:
        return f":red-badge[{label}]"
    if "trim" in low or "reduce" in low or "sell" in low or low.startswith("sto"):
        return f":orange-badge[{label}]"
    if "buy" in low or "add" in low or "shortlist" in low or low.startswith("bto"):
        return f":green-badge[{label}]"
    if "hold" in low or "watch" in low:
        return f":gray-badge[{label}]"
    return f":blue-badge[{label}]"


def conviction_badge(conv: str) -> str:
    c = _strip_md(conv).upper()[:1]
    if c == "H":
        return ":violet-badge[HIGH]"
    if c == "M":
        return ":blue-badge[MED]"
    if c == "L":
        return ":gray-badge[LOW]"
    return f":gray-badge[{_strip_md(conv) or '—'}]"


def countdown_badge(days_away: Optional[int], *, is_overlap: bool = False) -> str:
    parts: list[str] = []
    if days_away is not None:
        if days_away < 0:
            parts.append(f":gray-badge[{abs(days_away)}d ago]")
        elif days_away == 0:
            parts.append(":red-badge[TODAY]")
        elif days_away <= 3:
            parts.append(f":orange-badge[IN {days_away}D]")
        else:
            parts.append(f":blue-badge[IN {days_away}D]")
    if is_overlap:
        parts.append(":red-badge[OVERLAP]")
    return " ".join(parts)


def _apply_outside_code_and_directives(text: str, fn) -> str:
    """Apply `fn` only to plain text segments, never inside `...` code spans or :color[...]."""
    pattern = re.compile(r"(`[^`]*`|:[a-z]+(?:-(?:badge|background))?\[[^\]]*\])")
    parts = pattern.split(text)
    for idx in range(0, len(parts), 2):
        parts[idx] = fn(parts[idx])
    return "".join(parts)


def style_inline_text(text: str, *, spotlight: str = "") -> str:
    """Style inline prose/cells: dates in blue, action badges, breach highlights, and symbol spotlight."""
    if not text:
        return text

    s = text
    # Convert emoji+bold action markers from report_formatter into native Streamlit color badges.
    s = re.sub(r"🔴\s*\*\*([^*]+)\*\*", lambda m: action_badge(m.group(1)), s)
    s = re.sub(r"🟠\s*\*\*([^*]+)\*\*", lambda m: action_badge(m.group(1)), s)
    s = re.sub(r"🟢\s*\*\*([^*]+)\*\*", lambda m: action_badge(m.group(1)), s)
    s = re.sub(r"❌\s*\*\*([^*]+)\*\*", lambda m: action_badge(m.group(1)), s)
    s = re.sub(r"⚪\s*\*\*([^*]+)\*\*", lambda m: action_badge(m.group(1)), s)
    s = re.sub(r"⚪\s*Keep watching\b", ":gray-badge[KEEP WATCHING]", s)

    # Separate date color (blue pill) from ticker color (green `code` pill in Streamlit).
    s = _ISO_DATE_PILL_RE.sub(r":blue-badge[\1]", s)

    def _plain_enhancements(chunk: str) -> str:
        # Bare ISO dates -> blue badge
        chunk = _BARE_ISO_DATE_RE.sub(r":blue-badge[\1]", chunk)
        # Critical status phrases
        chunk = re.sub(r"\b(Weakening)\b", r":orange[**\1**]", chunk)
        chunk = re.sub(r"\b(Broken)\b", r":red[**\1**]", chunk)
        chunk = re.sub(r"\b(Unverified)\b", r":orange-badge[\1]", chunk)
        chunk = re.sub(r"\b(breach(?:es|ed)?)\b", r":red[**\1**]", chunk, flags=re.I)
        return chunk

    s = _apply_outside_code_and_directives(s, _plain_enhancements)

    # Symbol spotlight highlight (replaces both `SYM` pills and bare uppercase SYM).
    sym = spotlight.strip().upper()
    if sym and re.fullmatch(r"[A-Z0-9.\-^]{1,10}", sym):
        esc = re.escape(sym)
        s = re.sub(rf"`{esc}`", f":yellow-background[**{sym}**]", s)
        s = _apply_outside_code_and_directives(
            s,
            lambda ch: re.sub(rf"(?<![A-Za-z0-9_]){esc}(?![A-Za-z0-9_])", f":yellow-background[**{sym}**]", ch),
        )
    return s


def _style_table_cell(val: str, header_low: str, report_kind: str, spotlight: str) -> str:
    clean = _strip_md(val)
    low = clean.lower()

    # Symbol column -> always ensure green ticker pill (or yellow spotlight)
    if header_low in ("symbol", "ticker") and clean and clean != "N/A":
        sym = clean.upper()
        if spotlight and sym == spotlight.strip().upper():
            return f":yellow-background[**{sym}**]"
        return f"`{sym}`"

    # Conviction column
    if "conviction" in header_low and clean[:1].upper() in ("H", "M", "L"):
        return conviction_badge(clean)

    # Action / Verdict columns
    if header_low in ("action", "verdict"):
        return action_badge(clean)

    # Risk tab limit status
    if report_kind == "risk" and ("status" in header_low or "limit" in header_low):
        if "breach" in low:
            return ":red-badge[BREACH]"
        if "warn" in low:
            return ":orange-badge[WARN]"
        if low == "ok":
            return ":green-badge[OK]"

    # Holdings scorecard columns
    if report_kind == "holdings":
        if "thesis" in header_low:
            if "intact" in low:
                return ":green-badge[INTACT]"
            if "weakening" in low:
                return ":orange-badge[WEAKENING]"
            if "broken" in low:
                return ":red-badge[BROKEN]"
        if "business" in header_low:
            if "stronger" in low:
                return ":green[**Stronger**]"
            if "weaker" in low:
                return ":orange[**Weaker**]"
        if "fcf" in header_low:
            if "sustainable" in low:
                return ":green[Sustainable]"
            if "at risk" in low:
                return ":orange[At risk]"
            if "negative" in low:
                return ":red[Negative]"
        if "valuation" in header_low:
            if "cheap" in low:
                return ":green[Cheap]"
            if "rich" in low:
                return ":orange[Rich]"
        if "impairment" in header_low:
            if low.startswith("high"):
                return f":red[**{clean}**]"
            if low.startswith("low"):
                return f":green[{clean}]"

    # Watchlist screen columns
    if report_kind == "watchlist":
        if "verdict" in header_low or clean.lower() in ("shortlist", "keep watching", "remove"):
            if "shortlist" in low:
                return ":green-badge[SHORTLIST]"
            if "remove" in low:
                return ":red-badge[REMOVE]"
            if "keep watching" in low:
                return ":gray-badge[KEEP WATCHING]"
        if "value read" in header_low:
            if "undervalued" in low:
                return ":green[**Undervalued**]"
            if "cheap for a reason" in low:
                return ":orange[**Cheap for a reason**]"
            if "rich" in low:
                return ":orange[Rich]"

    # Technicals RSI & earnings flags
    if report_kind == "technicals":
        if header_low == "rsi":
            m = re.search(r"(\d+(?:\.\d+)?)", clean)
            if m:
                rsi = float(m.group(1))
                if rsi >= 70:
                    return f":orange[**{m.group(1)}** 🔥]"
                if rsi <= 30:
                    return f":blue[**{m.group(1)}** ❄️]"
        if "setup" in header_low or "note" in header_low:
            styled = style_inline_text(val, spotlight=spotlight)
            styled = re.sub(
                r"(\*{0,2}Earnings[^—.;]*unreliable\*{0,2})",
                lambda m: f":red-background[{_strip_md(m.group(1))}]",
                styled,
                flags=re.I,
            )
            return styled

    # Market context classifications & readings
    if report_kind == "market":
        if "classification" in header_low:
            if "thesis-changing" in low:
                return ":red-badge[THESIS-CHANGING]"
            if "thesis-confirming" in low:
                return ":green-badge[THESIS-CONFIRMING]"
            if "noise" in low:
                return ":gray-badge[NOISE]"
        if "reading" in header_low or "leadership" in header_low:
            if "widening" in low or "deteriorating" in low or "narrow" in low:
                return f":orange[**{clean}**]"
            if "broad" in low or "stable" in low or "tightening" in low or "improving" in low:
                return f":green[**{clean}**]"

    # Events calendar status
    if report_kind == "events" and "status" in header_low:
        if "confirmed" in low:
            return ":green-badge[CONFIRMED]"
        if "unverified" in low or "estimated" in low:
            return f":orange[{clean}]"

    # Options Strategy Desk tab
    if report_kind == "options":
        if "risk type" in header_low:
            if "undefined" in low or "l4" in low:
                return ":red-badge[UNDEFINED (L4)]"
            if "no trade" in low:
                return ":gray-badge[NO TRADE]"
            if "defined" in low:
                return ":green-badge[DEFINED]"
        if "strategy" in header_low:
            if "no trade" in low:
                return ":gray-badge[NO TRADE]"
            return f":blue[**{clean}**]"
        if "vol regime" in header_low:
            if "rich" in low:
                return f":orange[**{clean}**]"
            if "cheap" in low:
                return f":green[**{clean}**]"
        if "bias" in header_low:
            if "bull" in low:
                return f":green[**{clean}**]"
            if "bear" in low:
                return f":red[**{clean}**]"
            if "neutral" in low or "range" in low:
                return f":blue[{clean}]"
        if header_low == "action":
            if low.startswith("sto") or "sell" in low:
                return f":orange-badge[{clean.upper()}]"
            if low.startswith("bto") or "buy" in low:
                return f":green-badge[{clean.upper()}]"

    return style_inline_text(val, spotlight=spotlight)


def _cells(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def _is_sep(line: str) -> bool:
    s = line.strip()
    return "|" in s and "-" in s and bool(_SEP_RE.match(s))


def style_markdown_for_streamlit(
    text: str,
    *,
    report_kind: str = "generic",
    spotlight: str = "",
    filter_tables: bool = False,
) -> str:
    """Apply Streamlit color badges, ticker/date styling, and optional symbol table filtering."""
    lines = text.splitlines()
    out: list[str] = []
    sym_filter = spotlight.strip().upper() if (filter_tables and spotlight.strip()) else ""
    i = 0

    while i < len(lines):
        line = lines[i]
        # Pass through fenced code blocks untouched.
        if line.strip().startswith("```"):
            out.append(line)
            i += 1
            while i < len(lines):
                out.append(lines[i])
                if lines[i].strip().startswith("```"):
                    i += 1
                    break
                i += 1
            continue

        # Markdown table block
        if "|" in line and i + 1 < len(lines) and _is_sep(lines[i + 1]):
            headers = _cells(line)
            headers_low = [_strip_md(h).lower() for h in headers]
            sep_line = lines[i + 1]
            i += 2

            raw_rows: list[list[str]] = []
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                vals = _cells(lines[i])
                if len(vals) < len(headers):
                    vals += [""] * (len(headers) - len(vals))
                raw_rows.append(vals)
                i += 1

            # Optional symbol spotlight table filter (only on tables that contain ticker/symbol data).
            has_sym_col = any(h in ("symbol", "ticker") or "symbol" in h or "affected" in h for h in headers_low)
            filtered_rows = raw_rows
            if sym_filter and has_sym_col:
                pat = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(sym_filter)}(?![A-Za-z0-9_])", re.I)
                filtered_rows = [r for r in raw_rows if any(pat.search(c) for c in r)]

            if sym_filter and has_sym_col and not filtered_rows:
                out.append(f"*No rows matching `{sym_filter}` in this table.*")
                continue

            out.append("| " + " | ".join(headers) + " |")
            out.append(sep_line)
            for vals in filtered_rows:
                styled_vals = [
                    _style_table_cell(vals[idx], headers_low[idx] if idx < len(headers_low) else "", report_kind, spotlight)
                    for idx in range(len(headers))
                ]
                out.append("| " + " | ".join(styled_vals) + " |")
            continue

        # Normal line (headings, bullets, paragraphs)
        out.append(style_inline_text(line, spotlight=spotlight))
        i += 1

    return "\n".join(out)
