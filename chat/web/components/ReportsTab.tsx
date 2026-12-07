"use client";

import { useEffect, useState } from "react";
import { api } from "./api";
import { MarkdownView } from "./MarkdownView";
import type { RunSummary } from "./types";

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

type Props = {
  runs: RunSummary[];
  initialSpotlight?: string;
};

export function ReportsTab({ runs, initialSpotlight = "" }: Props) {
  const [selectedRunId, setSelectedRunId] = useState(runs[0]?.id ?? "");
  const [detail, setDetail] = useState<RunSummary | null>(null);
  const [activeKey, setActiveKey] = useState("action_plan");
  const [spotlight, setSpotlight] = useState(initialSpotlight);
  const [filterTables, setFilterTables] = useState(Boolean(initialSpotlight));

  useEffect(() => {
    if (initialSpotlight) {
      setSpotlight(initialSpotlight);
      setFilterTables(true);
    }
  }, [initialSpotlight]);

  useEffect(() => {
    if (!selectedRunId && runs[0]?.id) {
      setSelectedRunId(runs[0].id);
    }
  }, [runs, selectedRunId]);

  useEffect(() => {
    if (!selectedRunId) return;
    api.getRun(selectedRunId).then((res) => {
      setDetail(res.run);
      const keys = Object.keys(res.run.reports || {});
      if (keys.length && !keys.includes(activeKey) && activeKey !== "summary") {
        setActiveKey(keys[0]);
      }
    });
  }, [selectedRunId]);

  const availableTabs = REPORT_TABS.filter(([k]) => k === "summary" || Boolean(detail?.reports?.[k]));
  const currentMd =
    activeKey === "summary" ? detail?.summary_md || "*No run summary recorded.*" : detail?.reports?.[activeKey]?.markdown || "";

  return (
    <div className="tab-stack">
      <div className="card">
        <div className="reports-controls">
          <select className="input" value={selectedRunId} onChange={(e) => setSelectedRunId(e.target.value)}>
            {runs.map((r) => (
              <option key={r.id} value={r.id}>
                {(r.started_at || r.id).slice(0, 16).replace("T", " ")} · {r.mode} · {r.provider} · {r.status}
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
          {detail?.reports?.action_plan && (
            <a className="btn btn-secondary btn-sm" href={api.htmlBriefingUrl(detail.id)} target="_blank" rel="noreferrer">
              ⬇ HTML Briefing
            </a>
          )}
        </div>
      </div>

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
