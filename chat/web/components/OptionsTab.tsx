"use client";

import { useState } from "react";
import { api } from "./api";
import { BulkImportModal } from "./BulkImportModal";
import { MarkdownView } from "./MarkdownView";
import type { OptionsItem, RunSummary } from "./types";

type Props = {
  items: OptionsItem[];
  latestOptionsRun: RunSummary | null;
  defaultProvider: string;
  onRefresh: () => void;
  onRunStarted: (run: RunSummary) => void;
};

export function OptionsTab({ items, latestOptionsRun, defaultProvider, onRefresh, onRunStarted }: Props) {
  const [sym, setSym] = useState("");
  const [bias, setBias] = useState("");
  const [maxRisk, setMaxRisk] = useState("");
  const [dte, setDte] = useState("");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [showImport, setShowImport] = useState(false);
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState<string | null>(null);

  function toggle(s: string) {
    const next = new Set(selected);
    if (next.has(s)) next.delete(s);
    else next.add(s);
    setSelected(next);
  }

  async function addOne(e: React.FormEvent) {
    e.preventDefault();
    try {
      await api.batchAddOptions([
        {
          symbol: sym.trim().toUpperCase(),
          bias,
          max_risk: maxRisk.trim(),
          target_dte: dte ? Number(dte) : null,
        },
      ]);
      setSym(""); setBias(""); setMaxRisk(""); setDte("");
      setToast("Options ticker saved.");
      onRefresh();
    } catch (err) {
      setToast(err instanceof Error ? err.message : String(err));
    }
  }

  async function deleteSelected() {
    const syms = [...selected];
    if (!syms.length) return;
    await api.batchDeleteOptions(syms);
    setSelected(new Set());
    setToast(`Deleted ${syms.length} ticker(s) from Options Desk.`);
    onRefresh();
  }

  async function runDesk() {
    setBusy(true);
    try {
      const res = await api.startRun("options_desk", defaultProvider);
      onRunStarted(res.run);
      setToast(`Options Strategy Desk started (${defaultProvider}).`);
    } catch (err) {
      setToast(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  const optionsReport = latestOptionsRun?.reports?.options?.markdown;

  return (
    <div className="tab-stack">
      <div className="section-head">
        <div>
          <h2 className="page-title">Options Strategy Desk (Level 4)</h2>
          <p className="muted small-line">Manage your options ticker list and generate full-chain Greeks &amp; vol strategies.</p>
        </div>
        <button className="btn btn-primary" disabled={busy || items.length === 0} onClick={runDesk}>
          {busy ? "Starting…" : "▶ Run Options Desk"}
        </button>
      </div>

      {toast && (
        <div className="toast-bar">
          <span>{toast}</span>
          <button className="btn-icon" onClick={() => setToast(null)}>✕</button>
        </div>
      )}

      <div className="action-toolbar">
        <button className="btn btn-primary btn-sm" onClick={() => setShowImport(true)}>
          ⬆ Bulk Import (Add / Replace)
        </button>
        <a className="btn btn-secondary btn-sm" href={api.exportCsvUrl("options")}>
          ⬇ Export CSV
        </a>
        {selected.size > 0 && (
          <button className="btn btn-danger btn-sm" onClick={deleteSelected}>
            Delete ({selected.size})
          </button>
        )}
      </div>

      <form className="card inline-form" onSubmit={addOne}>
        <input className="input" placeholder="Ticker (e.g. AAPL)" value={sym} onChange={(e) => setSym(e.target.value)} required />
        <select className="input" value={bias} onChange={(e) => setBias(e.target.value)}>
          <option value="">Bias: Auto</option>
          <option value="bullish">Bullish</option>
          <option value="bearish">Bearish</option>
          <option value="neutral">Neutral</option>
          <option value="income">Income</option>
        </select>
        <input className="input" placeholder="Max risk ($)" value={maxRisk} onChange={(e) => setMaxRisk(e.target.value)} />
        <input className="input" placeholder="DTE (38)" type="number" value={dte} onChange={(e) => setDte(e.target.value)} />
        <button className="btn btn-primary" type="submit">+ Add</button>
      </form>

      <div className="card">
        <div className="row-between" style={{ marginBottom: 8 }}>
          <span className="muted small-line">{items.length} tracked options symbol(s)</span>
          {items.length > 0 && (
            <button
              className="link-btn"
              onClick={() =>
                setSelected(selected.size === items.length ? new Set() : new Set(items.map((i) => i.symbol)))
              }
            >
              {selected.size === items.length ? "Clear all" : "Select all"}
            </button>
          )}
        </div>
        <div className="compact-rows">
          {items.map((it) => (
            <label key={it.symbol} className="select-row">
              <input type="checkbox" checked={selected.has(it.symbol)} onChange={() => toggle(it.symbol)} />
              <div className="select-row-body row-between">
                <div>
                  <code className="pill-ticker">{it.symbol}</code>{" "}
                  {it.bias && <span className="badge badge-blue">{it.bias.toUpperCase()}</span>}
                </div>
                <span className="muted small-line">
                  {[it.max_risk && `Cap ${it.max_risk}`, it.target_dte && `${it.target_dte}d`, it.notes].filter(Boolean).join(" · ") || "Default (38d, 2% cap)"}
                </span>
              </div>
            </label>
          ))}
        </div>
      </div>

      {optionsReport && (
        <section className="card">
          <div className="row-between" style={{ marginBottom: 8 }}>
            <h3 className="sub-title" style={{ margin: 0 }}>Latest Options Blueprint</h3>
            <span className="muted small-line">{latestOptionsRun?.started_at?.slice(0, 16).replace("T", " ")}</span>
          </div>
          <MarkdownView markdown={optionsReport} />
        </section>
      )}

      {showImport && (
        <BulkImportModal
          resource="options"
          title="Bulk Import Options Desk Tickers"
          placeholder={"Paste tickers (AAPL, MSFT, COPX) or CSV:\nsymbol,bias,max_risk,target_dte,notes\nAAPL,neutral,$5000,38,"}
          onClose={() => setShowImport(false)}
          onImported={() => {
            setToast("Options list updated.");
            onRefresh();
          }}
        />
      )}
    </div>
  );
}
