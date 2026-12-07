"""Report viewer for the Portfolio Management Crew.

    uv run streamlit run ui/app.py

Opens in your browser at http://localhost:8501. Read-only: it shows the reports in output/
and never changes them. It only accepts connections from this computer
(see .streamlit/config.toml), because the reports describe your holdings.

Where it reads from
    output/runs/<date_time>/   one folder per run (written by observability.py): that run's
                               reports, summary.md, events.jsonl and any rejected reports.
    output/*.md                reports from before run folders existed, grouped by date prefix.
"""
import json
import re
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import report_formatter as rf  # noqa: E402
from ui.styling import (  # noqa: E402
    action_badge,
    conviction_badge,
    countdown_badge,
    style_inline_text,
    style_markdown_for_streamlit,
)

OUTPUT = ROOT / "output"

# Report tabs, in reading order: (label, file name ending, styling kind).
REPORTS = [
    ("Action plan", "07_action_plan.md", "action_plan"),
    ("Risk", "06_risk.md", "risk"),
    ("Technicals", "04_technicals.md", "technicals"),
    ("Holdings", "02_holdings_fundamentals.md", "holdings"),
    ("Watchlist", "03_watchlist_screen.md", "watchlist"),
    ("Market", "01_market_context.md", "market"),
    ("Events", "events_calendar.md", "events"),
    ("Options desk", "08_options_strategies.md", "options"),
    ("Covered calls", "05_covered_calls.md", "generic"),
    ("Data snapshot", "00_data_snapshot.md", "raw"),
]
DEGRADED = "DEGRADED REPORT"
# Short names for tasks in charts.
TASK_LABELS = {
    "events_calendar_task": "Events", "market_context_task": "Market", "holdings_fundamental_review_task": "Holdings",
    "watchlist_screening_task": "Watchlist", "technical_analysis_task": "Technicals", "covered_call_task": "Covered calls",
    "options_strategy_task": "Options desk",
    "risk_assessment_task": "Risk", "portfolio_action_plan_task": "Action plan", "(plain-English reviews)": "Reviews",
}

st.set_page_config(page_title="Portfolio Advisor Reports", page_icon="📈", layout="wide")


# ---------------------------------------------------------------------------
# Finding runs
# ---------------------------------------------------------------------------
def list_runs() -> list[dict]:
    """Every run, newest first. A run is a folder in output/runs/, or a date group of loose files."""
    runs = []
    runs_dir = OUTPUT / "runs"
    if runs_dir.is_dir():
        for d in sorted((p for p in runs_dir.iterdir() if p.is_dir()), reverse=True):
            try:
                started = datetime.strptime(d.name, "%Y-%m-%d_%H%M%S")
            except ValueError:
                continue
            files = {f.name: f for f in d.glob("*.md")}
            runs.append({"key": f"run:{d.name}", "started": started, "folder": d, "files": files})

    # Loose reports in output/, only for days with no run folder (older layout). On days that
    # have run folders, output/ just holds copies of the latest run's files.
    run_days = {r["started"].strftime("%Y%m%d") for r in runs}
    loose: dict[str, dict] = {}
    for f in OUTPUT.glob("*.md") if OUTPUT.is_dir() else []:
        m = re.match(r"(\d{8})_", f.name)
        day = m.group(1) if m else "undated"
        if day not in run_days:
            loose.setdefault(day, {})[f.name] = f
    for day, files in sorted(loose.items(), reverse=True):
        started = datetime.strptime(day, "%Y%m%d") if day != "undated" else datetime.min
        runs.append({"key": f"loose:{day}", "started": started, "folder": None, "files": files})
    return runs


def find(files: dict, ending: str) -> Path | None:
    """The report whose name ends with this suffix (with or without a date prefix)."""
    for name, path in files.items():
        if name == ending or name.endswith("_" + ending):
            return path
    return None


def summary_fields(text: str) -> dict:
    """The bold 'Label: value' pairs at the top of summary.md."""
    fields = {}
    for label, value in re.findall(r"\*\*([^*:]+):\*\*\s*([^|\n]+)", text):
        fields[label.strip()] = value.strip()
    return fields


def run_label(run: dict) -> str:
    if run["folder"] is None:
        day = run["key"].split(":")[1]
        when = run["started"].strftime("%a %d %b %Y") if day != "undated" else "Undated reports"
        return f"{when} · reports in output/"
    label = run["started"].strftime("%a %d %b %Y, %H:%M")
    summary = run["folder"] / "summary.md"
    if summary.exists():
        f = summary_fields(summary.read_text())
        status = f.get("Status", "")
        icon = {"completed": "✅", "failed": "❌"}.get(status, "⚠️" if status else "")
        cost = f.get("Estimated cost", "")
        label += f" · {icon} {status}" + (f" · {cost}" if cost else "")
    else:
        label += " · in progress or interrupted"
    return label


def _matches_spotlight(text: str, spotlight: str) -> bool:
    sym = spotlight.strip().upper()
    if not sym:
        return True
    return bool(re.search(rf"(?<![A-Za-z0-9_]){re.escape(sym)}(?![A-Za-z0-9_])", text or "", re.I))


def _peel_degraded(text: str) -> tuple[list[str], str]:
    text = re.sub(r"^<!--.*?-->\s*", "", text, flags=re.S)
    if text.lstrip().startswith(f"> **{DEGRADED}**"):
        banner, _, rest = text.lstrip().partition("\n\n")
        problems = [line[4:] for line in banner.splitlines() if line.startswith("> - ")]
        return problems, rest
    return [], text


# ---------------------------------------------------------------------------
# Action Plan rich renderer (consistent across all LLMs)
# ---------------------------------------------------------------------------
def show_action_plan(path: Path, run_key: str, spotlight: str, filter_tables: bool) -> None:
    raw_text = path.read_text(encoding="utf-8", errors="replace")
    parsed = rf.parse_action_plan(raw_text, report_date=rf._date_from_filename(path))

    # 1. Degraded report warning (if any)
    if parsed["degraded_banner"]:
        problems = [ln[4:] for ln in parsed["degraded_banner"].splitlines() if ln.startswith("> - ")]
        st.warning(
            "**Degraded report.** It failed its checks on every attempt and the run continued with it. "
            "Verify anything you rely on.\n\n" + "\n".join(f"- {p}" for p in problems)
        )

    st.markdown(f"## {style_inline_text(parsed['title'], spotlight=spotlight)}")

    # 2. Top Alert Banners & Catalyst Strip
    if parsed["risk_alert"] or parsed["data_warnings"]:
        alert_lines = []
        if parsed["risk_alert"]:
            alert_lines.append(f"**Risk & Limit Alerts:** {style_inline_text(parsed['risk_alert'], spotlight=spotlight)}")
        if parsed["data_warnings"]:
            dw_styled = " · ".join(style_inline_text(w, spotlight=spotlight) for w in parsed["data_warnings"])
            alert_lines.append(f"**Data Warnings:** {dw_styled}")
        has_breach = "breach" in parsed["risk_alert"].lower()
        banner_fn = st.error if has_breach else st.warning
        banner_fn("\n\n".join(alert_lines), icon="🚨" if has_breach else "⚠️")

    key_events = [e for e in parsed["events_rows"] if e["is_key_catalyst"]]
    cat_chips = []
    for e in key_events[:5]:
        cd = countdown_badge(e["days_away"], is_overlap=e["is_overlap"])
        d_s = style_inline_text(e["date"], spotlight=spotlight)
        ev_s = style_inline_text(e["event"], spotlight=spotlight)
        cat_chips.append(f"{cd} {d_s} {ev_s}".strip())
    info_parts = []
    if cat_chips:
        info_parts.append("**Next Catalysts:** " + " &nbsp;·&nbsp; ".join(cat_chips))
    if parsed["next_review"]:
        info_parts.append(f"**Next Review:** {style_inline_text(parsed['next_review'], spotlight=spotlight)}")
    if info_parts:
        st.info("\n\n".join(info_parts), icon="📅")

    # 3. Render sections in canonical order
    sec_by_num = {s["num"]: s for s in parsed["sections"] if s["num"] is not None}
    extra_sections = [s for s in parsed["sections"] if s["num"] is None]

    # Section 1: Executive Summary
    if 1 in sec_by_num:
        st.markdown("### 1. Executive Summary")
        st.markdown(style_markdown_for_streamlit(sec_by_num[1]["body"], report_kind="action_plan", spotlight=spotlight))
        st.divider()

    # Section 2: Top Actions (Scannable Trade Cards + collapsible flat table)
    if 2 in sec_by_num:
        s2 = sec_by_num[2]
        suffix = f" {s2['suffix']}" if s2["suffix"] else ""
        st.markdown(f"### 2. Top Actions{suffix}")
        actions = parsed["top_actions"]
        if filter_tables and spotlight.strip():
            actions = [a for a in actions if _matches_spotlight(f"{a['symbol']} {a['rationale']}", spotlight)]

        if actions:
            n_cols = 2 if len(actions) != 3 else 3
            for row_start in range(0, len(actions), n_cols):
                row_items = actions[row_start : row_start + n_cols]
                cols = st.columns(n_cols)
                for col, a in zip(cols, row_items):
                    with col:
                        with st.container(border=True):
                            sym_disp = (
                                f":yellow-background[**{a['symbol']}**]"
                                if spotlight.strip().upper() == a["symbol"]
                                else f"`{a['symbol']}`"
                            )
                            st.markdown(
                                f"**#{a['priority']}** &nbsp; {sym_disp} &nbsp; {action_badge(a['action'])} &nbsp; {conviction_badge(a['conviction'])}"
                            )
                            m1, m2, m3 = st.columns(3)
                            m1.markdown(f"**Size**  \n{style_inline_text(a['size'], spotlight=spotlight)}")
                            m2.markdown(f"**Level**  \n{style_inline_text(a['level'], spotlight=spotlight)}")
                            m3.markdown(f"**Stop**  \n{style_inline_text(a['stop'], spotlight=spotlight)}")
                            if a["rationale"]:
                                st.caption(style_inline_text(a["rationale"], spotlight=spotlight))
            with st.expander("View Top Actions as flat table", expanded=False):
                st.markdown(
                    style_markdown_for_streamlit(
                        s2["body"], report_kind="action_plan", spotlight=spotlight, filter_tables=filter_tables
                    )
                )
        else:
            msg = f"No active trades matching `{spotlight.strip().upper()}`." if (filter_tables and spotlight.strip()) else "No active trades this week — Hold / Watch."
            st.caption(msg)
        st.divider()

    # Section 3: Holdings Table with Actionable-Only toggle
    if 3 in sec_by_num:
        h_left, h_right = st.columns([3, 2])
        h_left.markdown("### 3. Holdings Table")
        actionable_holdings_only = h_right.toggle(
            "Actionable only (hide Hold)", value=False, key=f"act-hold-{run_key}"
        )
        h_rows = parsed["holdings_rows"]
        if actionable_holdings_only:
            h_rows = [r for r in h_rows if r["is_actionable"]]
        if filter_tables and spotlight.strip():
            h_rows = [r for r in h_rows if _matches_spotlight(f"{r['symbol']} {r['thesis']} {r['decision']}", spotlight)]

        if h_rows:
            tbl = [
                "| Symbol | Weight | Thesis | Technical | Decision |",
                "|---|---:|---|---|---|",
            ]
            for r in h_rows:
                sym_cell = (
                    f":yellow-background[**{r['symbol']}**]"
                    if spotlight.strip().upper() == r["symbol"]
                    else f"`{r['symbol']}`"
                )
                tbl.append(
                    f"| {sym_cell} | {r['weight']} | {style_inline_text(r['thesis'], spotlight=spotlight)} "
                    f"| {style_inline_text(r['technical'], spotlight=spotlight)} "
                    f"| {style_inline_text(r['decision'], spotlight=spotlight)} |"
                )
            st.markdown("\n".join(tbl))
        else:
            st.caption("No holdings match the active filter.")
        st.divider()

    # Section 4: Watchlist Table with Actionable-Only toggle + collapsible Keep Watching
    if 4 in sec_by_num:
        w_left, w_right = st.columns([3, 2])
        w_left.markdown("### 4. Watchlist Table")
        has_keep_rows = any(not r["is_actionable"] for r in parsed["watchlist_rows"])
        actionable_watch_only = (
            w_right.toggle("Actionable only (Buy / Remove)", value=True, key=f"act-watch-{run_key}")
            if has_keep_rows
            else False
        )
        w_rows = parsed["watchlist_rows"]
        if actionable_watch_only:
            w_rows = [r for r in w_rows if r["is_actionable"]]
        if filter_tables and spotlight.strip():
            w_rows = [r for r in w_rows if _matches_spotlight(f"{r['symbol']} {r['trigger']}", spotlight)]

        if w_rows:
            tbl = [
                "| Symbol | Verdict | Entry Level | Trigger to Act |",
                "|---|---|---|---|",
            ]
            for r in w_rows:
                sym_cell = (
                    f":yellow-background[**{r['symbol']}**]"
                    if spotlight.strip().upper() == r["symbol"]
                    else f"`{r['symbol']}`"
                )
                tbl.append(
                    f"| {sym_cell} | {action_badge(r['verdict'])} "
                    f"| {style_inline_text(r['entry'], spotlight=spotlight)} "
                    f"| {style_inline_text(r['trigger'], spotlight=spotlight)} |"
                )
            st.markdown("\n".join(tbl))
        else:
            st.caption("No watchlist rows match the active filter.")

        if parsed["watchlist_keep_watching"]:
            kw = parsed["watchlist_keep_watching"]
            m_lbl = re.match(r"^\*{0,2}(Keep watching[^:]*):\*{0,2}\s*(.+)$", kw, re.I)
            label = m_lbl.group(1) if m_lbl else "Keep watching"
            rest_kw = m_lbl.group(2) if m_lbl else kw
            expanded = bool(spotlight.strip() and _matches_spotlight(rest_kw, spotlight))
            with st.expander(label, expanded=expanded):
                st.markdown(style_inline_text(rest_kw, spotlight=spotlight))
        st.divider()

    # Section 5: Covered Call Actions (compact when switched off)
    if 5 in sec_by_num:
        c5 = sec_by_num[5]["body"]
        if "switched off" in c5.lower():
            st.caption("5. Covered Call Actions: switched off for now.")
        else:
            st.markdown("### 5. Covered Call Actions")
            st.markdown(style_markdown_for_streamlit(c5, report_kind="action_plan", spotlight=spotlight, filter_tables=filter_tables))
        st.divider()

    # Section 6: Upcoming Events with Countdown & Overlap badges
    if 6 in sec_by_num:
        s6 = sec_by_num[6]
        suffix = f" {s6['suffix']}" if s6["suffix"] else ""
        st.markdown(f"### 6. Upcoming Events{suffix}")
        e_rows = parsed["events_rows"]
        if filter_tables and spotlight.strip():
            e_rows = [
                e for e in e_rows
                if _matches_spotlight(f"{e['event']} {e['affected']} {e['action']}", spotlight)
            ]
        if e_rows:
            has_aff = any(e["affected"] for e in e_rows)
            if has_aff:
                tbl = ["| When | Date | Event | Affected | Planned Action |", "|---|---|---|---|---|"]
            else:
                tbl = ["| When | Date | Event / Symbol | Planned Action |", "|---|---|---|---|"]
            for e in e_rows:
                when = countdown_badge(e["days_away"], is_overlap=e["is_overlap"]) or "—"
                d_s = style_inline_text(e["date"], spotlight=spotlight)
                ev_s = style_inline_text(e["event"], spotlight=spotlight)
                act_s = style_inline_text(e["action"], spotlight=spotlight)
                if has_aff:
                    aff_s = style_inline_text(e["affected"] or "—", spotlight=spotlight)
                    tbl.append(f"| {when} | {d_s} | {ev_s} | {aff_s} | {act_s} |")
                else:
                    tbl.append(f"| {when} | {d_s} | {ev_s} | {act_s} |")
            st.markdown("\n".join(tbl))
        else:
            st.markdown(style_markdown_for_streamlit(s6["body"], report_kind="events", spotlight=spotlight))
        st.divider()

    # Section 7: Risks and Conflicts Resolved
    if 7 in sec_by_num:
        st.markdown("### 7. Risks and Conflicts Resolved")
        st.markdown(style_markdown_for_streamlit(sec_by_num[7]["body"], report_kind="action_plan", spotlight=spotlight))
        st.divider()

    # Section 8: Real Clickable Pre-Trade Checklist with live progress counter
    if 8 in sec_by_num:
        st.markdown("### 8. Pre-Trade Checklist")
        items = parsed["checklist_items"]
        if items:
            checked_count = 0
            for idx, item in enumerate(items, 1):
                if st.checkbox(style_inline_text(item, spotlight=spotlight), key=f"chk-{run_key}-{idx}"):
                    checked_count += 1
            st.progress(checked_count / len(items), text=f"{checked_count} / {len(items)} pre-trade checks confirmed")
            if checked_count == len(items):
                st.success("All pre-trade checks confirmed — ready to place orders.", icon="✅")
        else:
            st.markdown(style_markdown_for_streamlit(sec_by_num[8]["body"], report_kind="action_plan", spotlight=spotlight))
        st.divider()

    # Section 9: Next Review & Early-Review Triggers
    if 9 in sec_by_num:
        st.markdown("### 9. Next Review & Early-Review Triggers")
        st.markdown(style_markdown_for_streamlit(sec_by_num[9]["body"], report_kind="action_plan", spotlight=spotlight))
        st.divider()

    # Section 10: Data Gaps
    if 10 in sec_by_num:
        st.markdown("### 10. Data Gaps")
        st.markdown(style_markdown_for_streamlit(sec_by_num[10]["body"], report_kind="action_plan", spotlight=spotlight))

    # Any non-standard extra sections
    for ex in extra_sections:
        st.divider()
        st.markdown(f"### {ex['heading']}")
        st.markdown(style_markdown_for_streamlit(ex["body"], report_kind="action_plan", spotlight=spotlight))

    st.divider()
    st.caption(rf.DISCLAIMER)

    # Download row: formatted Markdown + standalone HTML briefing
    dl1, dl2, _ = st.columns([1.2, 1.4, 3])
    dl1.download_button(
        "Download Markdown",
        parsed["formatted_md"].encode("utf-8"),
        file_name=path.name,
        mime="text/markdown",
        key=f"dl-md-{path}",
    )
    html_bytes = rf.render_action_plan_html(parsed["formatted_md"]).encode("utf-8")
    dl2.download_button(
        "Download HTML Briefing",
        html_bytes,
        file_name=path.with_suffix(".html").name,
        mime="text/html",
        key=f"dl-html-{path}",
    )


# ---------------------------------------------------------------------------
# Generic & cross-tab report rendering
# ---------------------------------------------------------------------------
def show_markdown(path: Path, report_kind: str, spotlight: str, filter_tables: bool) -> None:
    raw_text = path.read_text(encoding="utf-8", errors="replace")
    problems, text = _peel_degraded(raw_text)
    if problems:
        st.warning(
            "**Degraded report.** It failed its checks on every attempt and the run continued with it. "
            "Verify anything you rely on.\n\n" + "\n".join(f"- {p}" for p in problems)
        )

    if report_kind == "raw":
        st.markdown(text)
    else:
        styled = style_markdown_for_streamlit(
            text, report_kind=report_kind, spotlight=spotlight, filter_tables=filter_tables
        )
        st.markdown(styled)

    st.download_button("Download", path.read_bytes(), file_name=path.name, mime="text/markdown",
                       key=f"dl-{path}")


def show_header(run: dict) -> None:
    folder = run["folder"]
    summary = folder / "summary.md" if folder else None
    if not summary or not summary.exists():
        st.caption("No run report for these files.")
        return
    f = summary_fields(summary.read_text())
    status = f.get("Status", "unknown")
    if status == "completed":
        st.success(f"Run completed in {f.get('Duration', '?')}.")
    else:
        error = re.search(r"\*\*Error:\*\*\s*(.+?)(?:\n\n|\Z)", summary.read_text(), re.S)
        st.error(f"**Run {status}.** " + (error.group(1).strip()[:800] if error else ""))

    cols = st.columns(5)
    cols[0].metric("Duration", f.get("Duration", "–"))
    cols[1].metric("Estimated cost", f.get("Estimated cost", "–"))
    cols[2].metric("Model calls", f.get("Model calls", "–"))
    cols[3].metric("Degraded reports", f.get("Degraded reports", "0"))
    cols[4].metric("Data issues", f.get("Data issues", "0"))


# Model name (as CrewAI reports it, without the provider prefix) -> provider.
PROVIDER_OF = (("deepseek", "deepseek"), ("gpt-", "openai"), ("o1", "openai"), ("o3", "openai"), ("o4", "openai"),
               ("claude", "anthropic"), ("gemini", "gemini"))


def infer_provider(events: Path) -> str | None:
    """Provider(s) of the agents' models, from events.jsonl (older runs have no LLM provider line)."""
    found = []
    for line in events.read_text().splitlines() if events.exists() else []:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("type") != "llm_call" or e.get("task") == "(plain-English reviews)":
            continue
        model = str(e.get("model") or "").split("/")[-1].lower()
        name = next((p for prefix, p in PROVIDER_OF if model.startswith(prefix)), model or None)
        if name and name not in found:
            found.append(name)
    return ", ".join(found) or None


def show_run_report(run: dict) -> None:
    folder = run["folder"]
    summary = folder / "summary.md"
    events = folder / "events.jsonl"
    text = summary.read_text()
    if "**LLM provider:**" not in text:
        guess = infer_provider(events)
        text = re.sub(r"(\*\*Status:\*\*[^\n]*\n)",
                      lambda m: m.group(1) + f"**LLM provider:** {guess or 'not recorded'}"
                      + (" (inferred from the models used)" if guess else "") + "  \n", text, count=1)

    if events.exists():
        rows = []
        for line in events.read_text().splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get("type") == "llm_call":
                task = e.get("task") or "(other)"
                rows.append({"task": TASK_LABELS.get(task, task), "cost": e.get("est_cost_usd") or 0,
                             "tokens": (e.get("input_tokens") or 0) + (e.get("output_tokens") or 0)})
        if rows:
            df = pd.DataFrame(rows).groupby("task")[["cost", "tokens"]].sum().sort_values("cost", ascending=False)
            left, right = st.columns(2)
            left.caption("Estimated cost by task (US$)")
            left.bar_chart(df["cost"], horizontal=True)
            right.caption("Tokens by task")
            right.bar_chart(df["tokens"], horizontal=True)

    st.markdown(re.sub(r"^# Run report.*\n", "", text))

    rejected = sorted(folder.glob("rejected_*.md"))
    if rejected:
        st.subheader(f"Rejected reports ({len(rejected)})")
        st.caption("Reports that failed a check, saved with the reasons at the top.")
        for path in rejected:
            text = path.read_text()
            reasons = re.search(r"<!-- Rejected by guardrails.py:\n(.*?)\n-->", text, re.S)
            with st.expander(path.stem.replace("rejected_", "").replace("_", " ")):
                if reasons:
                    st.markdown("**Why it was rejected**\n\n" + reasons.group(1))
                st.code(re.sub(r"^<!--.*?-->\s*", "", text, flags=re.S), language="markdown")


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------
st.title("Portfolio Advisor Reports")

runs = list_runs()
if not runs:
    st.info("No reports yet. Run the crew with `crewai run`, then refresh this page.")
    st.stop()

with st.sidebar:
    st.header("Spotlight")
    spotlight = st.text_input("Ticker symbol", placeholder="e.g. GOOGL, MU, LLY",
                              help="Highlights this ticker across every report tab.").strip().upper()
    filter_tables = st.checkbox("Filter tables to symbol", value=False, disabled=not spotlight)
    st.divider()
    st.header("Runs")
    choice = st.radio("Run", runs, format_func=run_label, label_visibility="collapsed")
    st.caption(f"{len(runs)} run(s) in `output/`. Newest first.")
    if st.button("Refresh"):
        st.rerun()
    st.divider()
    st.caption("Research output, not investment advice. Verify before trading.")

st.subheader(run_label(choice))
show_header(choice)

available = [(label, find(choice["files"], ending), kind) for label, ending, kind in REPORTS]
available = [(label, path, kind) for label, path, kind in available if path]
extra = ["Run report"] if choice["folder"] and (choice["folder"] / "summary.md").exists() else []

if not available and not extra:
    st.info("This run produced no reports.")
    st.stop()

if not find(choice["files"], "07_action_plan.md") and not find(choice["files"], "08_options_strategies.md"):
    st.info("This run has no action plan; it stopped before the last task. See the Run report tab.")

tabs = st.tabs([("⚠️ " if path.read_text().lstrip().startswith(f"> **{DEGRADED}**") else "") + label
                for label, path, _ in available] + extra)
for tab, (label, path, kind) in zip(tabs, available):
    with tab:
        if kind == "action_plan":
            show_action_plan(path, choice["key"], spotlight, filter_tables)
        else:
            show_markdown(path, kind, spotlight, filter_tables)
if extra:
    with tabs[-1]:
        show_run_report(choice)
