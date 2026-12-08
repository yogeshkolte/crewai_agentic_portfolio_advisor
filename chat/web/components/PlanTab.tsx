"use client";

import { useState } from "react";
import { api, formatLocalDateTime } from "./api";
import { actionBadgeClass, convictionBadgeClass, renderInline } from "./MarkdownView";
import type { AppSettings, RunSummary } from "./types";

type Props = {
  run: RunSummary | null;
  activeRun: RunSummary | null;
  settings: AppSettings | null;
  onRefresh: () => void;
  onRunStarted: (run: RunSummary) => void;
  onJumpToSymbol: (symbol: string) => void;
};

export function PlanTab({ run, activeRun, settings, onRefresh, onRunStarted, onJumpToSymbol }: Props) {
  const [showRunModal, setShowRunModal] = useState(false);
  const [runMode, setRunMode] = useState<"full_crew" | "options_desk">("full_crew");
  const [provider, setProvider] = useState(settings?.model_provider || "gemini");
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const [actionableHoldingsOnly, setActionableHoldingsOnly] = useState(false);

  const planReport = run?.reports?.action_plan;
  const parsed = planReport?.parsed ?? null;
  const checklist = run?.checklist ?? [];
  const checkedCount = checklist.filter((c) => c.checked).length;

  async function triggerRun() {
    setBusy(true);
    try {
      const res = await api.startRun(runMode, provider);
      setShowRunModal(false);
      onRunStarted(res.run);
      setToast(`Started ${runMode === "full_crew" ? "Full Portfolio Review" : "Options Desk"} (${provider}).`);
    } catch (e) {
      setToast(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function toggleCheck(idx: number, next: boolean) {
    if (!run) return;
    try {
      await api.toggleChecklist(run.id, idx, next);
      onRefresh();
    } catch (e) {
      setToast(e instanceof Error ? e.message : String(e));
    }
  }

  async function applyRemovals(symbols: string[]) {
    if (!symbols.length) return;
    setBusy(true);
    try {
      const res = await api.batchDeleteWatchlist(symbols);
      setToast(`Removed ${res.removed.length} ticker(s) from Watchlist: ${res.removed.join(", ") || "already removed"}.`);
      onRefresh();
    } catch (e) {
      setToast(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  const removalSymbols = (parsed?.watchlist_rows || [])
    .filter((r) => r.verdict.toLowerCase().includes("remove"))
    .map((r) => r.symbol);

  return (
    <div className="tab-stack">
      <div className="section-head">
        <div>
          <h2 className="page-title">{parsed?.title || "Portfolio Action Plan"}</h2>
          {run && (
            <div className="meta-row">
              <span className="badge badge-blue">{run.provider}</span>
              {run.started_at && <span className="muted">{formatLocalDateTime(run.started_at)}</span>}
              {run.duration_sec != null && <span className="muted">{Math.round(run.duration_sec)}s</span>}
              {run.est_cost_usd != null && <span className="muted">${run.est_cost_usd.toFixed(3)}</span>}
              <a className="link-btn" href={api.htmlBriefingUrl(run.id)} target="_blank" rel="noreferrer">
                HTML Briefing ↗
              </a>
            </div>
          )}
        </div>
        <button className="btn btn-primary" onClick={() => setShowRunModal(true)}>
          ▶ Run Advisor
        </button>
      </div>

      {toast && (
        <div className="toast-bar">
          <span>{toast}</span>
          <button className="btn-icon" onClick={() => setToast(null)}>✕</button>
        </div>
      )}

      {activeRun && ["queued", "fetching", "running"].includes(activeRun.status) && (
        <div className="alert-banner alert-info">
          <div className="row-between">
            <strong>
              <span className="spinner-sm" /> Running {activeRun.mode === "options_desk" ? "Options Desk" : "Full Review"} (
              {activeRun.provider})
            </strong>
            <span className="badge badge-blue">{activeRun.status.toUpperCase()}</span>
          </div>
          <div className="muted" style={{ marginTop: 4 }}>{activeRun.current_step}</div>
        </div>
      )}

      {!parsed && (
        <div className="card">
          <p className="muted">No completed Action Plan found yet. Tap <strong>Run Advisor</strong> to generate your first plan.</p>
        </div>
      )}

      {parsed && (
        <>
          {parsed.degraded_banner && (
            <div className="alert-banner alert-warn">
              <strong>Degraded Report</strong> — one or more checks failed on final attempt. Verify numbers before trading.
            </div>
          )}

          {(parsed.risk_alert || parsed.data_warnings.length > 0) && (
            <div className={`alert-banner ${parsed.risk_alert.toLowerCase().includes("breach") ? "alert-danger" : "alert-warn"}`}>
              {parsed.risk_alert && (
                <div>
                  <strong>Risk &amp; Limits:</strong> {renderInline(parsed.risk_alert)}
                </div>
              )}
              {parsed.data_warnings.length > 0 && (
                <div style={{ marginTop: 4 }}>
                  <strong>Data Warnings:</strong> {renderInline(parsed.data_warnings.join(" · "))}
                </div>
              )}
            </div>
          )}

          {parsed.events_rows.some((e) => e.is_key_catalyst) && (
            <div className="catalyst-strip">
              <div className="strip-label">Next Catalysts</div>
              <div className="chip-scroll">
                {parsed.events_rows
                  .filter((e) => e.is_key_catalyst)
                  .slice(0, 6)
                  .map((ev, i) => (
                    <span key={i} className="catalyst-chip">
                      {ev.days_away != null && (
                        <span className={`badge ${ev.days_away <= 3 ? "badge-orange" : "badge-blue"}`}>
                          {ev.days_away === 0 ? "TODAY" : `${ev.days_away}D`}
                        </span>
                      )}
                      {ev.is_overlap && <span className="badge badge-red">OVERLAP</span>}
                      <span>{renderInline(ev.event)}</span>
                    </span>
                  ))}
              </div>
              {parsed.next_review && (
                <div className="muted" style={{ marginTop: 6, fontSize: "0.82rem" }}>
                  <strong>Next Review:</strong> {renderInline(parsed.next_review)}
                </div>
              )}
            </div>
          )}

          {/* Top Actions Trade Cards */}
          <section>
            <h3 className="sub-title">Top Actions ({parsed.top_actions.length})</h3>
            {parsed.top_actions.length === 0 ? (
              <div className="card muted">No active trades this week — Hold / Watch.</div>
            ) : (
              <div className="trade-cards">
                {parsed.top_actions.map((a, idx) => (
                  <div key={idx} className="trade-card">
                    <div className="tc-top">
                      <span className="muted">#{a.priority}</span>
                      <button className="ticker-btn" onClick={() => onJumpToSymbol(a.symbol)}>
                        {a.symbol}
                      </button>
                      <span className={actionBadgeClass(a.action)}>{a.action.toUpperCase()}</span>
                      <span className={`${convictionBadgeClass(a.conviction)} ml-auto`}>
                        {a.conviction === "H" ? "HIGH" : a.conviction === "M" ? "MED" : a.conviction}
                      </span>
                    </div>
                    <div className="tc-grid">
                      <div>
                        <div className="tc-lbl">Size</div>
                        <div className="tc-val">{renderInline(a.size)}</div>
                      </div>
                      <div>
                        <div className="tc-lbl">Level</div>
                        <div className="tc-val">{renderInline(a.level)}</div>
                      </div>
                      <div>
                        <div className="tc-lbl">Stop</div>
                        <div className="tc-val">{renderInline(a.stop)}</div>
                      </div>
                    </div>
                    <p className="tc-why">{renderInline(a.rationale)}</p>
                  </div>
                ))}
              </div>
            )}
          </section>

          {/* Persisted Interactive Pre-Trade Checklist */}
          {checklist.length > 0 && (
            <section className="card">
              <div className="row-between">
                <h3 className="sub-title" style={{ margin: 0 }}>Pre-Trade Checklist</h3>
                <span className={`badge ${checkedCount === checklist.length ? "badge-green" : "badge-blue"}`}>
                  {checkedCount} / {checklist.length}
                </span>
              </div>
              <div className="progress-track">
                <div className="progress-fill" style={{ width: `${(checkedCount / checklist.length) * 100}%` }} />
              </div>
              <div className="checklist-list">
                {checklist.map((item) => (
                  <label key={item.index} className={`check-row ${item.checked ? "checked" : ""}`}>
                    <input
                      type="checkbox"
                      checked={item.checked}
                      onChange={(e) => toggleCheck(item.index, e.target.checked)}
                    />
                    <span>{renderInline(item.label)}</span>
                  </label>
                ))}
              </div>
              {checkedCount === checklist.length && (
                <div className="alert-banner alert-success" style={{ marginTop: 10 }}>
                  All pre-trade checks confirmed — ready to place orders.
                </div>
              )}
            </section>
          )}

          {/* Actionable Holdings & Watchlist Summary */}
          {parsed.holdings_rows.length > 0 && (
            <section className="card">
              <div className="row-between">
                <h3 className="sub-title" style={{ margin: 0 }}>Holdings Decisions</h3>
                <label className="toggle-lbl">
                  <input
                    type="checkbox"
                    checked={actionableHoldingsOnly}
                    onChange={(e) => setActionableHoldingsOnly(e.target.checked)}
                  />
                  <span>Actionable only</span>
                </label>
              </div>
              <div className="compact-rows">
                {parsed.holdings_rows
                  .filter((h) => !actionableHoldingsOnly || h.is_actionable)
                  .map((h) => (
                    <div key={h.symbol} className="compact-row" onClick={() => onJumpToSymbol(h.symbol)}>
                      <div className="row-between">
                        <div>
                          <code className="pill-ticker">{h.symbol}</code>{" "}
                          <span className="muted">{h.weight}</span>
                        </div>
                        <div>{renderInline(h.decision)}</div>
                      </div>
                      <div className="muted small-line">{renderInline(h.thesis)}</div>
                    </div>
                  ))}
              </div>
            </section>
          )}

          {removalSymbols.length > 0 && (
            <section className="card">
              <div className="row-between">
                <div>
                  <h3 className="sub-title" style={{ margin: 0 }}>Recommended Watchlist Removals</h3>
                  <div className="muted small-line">{removalSymbols.join(", ")}</div>
                </div>
                <button className="btn btn-danger btn-sm" disabled={busy} onClick={() => applyRemovals(removalSymbols)}>
                  Remove All ({removalSymbols.length})
                </button>
              </div>
            </section>
          )}
        </>
      )}

      {/* Run Advisor Modal */}
      {showRunModal && (
        <div className="modal-backdrop" role="dialog" aria-modal="true">
          <div className="modal-sheet">
            <div className="modal-head">
              <h3>Run Portfolio Advisor</h3>
              <button className="btn-icon" onClick={() => setShowRunModal(false)}>✕</button>
            </div>
            <div className="form-group">
              <label>Mode</label>
              <div className="segmented">
                <button
                  type="button"
                  className={runMode === "full_crew" ? "seg-btn active" : "seg-btn"}
                  onClick={() => setRunMode("full_crew")}
                >
                  Full Portfolio (~5–10m)
                </button>
                <button
                  type="button"
                  className={runMode === "options_desk" ? "seg-btn active" : "seg-btn"}
                  onClick={() => setRunMode("options_desk")}
                >
                  Options Desk (~1m)
                </button>
              </div>
            </div>
            <div className="form-group">
              <label>Model Provider</label>
              <select className="input" value={provider} onChange={(e) => setProvider(e.target.value)}>
                <option value="deepseek">DeepSeek (Economical — ~$0.15–$0.19 off-peak)</option>
                <option value="gemini">Gemini 4 (Balanced — ~$1.10/full, ~$0.14/options)</option>
                <option value="openai">OpenAI (GPT-5)</option>
                <option value="anthropic">Anthropic (Claude)</option>
              </select>
            </div>
            <div className="modal-actions">
              <button className="btn btn-secondary" onClick={() => setShowRunModal(false)}>Cancel</button>
              <button className="btn btn-primary" disabled={busy} onClick={triggerRun}>
                {busy ? "Launching…" : "Start Run"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
