"use client";

import { useEffect, useState } from "react";
import { api } from "./api";
import { BulkImportModal } from "./BulkImportModal";
import type { AppSettings, CashAccount, Holding, WatchlistItem } from "./types";

type Props = {
  holdings: Holding[];
  watchlist: WatchlistItem[];
  cashAccounts: CashAccount[];
  cashTotal: number;
  settings: AppSettings | null;
  onRefresh: () => void;
};

export function PortfolioTab({ holdings, watchlist, cashAccounts, cashTotal, settings, onRefresh }: Props) {
  const [sub, setSub] = useState<"holdings" | "watchlist" | "cash" | "settings">("holdings");
  const [importTarget, setImportTarget] = useState<"holdings" | "watchlist" | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  // Holdings selection & quick add
  const [selHoldings, setSelHoldings] = useState<Set<string>>(new Set());
  const [hSym, setHSym] = useState("");
  const [hShares, setHShares] = useState("");
  const [hCost, setHCost] = useState("");
  const [hSector, setHSector] = useState("");

  // Watchlist selection & batch quick-paste
  const [selWatch, setSelWatch] = useState<Set<string>>(new Set());
  const [wQuick, setWQuick] = useState("");

  // Cash form
  const [cLabel, setCLabel] = useState("");
  const [cAmt, setCAmt] = useState("");

  // Settings form
  const [riskDraft, setRiskDraft] = useState(
    settings?.risk_profile ?? {
      max_position_pct: 10,
      max_sector_pct: 30,
      min_cash_pct: 5,
      max_new_trades_per_week: 3,
      hurdle_return_pct: 10,
    }
  );
  const [provDraft, setProvDraft] = useState(settings?.model_provider ?? "gemini");
  const [optEnabled, setOptEnabled] = useState(settings?.options_desk_enabled ?? true);

  useEffect(() => {
    if (!settings) return;
    setRiskDraft(settings.risk_profile);
    setProvDraft(settings.model_provider);
    setOptEnabled(settings.options_desk_enabled);
  }, [settings]);

  function toggleSet(set: Set<string>, sym: string, setter: (s: Set<string>) => void) {
    const next = new Set(set);
    if (next.has(sym)) next.delete(sym);
    else next.add(sym);
    setter(next);
  }

  async function addHolding(e: React.FormEvent) {
    e.preventDefault();
    try {
      await api.batchAddHoldings([
        { symbol: hSym.trim().toUpperCase(), shares: Number(hShares), avg_cost: Number(hCost), sector: hSector.trim() },
      ]);
      setHSym(""); setHShares(""); setHCost(""); setHSector("");
      setToast("Holding saved.");
      onRefresh();
    } catch (err) {
      setToast(err instanceof Error ? err.message : String(err));
    }
  }

  async function deleteSelectedHoldings() {
    const syms = [...selHoldings];
    if (!syms.length) return;
    await api.batchDeleteHoldings(syms);
    setSelHoldings(new Set());
    setToast(`Deleted ${syms.length} holding(s).`);
    onRefresh();
  }

  async function copySelectedToOptions(syms: string[]) {
    if (!syms.length) return;
    await api.copyToOptions(syms);
    setToast(`Copied ${syms.length} symbol(s) to Options Desk.`);
    onRefresh();
  }

  async function quickAddWatchlist(e: React.FormEvent) {
    e.preventDefault();
    if (!wQuick.trim()) return;
    try {
      const res = await api.importWatchlist("add", wQuick, false);
      setWQuick("");
      setToast(`Added ${res.added.length} watchlist ticker(s).`);
      onRefresh();
    } catch (err) {
      setToast(err instanceof Error ? err.message : String(err));
    }
  }

  async function deleteSelectedWatchlist() {
    const syms = [...selWatch];
    if (!syms.length) return;
    await api.batchDeleteWatchlist(syms);
    setSelWatch(new Set());
    setToast(`Removed ${syms.length} watchlist ticker(s).`);
    onRefresh();
  }

  async function saveCash(e: React.FormEvent) {
    e.preventDefault();
    try {
      await api.upsertCash(cLabel, Number(cAmt));
      setCLabel(""); setCAmt("");
      setToast("Cash account saved.");
      onRefresh();
    } catch (err) {
      setToast(err instanceof Error ? err.message : String(err));
    }
  }

  async function saveSettings(e: React.FormEvent) {
    e.preventDefault();
    try {
      await api.updateSettings({
        risk_profile: riskDraft,
        model_provider: provDraft,
        options_desk_enabled: optEnabled,
      });
      setToast("Settings saved.");
      onRefresh();
    } catch (err) {
      setToast(err instanceof Error ? err.message : String(err));
    }
  }

  return (
    <div className="tab-stack">
      <div className="segmented">
        <button className={sub === "holdings" ? "seg-btn active" : "seg-btn"} onClick={() => setSub("holdings")}>
          Holdings ({holdings.length})
        </button>
        <button className={sub === "watchlist" ? "seg-btn active" : "seg-btn"} onClick={() => setSub("watchlist")}>
          Watchlist ({watchlist.length})
        </button>
        <button className={sub === "cash" ? "seg-btn active" : "seg-btn"} onClick={() => setSub("cash")}>
          Cash
        </button>
        <button className={sub === "settings" ? "seg-btn active" : "seg-btn"} onClick={() => setSub("settings")}>
          Risk
        </button>
      </div>

      {toast && (
        <div className="toast-bar">
          <span>{toast}</span>
          <button className="btn-icon" onClick={() => setToast(null)}>✕</button>
        </div>
      )}

      {sub === "holdings" && (
        <>
          <div className="action-toolbar">
            <button className="btn btn-primary btn-sm" onClick={() => setImportTarget("holdings")}>
              ⬆ Bulk Import (Add / Replace)
            </button>
            <a className="btn btn-secondary btn-sm" href={api.exportCsvUrl("holdings")}>
              ⬇ Export CSV
            </a>
            {selHoldings.size > 0 && (
              <>
                <button className="btn btn-secondary btn-sm" onClick={() => copySelectedToOptions([...selHoldings])}>
                  Copy to Options ({selHoldings.size})
                </button>
                <button className="btn btn-danger btn-sm" onClick={deleteSelectedHoldings}>
                  Delete ({selHoldings.size})
                </button>
              </>
            )}
          </div>

          <form className="card inline-form" onSubmit={addHolding}>
            <input className="input" placeholder="Ticker" value={hSym} onChange={(e) => setHSym(e.target.value)} required />
            <input className="input" placeholder="Shares" type="number" step="any" value={hShares} onChange={(e) => setHShares(e.target.value)} required />
            <input className="input" placeholder="Avg Cost" type="number" step="any" value={hCost} onChange={(e) => setHCost(e.target.value)} required />
            <input className="input" placeholder="Sector (opt)" value={hSector} onChange={(e) => setHSector(e.target.value)} />
            <button className="btn btn-primary" type="submit">+ Add / Update</button>
          </form>

          <div className="card">
            <div className="row-between" style={{ marginBottom: 8 }}>
              <span className="muted small-line">Tap checkboxes for batch delete or copy to Options Desk</span>
              <button
                className="link-btn"
                onClick={() =>
                  setSelHoldings(selHoldings.size === holdings.length ? new Set() : new Set(holdings.map((h) => h.symbol)))
                }
              >
                {selHoldings.size === holdings.length ? "Clear all" : "Select all"}
              </button>
            </div>
            <div className="compact-rows">
              {holdings.map((h) => (
                <label key={h.symbol} className="select-row">
                  <input
                    type="checkbox"
                    checked={selHoldings.has(h.symbol)}
                    onChange={() => toggleSet(selHoldings, h.symbol, setSelHoldings)}
                  />
                  <div className="select-row-body">
                    <div className="row-between">
                      <div>
                        <code className="pill-ticker">{h.symbol}</code>{" "}
                        <span className="muted">{h.sector || "—"}</span>
                      </div>
                      <strong>
                        {h.shares} sh @ ${h.avg_cost.toFixed(2)}
                      </strong>
                    </div>
                  </div>
                </label>
              ))}
            </div>
          </div>
        </>
      )}

      {sub === "watchlist" && (
        <>
          <div className="action-toolbar">
            <button className="btn btn-primary btn-sm" onClick={() => setImportTarget("watchlist")}>
              ⬆ Bulk Import (Add / Replace)
            </button>
            <a className="btn btn-secondary btn-sm" href={api.exportCsvUrl("watchlist")}>
              ⬇ Export CSV
            </a>
            {selWatch.size > 0 && (
              <>
                <button className="btn btn-secondary btn-sm" onClick={() => copySelectedToOptions([...selWatch])}>
                  Copy to Options ({selWatch.size})
                </button>
                <button className="btn btn-danger btn-sm" onClick={deleteSelectedWatchlist}>
                  Delete ({selWatch.size})
                </button>
              </>
            )}
          </div>

          <form className="card inline-form" onSubmit={quickAddWatchlist}>
            <input
              className="input"
              style={{ flex: 1 }}
              placeholder="Batch add tickers: NVDA, AVGO, TSM, LLY…"
              value={wQuick}
              onChange={(e) => setWQuick(e.target.value)}
            />
            <button className="btn btn-primary" type="submit">+ Batch Add</button>
          </form>

          <div className="card">
            <div className="row-between" style={{ marginBottom: 8 }}>
              <span className="muted small-line">{watchlist.length} watchlist tickers</span>
              <button
                className="link-btn"
                onClick={() =>
                  setSelWatch(selWatch.size === watchlist.length ? new Set() : new Set(watchlist.map((w) => w.symbol)))
                }
              >
                {selWatch.size === watchlist.length ? "Clear all" : "Select all"}
              </button>
            </div>
            <div className="pill-grid">
              {watchlist.map((w) => (
                <label key={w.symbol} className={`ticker-chip-select ${selWatch.has(w.symbol) ? "selected" : ""}`}>
                  <input
                    type="checkbox"
                    checked={selWatch.has(w.symbol)}
                    onChange={() => toggleSet(selWatch, w.symbol, setSelWatch)}
                  />
                  <span>{w.symbol}</span>
                </label>
              ))}
            </div>
          </div>
        </>
      )}

      {sub === "cash" && (
        <div className="card">
          <div className="row-between" style={{ marginBottom: 12 }}>
            <h3 className="sub-title" style={{ margin: 0 }}>Cash Accounts</h3>
            <strong>Total: ${cashTotal.toLocaleString()}</strong>
          </div>
          <form className="inline-form" onSubmit={saveCash} style={{ marginBottom: 14 }}>
            <input className="input" placeholder="Account label (no acct #)" value={cLabel} onChange={(e) => setCLabel(e.target.value)} required />
            <input className="input" placeholder="Amount ($)" type="number" step="any" value={cAmt} onChange={(e) => setCAmt(e.target.value)} required />
            <button className="btn btn-primary" type="submit">Save</button>
          </form>
          <div className="compact-rows">
            {cashAccounts.map((c) => (
              <div key={c.label} className="row-between compact-row">
                <span>{c.label}</span>
                <div>
                  <strong>${c.amount.toLocaleString()}</strong>{" "}
                  <button
                    className="btn-icon"
                    onClick={async () => {
                      await api.deleteCash(c.label);
                      onRefresh();
                    }}
                  >
                    ✕
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {sub === "settings" && (
        <form className="card tab-stack" onSubmit={saveSettings}>
          <h3 className="sub-title" style={{ margin: 0 }}>Risk Limits &amp; Model Settings</h3>
          <div className="settings-grid">
            <label className="form-group">
              <span>Max Single Position (%)</span>
              <input
                className="input"
                type="number"
                min={1}
                max={25}
                value={riskDraft.max_position_pct}
                onChange={(e) => setRiskDraft({ ...riskDraft, max_position_pct: Number(e.target.value) })}
              />
            </label>
            <label className="form-group">
              <span>Max Sector Weight (%)</span>
              <input
                className="input"
                type="number"
                min={5}
                max={60}
                value={riskDraft.max_sector_pct}
                onChange={(e) => setRiskDraft({ ...riskDraft, max_sector_pct: Number(e.target.value) })}
              />
            </label>
            <label className="form-group">
              <span>Min Cash Floor (%)</span>
              <input
                className="input"
                type="number"
                min={0}
                max={50}
                value={riskDraft.min_cash_pct}
                onChange={(e) => setRiskDraft({ ...riskDraft, min_cash_pct: Number(e.target.value) })}
              />
            </label>
            <label className="form-group">
              <span>Max New Trades / Week</span>
              <input
                className="input"
                type="number"
                min={1}
                max={15}
                value={riskDraft.max_new_trades_per_week}
                onChange={(e) => setRiskDraft({ ...riskDraft, max_new_trades_per_week: Number(e.target.value) })}
              />
            </label>
            <label className="form-group">
              <span>Hurdle Return (%)</span>
              <input
                className="input"
                type="number"
                min={1}
                max={50}
                value={riskDraft.hurdle_return_pct ?? 10}
                onChange={(e) => setRiskDraft({ ...riskDraft, hurdle_return_pct: Number(e.target.value) })}
              />
            </label>
            <label className="form-group">
              <span>Default Model Provider</span>
              <select className="input" value={provDraft} onChange={(e) => setProvDraft(e.target.value)}>
                <option value="gemini">Gemini 4</option>
                <option value="deepseek">DeepSeek</option>
                <option value="openai">OpenAI</option>
                <option value="anthropic">Anthropic</option>
              </select>
            </label>
            <label className="toggle-lbl" style={{ alignSelf: "end", paddingBottom: 8 }}>
              <input type="checkbox" checked={optEnabled} onChange={(e) => setOptEnabled(e.target.checked)} />
              <span>Include Options Desk in full runs</span>
            </label>
          </div>
          <button className="btn btn-primary" type="submit">Save Risk &amp; Model Settings</button>
        </form>
      )}

      {importTarget && (
        <BulkImportModal
          resource={importTarget}
          title={importTarget === "holdings" ? "Bulk Import Holdings" : "Bulk Import Watchlist"}
          placeholder={
            importTarget === "holdings"
              ? "Paste CSV or rows:\nsymbol,shares,avg_cost,sector\nAAPL,100,220.50,Technology\nMSFT,50,410.00,Technology"
              : "Paste tickers (comma or newline separated) or CSV:\nNVDA, AVGO, TSM, LLY"
          }
          onClose={() => setImportTarget(null)}
          onImported={() => {
            setToast("Bulk import applied.");
            onRefresh();
          }}
        />
      )}
    </div>
  );
}
