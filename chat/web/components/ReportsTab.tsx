"use client";

import { useEffect, useState } from "react";
import { api, formatLocalDateTime } from "./api";
import { MarkdownView } from "./MarkdownView";
import type { RunSummary, TrimDbResult } from "./types";

const REPORT_TABS: [string, string][] = [
  ["action_plan", "Action Plan"],
  ["options", "Options Desk"],
  ["risk", "Risk"],
  ["technicals", "Technicals"],
  ["holdings", "Holdings"],
  ["watchlist", "Watchlist"],
  ["market", "Market"],
  ["events", "Events"],
  ["summary", "Run Summary"],
];

function daysAgoIso(days: number): string {
  const d = new Date();
  d.setDate(d.getDate() - days);
  return d.toISOString().slice(0, 10);
}

type Props = {
  runs: RunSummary[];
  initialSpotlight?: string;
  onRefresh: () => void;
};

export function ReportsTab({ runs, initialSpotlight = "", onRefresh }: Props) {
  const [selectedRunId, setSelectedRunId] = useState(runs[0]?.id ?? "");
  const [detail, setDetail] = useState<RunSummary | null>(null);
  const [activeKey, setActiveKey] = useState("action_plan");
  const [spotlight, setSpotlight] = useState(initialSpotlight);
  const [filterTables, setFilterTables] = useState(Boolean(initialSpotlight));

  // Database trim panel state
  const [showTrim, setShowTrim] = useState(false);
  const [beforeDate, setBeforeDate] = useState(() => daysAgoIso(30));
  const [includeRuns, setIncludeRuns] = useState(true);
  const [includeTrackRecord, setIncludeTrackRecord] = useState(false);
  const [keepLatestRun, setKeepLatestRun] = useState(true);
  const [trimPreview, setTrimPreview] = useState<TrimDbResult | null>(null);
  const [trimBusy, setTrimBusy] = useState(false);
  const [trimErr, setTrimErr] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  useEffect(() => {
    if (initialSpotlight) {
      setSpotlight(initialSpotlight);
      setFilterTables(true);
    }
  }, [initialSpotlight]);

  useEffect(() => {
    if ((!selectedRunId || !runs.some((r) => r.id === selectedRunId)) && runs[0]?.id) {
      setSelectedRunId(runs[0].id);
    } else if (runs.length === 0) {
      setSelectedRunId("");
      setDetail(null);
    }
  }, [runs, selectedRunId]);

  useEffect(() => {
    if (!selectedRunId) return;
    api
      .getRun(selectedRunId)
      .then((res) => {
        setDetail(res.run);
        const keys = Object.keys(res.run.reports || {});
        if (keys.length && !keys.includes(activeKey) && activeKey !== "summary") {
          setActiveKey(keys[0]);
        }
      })
      .catch(() => {
        setDetail(null);
      });
  }, [selectedRunId]);

  function resetPreview() {
    setTrimPreview(null);
    setTrimErr(null);
  }

  async function runTrim(dryRun: boolean) {
    setTrimBusy(true);
    setTrimErr(null);
    try {
      const res = await api.trimDatabase({
        before_date: beforeDate,
        include_runs: includeRuns,
        include_track_record: includeTrackRecord,
        keep_latest_run: keepLatestRun,
        dry_run: dryRun,
      });
      if (dryRun) {
        setTrimPreview(res);
      } else {
        setTrimPreview(null);
        setShowTrim(false);
        setToast(
          `Trimmed ${res.runs} run(s), ${res.run_reports} report(s), ${res.checklist_items} checklist item(s)` +
            (res.track_record_recs || res.track_record_scores
              ? `, ${res.track_record_recs} track-record rec(s), ${res.track_record_scores} score(s)`
              : "") +
            ` older than ${res.before_date}.`
        );
        onRefresh();
      }
    } catch (err) {
      setTrimErr(err instanceof Error ? err.message : String(err));
    } finally {
      setTrimBusy(false);
    }
  }

  const availableTabs = REPORT_TABS.filter(([k]) => k === "summary" || Boolean(detail?.reports?.[k]));
  const currentMd =
    activeKey === "summary" ? detail?.summary_md || "*No run summary recorded.*" : detail?.reports?.[activeKey]?.markdown || "";

  return (
    <div className="tab-stack">
      {toast && (
        <div className="toast-bar">
          <span>{toast}</span>
          <button className="btn-icon" onClick={() => setToast(null)}>✕</button>
        </div>
      )}

      <div className="card">
        <div className="reports-controls">
          <select className="input" value={selectedRunId} onChange={(e) => setSelectedRunId(e.target.value)}>
            {runs.map((r) => (
              <option key={r.id} value={r.id}>
                {formatLocalDateTime(r.started_at, r.id)} · {r.mode} · {r.provider} · {r.status}
                {r.est_cost_usd != null ? ` · $${r.est_cost_usd.toFixed(3)}` : ""}
              </option>
            ))}
          </select>
          <input
            className="input"
            placeholder="Spotlight ticker (e.g. GOOGL)"
            value={spotlight}
            onChange={(e) => setSpotlight(e.target.value.toUpperCase())}
          />
          <label className="toggle-lbl">
            <input type="checkbox" checked={filterTables} disabled={!spotlight.trim()} onChange={(e) => setFilterTables(e.target.checked)} />
            <span>Filter tables</span>
          </label>
          <div className="row-actions">
            {detail?.reports?.action_plan && (
              <a className="btn btn-secondary btn-sm" href={api.htmlBriefingUrl(detail.id)} target="_blank" rel="noreferrer">
                ⬇ HTML Briefing
              </a>
            )}
            <button
              type="button"
              className={`btn btn-sm ${showTrim ? "btn-primary" : "btn-secondary"}`}
              onClick={() => {
                setShowTrim(!showTrim);
                resetPreview();
              }}
            >
              🧹 Trim Old Data
            </button>
          </div>
        </div>
      </div>

      {showTrim && (
        <div className="card tab-stack" style={{ borderColor: "var(--accent)" }}>
          <div className="row-between">
            <div>
              <h3 className="sub-title" style={{ margin: 0 }}>Trim Historical Database Records</h3>
              <p className="muted small-line" style={{ margin: "2px 0 0" }}>
                Deletes records strictly older than the selected date. Live portfolio, watchlist, options, cash, and settings are never modified.
              </p>
            </div>
            <button className="btn-icon" onClick={() => setShowTrim(false)}>✕</button>
          </div>

          <div className="row-edit-grid">
            <label className="form-group">
              <span>Delete data older than</span>
              <input
                className="input input-sm"
                type="date"
                value={beforeDate}
                onChange={(e) => {
                  setBeforeDate(e.target.value);
                  resetPreview();
                }}
              />
            </label>
            <div className="form-group">
              <span>Quick presets</span>
              <div className="row-gap" style={{ flexWrap: "wrap" }}>
                {[7, 30, 60, 90].map((d) => (
                  <button
                    key={d}
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => {
                      setBeforeDate(daysAgoIso(d));
                      resetPreview();
                    }}
                  >
                    {d}d ago
                  </button>
                ))}
              </div>
            </div>
          </div>

          <div className="row-gap" style={{ flexWrap: "wrap", gap: 14 }}>
            <label className="toggle-lbl">
              <input
                type="checkbox"
                checked={includeRuns}
                onChange={(e) => {
                  setIncludeRuns(e.target.checked);
                  resetPreview();
                }}
              />
              <span>Runs, reports &amp; checklists</span>
            </label>
            <label className="toggle-lbl">
              <input
                type="checkbox"
                checked={includeTrackRecord}
                onChange={(e) => {
                  setIncludeTrackRecord(e.target.checked);
                  resetPreview();
                }}
              />
              <span>Track record ledger (recs &amp; scores)</span>
            </label>
            <label className="toggle-lbl">
              <input
                type="checkbox"
                checked={keepLatestRun}
                onChange={(e) => {
                  setKeepLatestRun(e.target.checked);
                  resetPreview();
                }}
              />
              <span>Always keep newest run</span>
            </label>
          </div>

          {trimErr && <div className="inline-error">{trimErr}</div>}

          {trimPreview && (
            <div className="diff-card">
              <div className="diff-row">
                <strong>Preview (&lt; {trimPreview.before_date}):</strong>
                {trimPreview.total_rows === 0 ? (
                  <span className="muted">No historical records older than {trimPreview.before_date} match.</span>
                ) : (
                  <span className="diff-removed">
                    Will delete <strong>{trimPreview.runs}</strong> run(s),{" "}
                    <strong>{trimPreview.run_reports}</strong> report(s),{" "}
                    <strong>{trimPreview.checklist_items}</strong> checklist item(s)
                    {trimPreview.include_track_record && (
                      <>
                        , <strong>{trimPreview.track_record_recs}</strong> track-record rec(s),{" "}
                        <strong>{trimPreview.track_record_scores}</strong> watchlist score(s)
                      </>
                    )}
                    {" "}({trimPreview.total_rows} total rows)
                  </span>
                )}
              </div>
              <div className="muted small-line">
                Remaining after trim: {trimPreview.remaining.runs} run(s), {trimPreview.remaining.track_record_recs} track-record rec(s), {trimPreview.remaining.track_record_scores} score(s).
              </div>
            </div>
          )}

          <div className="row-edit-actions">
            <span className="muted small-line">Step 1: Preview counts · Step 2: Confirm deletion</span>
            <div className="row-actions">
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={trimBusy || !beforeDate || (!includeRuns && !includeTrackRecord)}
                onClick={() => runTrim(true)}
              >
                {trimBusy && !trimPreview ? "Checking…" : "Preview"}
              </button>
              <button
                type="button"
                className="btn btn-danger btn-sm"
                disabled={trimBusy || !trimPreview || trimPreview.total_rows === 0}
                onClick={() => runTrim(false)}
              >
                {trimBusy && trimPreview ? "Trimming…" : `Confirm & Trim${trimPreview ? ` (${trimPreview.total_rows} rows)` : ""}`}
              </button>
            </div>
          </div>
        </div>
      )}

      <div className="chip-scroll">
        {availableTabs.map(([k, label]) => (
          <button key={k} className={`tab-pill ${activeKey === k ? "active" : ""}`} onClick={() => setActiveKey(k)}>
            {detail?.reports?.[k]?.is_degraded ? "⚠️ " : ""}
            {label}
          </button>
        ))}
      </div>

      <div className="card">
        {detail ? (
          <MarkdownView markdown={currentMd} spotlight={spotlight} filterTables={filterTables} />
        ) : (
          <p className="muted">Select a run to view its reports.</p>
        )}
      </div>
    </div>
  );
}
