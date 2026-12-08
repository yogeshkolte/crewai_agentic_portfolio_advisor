import Link from "next/link";
import { Inline, actionBadgeClass, convictionBadgeClass } from "@/components/Markdown";
import { Checklist, RemoveFromWatchlist, RunAdvisor } from "@/components/plan";
import { LocalTime } from "@/components/ui";
import { getBootstrap } from "@/lib/backend";
import { isActive, type ParsedActionPlan, type RunSummary } from "@/lib/types";

const spotlightHref = (symbol: string) => `/reports?symbol=${encodeURIComponent(symbol)}&filter=1`;

function convictionLabel(c: string): string {
  return c === "H" ? "HIGH" : c === "M" ? "MED" : c;
}

function RunMeta({ run }: { run: RunSummary }) {
  return (
    <div className="meta-row">
      <span className="badge badge-blue">{run.provider}</span>
      {run.started_at && (
        <span className="muted">
          <LocalTime iso={run.started_at} />
        </span>
      )}
      {run.duration_sec != null && <span className="muted">{Math.round(run.duration_sec)}s</span>}
      {run.est_cost_usd != null && <span className="muted">${run.est_cost_usd.toFixed(3)}</span>}
      <a className="link-btn" href={`/api/backend/api/runs/${encodeURIComponent(run.id)}/action-plan.html`} target="_blank" rel="noreferrer">
        HTML Briefing ↗
      </a>
    </div>
  );
}

function Alerts({ plan }: { plan: ParsedActionPlan }) {
  return (
    <>
      {plan.degraded_banner && (
        <div className="alert-banner alert-warn">
          <strong>Degraded report</strong>: one or more checks failed on the last attempt. Verify numbers before trading.
        </div>
      )}
      {(plan.risk_alert || plan.data_warnings.length > 0) && (
        <div className={`alert-banner ${plan.risk_alert.toLowerCase().includes("breach") ? "alert-danger" : "alert-warn"}`}>
          {plan.risk_alert && (
            <div>
              <strong>Risk &amp; Limits:</strong> <Inline text={plan.risk_alert} />
            </div>
          )}
          {plan.data_warnings.length > 0 && (
            <div style={{ marginTop: 4 }}>
              <strong>Data Warnings:</strong> <Inline text={plan.data_warnings.join(" · ")} />
            </div>
          )}
        </div>
      )}
    </>
  );
}

function Catalysts({ plan }: { plan: ParsedActionPlan }) {
  const events = plan.events_rows.filter((e) => e.is_key_catalyst).slice(0, 6);
  if (!events.length) return null;
  return (
    <div className="catalyst-strip">
      <div className="strip-label">Next Catalysts</div>
      <div className="chip-scroll">
        {events.map((ev, i) => (
          <span key={i} className="catalyst-chip">
            {ev.days_away != null && (
              <span className={`badge ${ev.days_away <= 3 ? "badge-orange" : "badge-blue"}`}>
                {ev.days_away === 0 ? "TODAY" : `${ev.days_away}D`}
              </span>
            )}
            {ev.is_overlap && <span className="badge badge-red">OVERLAP</span>}
            <Inline text={ev.event} />
          </span>
        ))}
      </div>
      {plan.next_review && (
        <div className="muted small-line" style={{ marginTop: 6 }}>
          <strong>Next Review:</strong> <Inline text={plan.next_review} />
        </div>
      )}
    </div>
  );
}

function TopActions({ plan }: { plan: ParsedActionPlan }) {
  return (
    <section>
      <h3 className="sub-title">Top Actions ({plan.top_actions.length})</h3>
      {plan.top_actions.length === 0 ? (
        <div className="card muted">No active trades this week: Hold / Watch.</div>
      ) : (
        <div className="trade-cards">
          {plan.top_actions.map((a, idx) => (
            <div key={idx} className="trade-card">
              <div className="tc-top">
                <span className="muted">#{a.priority}</span>
                <Link className="ticker-btn" href={spotlightHref(a.symbol)}>
                  {a.symbol}
                </Link>
                <span className={actionBadgeClass(a.action)}>{a.action.toUpperCase()}</span>
                <span className={`${convictionBadgeClass(a.conviction)} ml-auto`}>{convictionLabel(a.conviction)}</span>
              </div>
              <div className="tc-grid">
                {(
                  [
                    ["Size", a.size],
                    ["Level", a.level],
                    ["Stop", a.stop],
                  ] as const
                ).map(([label, value]) => (
                  <div key={label}>
                    <div className="tc-lbl">{label}</div>
                    <div className="tc-val">
                      <Inline text={value} />
                    </div>
                  </div>
                ))}
              </div>
              <p className="tc-why">
                <Inline text={a.rationale} />
              </p>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

function HoldingsDecisions({ plan, actionableOnly }: { plan: ParsedActionPlan; actionableOnly: boolean }) {
  if (!plan.holdings_rows.length) return null;
  const rows = plan.holdings_rows.filter((h) => !actionableOnly || h.is_actionable);
  return (
    <section className="card">
      <div className="row-between">
        <h3 className="sub-title" style={{ margin: 0 }}>
          Holdings Decisions
        </h3>
        <Link className="link-btn" href={actionableOnly ? "/plan" : "/plan?actionable=1"} scroll={false}>
          {actionableOnly ? "Show all" : "Actionable only"}
        </Link>
      </div>
      <div className="compact-rows">
        {rows.map((h) => (
          <Link key={h.symbol} className="compact-row" href={spotlightHref(h.symbol)}>
            <div className="row-between">
              <div>
                <code className="pill-ticker">{h.symbol}</code> <span className="muted">{h.weight}</span>
              </div>
              <div>
                <Inline text={h.decision} />
              </div>
            </div>
            <div className="muted small-line">
              <Inline text={h.thesis} />
            </div>
          </Link>
        ))}
      </div>
    </section>
  );
}

export default async function PlanPage({ searchParams }: { searchParams: Promise<{ actionable?: string }> }) {
  const [{ actionable }, data] = await Promise.all([searchParams, getBootstrap()]);
  const run = data.latest_plan_run;
  const plan = run?.reports?.action_plan?.parsed ?? null;
  const removals = (plan?.watchlist_rows ?? []).filter((r) => r.verdict.toLowerCase().includes("remove")).map((r) => r.symbol);

  return (
    <div className="tab-stack">
      <div className="section-head">
        <div>
          <h2 className="page-title">{plan?.title || "Portfolio Action Plan"}</h2>
          {run && <RunMeta run={run} />}
        </div>
        <RunAdvisor defaultProvider={data.settings.model_provider} disabled={data.runs.some(isActive)} />
      </div>

      {!plan ? (
        <div className="card muted">
          No completed Action Plan yet. Press <strong>Run Advisor</strong> to generate your first plan.
        </div>
      ) : (
        <>
          <Alerts plan={plan} />
          <Catalysts plan={plan} />
          <TopActions plan={plan} />
          {run?.checklist && run.checklist.length > 0 && <Checklist runId={run.id} items={run.checklist} />}
          <HoldingsDecisions plan={plan} actionableOnly={actionable === "1"} />
          {removals.length > 0 && (
            <section className="card">
              <div className="row-between">
                <div>
                  <h3 className="sub-title" style={{ margin: 0 }}>
                    Recommended Watchlist Removals
                  </h3>
                  <div className="muted small-line">{removals.join(", ")}</div>
                </div>
                <RemoveFromWatchlist symbols={removals} />
              </div>
            </section>
          )}
        </>
      )}
    </div>
  );
}
