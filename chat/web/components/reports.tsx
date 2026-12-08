"use client";
// Interactive parts of the Reports and Options pages.
import Form from "next/form";
import { useActionState, useState, useTransition } from "react";
import { startRun, trimDatabase } from "@/app/actions";
import { Markdown } from "@/components/Markdown";
import { ResultBanner, SubmitButton } from "@/components/ui";
import { daysAgoIso, formatLocalDateTime } from "@/lib/format";
import type { ActionResult, RunSummary, TrimDbResult } from "@/lib/types";

export function RunOptionsDesk({ provider, disabled }: { provider: string; disabled: boolean }) {
  const [result, action] = useActionState(startRun, null);
  return (
    <form action={action} className="tab-stack" style={{ gap: 6 }}>
      <input type="hidden" name="mode" value="options_desk" />
      <input type="hidden" name="provider" value={provider} />
      <SubmitButton disabled={disabled} pendingText="Starting…">
        ▶ Run Options Desk
      </SubmitButton>
      <ResultBanner result={result} />
    </form>
  );
}

// GET form: picking a run navigates to /reports?run=<id> (works without JavaScript via "Open").
export function RunPicker({ runs, selectedId, report }: { runs: RunSummary[]; selectedId: string; report: string }) {
  return (
    <Form action="/reports" className="row-gap" style={{ flex: 1, minWidth: 0 }}>
      <select
        className="input"
        name="run"
        aria-label="Run"
        defaultValue={selectedId}
        onChange={(e) => e.currentTarget.form?.requestSubmit()}
      >
        {runs.map((r) => (
          <option key={r.id} value={r.id} suppressHydrationWarning>
            {formatLocalDateTime(r.started_at, r.id)} · {r.mode} · {r.provider} · {r.status}
            {r.est_cost_usd != null ? ` · $${r.est_cost_usd.toFixed(3)}` : ""}
          </option>
        ))}
      </select>
      <input type="hidden" name="report" value={report} />
      <noscript>
        <button type="submit" className="btn btn-secondary btn-sm">
          Open
        </button>
      </noscript>
    </Form>
  );
}

export function ReportViewer({ markdown, initialSymbol, initialFilter }: { markdown: string; initialSymbol: string; initialFilter: boolean }) {
  const [spotlight, setSpotlight] = useState(initialSymbol);
  const [filter, setFilter] = useState(initialFilter && Boolean(initialSymbol));
  return (
    <>
      <div className="row-gap" style={{ flexWrap: "wrap" }}>
        <input
          className="input"
          style={{ maxWidth: 240 }}
          placeholder="Spotlight ticker (e.g. GOOGL)"
          aria-label="Spotlight ticker"
          value={spotlight}
          onChange={(e) => setSpotlight(e.target.value.toUpperCase())}
        />
        <label className="toggle-lbl">
          <input type="checkbox" checked={filter} disabled={!spotlight.trim()} onChange={(e) => setFilter(e.target.checked)} />
          <span>Only rows with this ticker</span>
        </label>
      </div>
      <div className="card">
        <Markdown markdown={markdown} spotlight={spotlight} filterTables={filter} />
      </div>
    </>
  );
}

export function TrimPanel() {
  const [open, setOpen] = useState(false);
  const [beforeDate, setBeforeDate] = useState(() => daysAgoIso(30));
  const [includeRuns, setIncludeRuns] = useState(true);
  const [includeTrackRecord, setIncludeTrackRecord] = useState(false);
  const [keepLatestRun, setKeepLatestRun] = useState(true);
  const [preview, setPreview] = useState<TrimDbResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<ActionResult | null>(null);
  const [pending, startTransition] = useTransition();

  function changed<T>(set: (v: T) => void) {
    return (v: T) => {
      set(v);
      setPreview(null);
      setError(null);
    };
  }

  function submit(dryRun: boolean) {
    startTransition(async () => {
      const r = await trimDatabase({
        before_date: beforeDate,
        include_runs: includeRuns,
        include_track_record: includeTrackRecord,
        keep_latest_run: keepLatestRun,
        dry_run: dryRun,
      });
      if (!r.ok) return setError(r.error);
      if (dryRun) return setPreview(r.data ?? null);
      setPreview(null);
      setOpen(false);
      setDone(r);
    });
  }

  if (!open) {
    return (
      <>
        <button type="button" className="btn btn-secondary btn-sm" onClick={() => setOpen(true)}>
          🧹 Trim Old Data
        </button>
        <ResultBanner result={done} />
      </>
    );
  }

  return (
    <div className="card tab-stack trim-panel">
      <div className="row-between">
        <div>
          <h3 className="sub-title" style={{ margin: 0 }}>
            Trim Historical Records
          </h3>
          <p className="muted small-line" style={{ margin: "2px 0 0" }}>
            Deletes records older than the date. Holdings, watchlist, options, cash and settings are never touched.
          </p>
        </div>
        <button type="button" className="btn-icon" aria-label="Close" onClick={() => setOpen(false)}>
          ✕
        </button>
      </div>
      <div className="row-edit-grid">
        <label className="form-group">
          <span>Delete data older than</span>
          <input className="input input-sm" type="date" value={beforeDate} onChange={(e) => changed(setBeforeDate)(e.target.value)} />
        </label>
        <div className="form-group">
          <span>Presets</span>
          <div className="row-gap" style={{ flexWrap: "wrap" }}>
            {[7, 30, 60, 90].map((d) => (
              <button key={d} type="button" className="btn btn-secondary btn-sm" onClick={() => changed(setBeforeDate)(daysAgoIso(d))}>
                {d}d ago
              </button>
            ))}
          </div>
        </div>
      </div>
      <div className="row-gap" style={{ flexWrap: "wrap", gap: 14 }}>
        {(
          [
            ["Runs, reports & checklists", includeRuns, setIncludeRuns],
            ["Track record ledger (recs & scores)", includeTrackRecord, setIncludeTrackRecord],
            ["Always keep newest run", keepLatestRun, setKeepLatestRun],
          ] as const
        ).map(([label, value, set]) => (
          <label key={label} className="toggle-lbl">
            <input type="checkbox" checked={value} onChange={(e) => changed(set)(e.target.checked)} />
            <span>{label}</span>
          </label>
        ))}
      </div>
      {error && <div className="inline-error">{error}</div>}
      {preview && (
        <div className="diff-card">
          {preview.total_rows === 0 ? (
            <span className="muted">Nothing older than {preview.before_date}.</span>
          ) : (
            <span className="diff-removed">
              Will delete <strong>{preview.runs}</strong> run(s), <strong>{preview.run_reports}</strong> report(s),{" "}
              <strong>{preview.checklist_items}</strong> checklist item(s)
              {preview.include_track_record && (
                <>
                  , <strong>{preview.track_record_recs}</strong> track-record rec(s), <strong>{preview.track_record_scores}</strong> score(s)
                </>
              )}{" "}
              ({preview.total_rows} rows)
            </span>
          )}
          <div className="muted small-line">
            Remaining: {preview.remaining.runs} run(s), {preview.remaining.track_record_recs} rec(s), {preview.remaining.track_record_scores}{" "}
            score(s).
          </div>
        </div>
      )}
      <div className="row-edit-actions">
        <span className="muted small-line">Step 1: preview · Step 2: confirm</span>
        <div className="row-actions">
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            disabled={pending || !beforeDate || (!includeRuns && !includeTrackRecord)}
            onClick={() => submit(true)}
          >
            {pending && !preview ? "Checking…" : "Preview"}
          </button>
          <button
            type="button"
            className="btn btn-danger btn-sm"
            disabled={pending || !preview || preview.total_rows === 0}
            onClick={() => submit(false)}
          >
            {pending && preview ? "Trimming…" : `Confirm & Trim${preview ? ` (${preview.total_rows} rows)` : ""}`}
          </button>
        </div>
      </div>
    </div>
  );
}
