import Link from "next/link";
import { ReportViewer, RunPicker, TrimPanel } from "@/components/reports";
import { getBootstrap, getRun } from "@/lib/backend";

const REPORTS: [string, string][] = [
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

type Search = { run?: string; report?: string; symbol?: string; filter?: string };

export default async function ReportsPage({ searchParams }: { searchParams: Promise<Search> }) {
  const [params, data] = await Promise.all([searchParams, getBootstrap()]);
  const runs = data.runs;
  const runId = runs.some((r) => r.id === params.run) ? params.run! : runs[0]?.id;
  const run = runId ? await getRun(runId) : null;

  const available = REPORTS.filter(([k]) => k === "summary" || Boolean(run?.reports?.[k]));
  const report = available.some(([k]) => k === params.report) ? params.report! : (available[0]?.[0] ?? "summary");
  const markdown =
    report === "summary" ? run?.summary_md || "*No run summary recorded.*" : (run?.reports?.[report]?.markdown ?? "");
  const symbol = (params.symbol ?? "").trim().toUpperCase();

  const href = (k: string) => {
    const q = new URLSearchParams({ run: runId ?? "", report: k });
    if (symbol) q.set("symbol", symbol);
    if (params.filter) q.set("filter", params.filter);
    return `/reports?${q}`;
  };

  return (
    <div className="tab-stack">
      <div className="card row-between">
        {runs.length > 0 ? <RunPicker runs={runs} selectedId={runId ?? ""} report={report} /> : <span className="muted">No runs yet.</span>}
        <div className="row-actions">
          {run?.reports?.action_plan && (
            <a
              className="btn btn-secondary btn-sm"
              href={`/api/backend/api/runs/${encodeURIComponent(run.id)}/action-plan.html`}
              target="_blank"
              rel="noreferrer"
            >
              ⬇ HTML Briefing
            </a>
          )}
          <TrimPanel />
        </div>
      </div>

      {run && (
        <>
          <nav className="chip-scroll" aria-label="Reports">
            {available.map(([k, label]) => (
              <Link
                key={k}
                href={href(k)}
                scroll={false}
                className={`tab-pill ${report === k ? "active" : ""}`}
                aria-current={report === k ? "page" : undefined}
              >
                {run.reports?.[k]?.is_degraded ? "⚠️ " : ""}
                {label}
              </Link>
            ))}
          </nav>
          {/* Same component across report tabs, so a typed spotlight ticker carries over. */}
          <ReportViewer markdown={markdown} initialSymbol={symbol} initialFilter={params.filter === "1"} />
        </>
      )}
    </div>
  );
}
