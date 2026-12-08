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

type HoldingDraft = {
  symbol: string;
  shares: string;
  avg_cost: string;
  sector: string;
  option_type: string;
  contracts: string;
  strike: string;
  expiry: string;
};

type WatchlistDraft = {
  symbol: string;
  reason: string;
};

export function PortfolioTab({ holdings, watchlist, cashAccounts, cashTotal, settings, onRefresh }: Props) {
  const [sub, setSub] = useState<"holdings" | "watchlist" | "cash" | "settings">("holdings");
  const [importTarget, setImportTarget] = useState<"holdings" | "watchlist" | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  // Holdings selection, quick add & in-row edit
  const [selHoldings, setSelHoldings] = useState<Set<string>>(new Set());
  const [hSym, setHSym] = useState("");
  const [hShares, setHShares] = useState("");
  const [hCost, setHCost] = useState("");
  const [hSector, setHSector] = useState("");
  const [editHoldingSym, setEditHoldingSym] = useState<string | null>(null);
  const [holdingDraft, setHoldingDraft] = useState<HoldingDraft | null>(null);
  const [holdingEditErr, setHoldingEditErr] = useState<string | null>(null);
  const [savingHolding, setSavingHolding] = useState(false);

  // Watchlist selection, filter, quick-paste & in-row edit
  const [selWatch, setSelWatch] = useState<Set<string>>(new Set());
  const [wQuick, setWQuick] = useState("");
  const [wFilter, setWFilter] = useState("");
  const [editWatchSym, setEditWatchSym] = useState<string | null>(null);
  const [watchDraft, setWatchDraft] = useState<WatchlistDraft | null>(null);
  const [watchEditErr, setWatchEditErr] = useState<string | null>(null);
  const [savingWatch, setSavingWatch] = useState(false);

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

  function startEditHolding(h: Holding) {
    setEditHoldingSym(h.symbol);
    setHoldingEditErr(null);
    setHoldingDraft({
      symbol: h.symbol,
      shares: String(h.shares),
      avg_cost: String(h.avg_cost),
      sector: h.sector || "",
      option_type: h.option_type || "",
      contracts: h.contracts ? String(h.contracts) : "",
      strike: h.strike != null ? String(h.strike) : "",
      expiry: h.expiry || "",
    });
  }

  function cancelEditHolding() {
    setEditHoldingSym(null);
    setHoldingDraft(null);
    setHoldingEditErr(null);
  }

  async function saveEditHolding(e: React.FormEvent) {
    e.preventDefault();
    if (!editHoldingSym || !holdingDraft) return;
    setSavingHolding(true);
    setHoldingEditErr(null);
    try {
      const nextSym = holdingDraft.symbol.trim().toUpperCase();
      const hasCall = holdingDraft.option_type === "call";
      await api.updateHolding(editHoldingSym, {
        symbol: nextSym,
        shares: Number(holdingDraft.shares),
        avg_cost: Number(holdingDraft.avg_cost),
        sector: holdingDraft.sector.trim(),
        option_type: hasCall ? "call" : "",
        contracts: hasCall && holdingDraft.contracts ? Number(holdingDraft.contracts) : 0,
        strike: hasCall && holdingDraft.strike ? Number(holdingDraft.strike) : null,
        expiry: hasCall ? holdingDraft.expiry.trim() : "",
      });
      if (nextSym !== editHoldingSym && selHoldings.has(editHoldingSym)) {
        const nextSel = new Set(selHoldings);
        nextSel.delete(editHoldingSym);
        nextSel.add(nextSym);
        setSelHoldings(nextSel);
      }
      cancelEditHolding();
      setToast(`Updated ${nextSym}.`);
      onRefresh();
    } catch (err) {
      setHoldingEditErr(err instanceof Error ? err.message : String(err));
    } finally {
      setSavingHolding(false);
    }
  }

  function startEditWatch(w: WatchlistItem) {
    setEditWatchSym(w.symbol);
    setWatchEditErr(null);
    setWatchDraft({
      symbol: w.symbol,
      reason: w.reason || "",
    });
  }

  function cancelEditWatch() {
    setEditWatchSym(null);
    setWatchDraft(null);
    setWatchEditErr(null);
  }

  async function saveEditWatch(e: React.FormEvent) {
    e.preventDefault();
    if (!editWatchSym || !watchDraft) return;
    setSavingWatch(true);
    setWatchEditErr(null);
    try {
      const nextSym = watchDraft.symbol.trim().toUpperCase();
      await api.updateWatchlist(editWatchSym, {
        symbol: nextSym,
        reason: watchDraft.reason.trim(),
      });
      if (nextSym !== editWatchSym && selWatch.has(editWatchSym)) {
        const nextSel = new Set(selWatch);
        nextSel.delete(editWatchSym);
        nextSel.add(nextSym);
        setSelWatch(nextSel);
      }
      cancelEditWatch();
      setToast(`Updated ${nextSym}.`);
      onRefresh();
    } catch (err) {
      setWatchEditErr(err instanceof Error ? err.message : String(err));
    } finally {
      setSavingWatch(false);
    }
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
    if (editHoldingSym && syms.includes(editHoldingSym)) cancelEditHolding();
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
    if (editWatchSym && syms.includes(editWatchSym)) cancelEditWatch();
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

  const filterTerm = wFilter.trim().toLowerCase();
  const visibleWatchlist = filterTerm
    ? watchlist.filter(
        (w) =>
          w.symbol.toLowerCase().includes(filterTerm) ||
          (w.reason || "").toLowerCase().includes(filterTerm)
      )
    : watchlist;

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
              <span className="muted small-line">Click Edit on any row to update inline, or select checkboxes for batch ops</span>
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
              {holdings.map((h) => {
                const isEditing = editHoldingSym === h.symbol && holdingDraft;
                if (isEditing) {
                  return (
                    <form
                      key={h.symbol}
                      className="row-edit-box"
                      onSubmit={saveEditHolding}
                      onKeyDown={(e) => {
                        if (e.key === "Escape") cancelEditHolding();
                      }}
                    >
                      <div className="row-edit-grid">
                        <label className="row-edit-field">
                          <span>Symbol</span>
                          <input
                            className="input input-sm"
                            value={holdingDraft.symbol}
                            onChange={(e) => setHoldingDraft({ ...holdingDraft, symbol: e.target.value.toUpperCase() })}
                            required
                            autoFocus
                          />
                        </label>
                        <label className="row-edit-field">
                          <span>Shares</span>
                          <input
                            className="input input-sm"
                            type="number"
                            step="any"
                            min="0.0001"
                            value={holdingDraft.shares}
                            onChange={(e) => setHoldingDraft({ ...holdingDraft, shares: e.target.value })}
                            required
                          />
                        </label>
                        <label className="row-edit-field">
                          <span>Avg Cost ($)</span>
                          <input
                            className="input input-sm"
                            type="number"
                            step="any"
                            min="0.0001"
                            value={holdingDraft.avg_cost}
                            onChange={(e) => setHoldingDraft({ ...holdingDraft, avg_cost: e.target.value })}
                            required
                          />
                        </label>
                        <label className="row-edit-field">
                          <span>Sector</span>
                          <input
                            className="input input-sm"
                            placeholder="Optional"
                            value={holdingDraft.sector}
                            onChange={(e) => setHoldingDraft({ ...holdingDraft, sector: e.target.value })}
                          />
                        </label>
                        <label className="row-edit-field">
                          <span>Short Call</span>
                          <select
                            className="input input-sm"
                            value={holdingDraft.option_type}
                            onChange={(e) => setHoldingDraft({ ...holdingDraft, option_type: e.target.value })}
                          >
                            <option value="">None</option>
                            <option value="call">Covered Call</option>
                          </select>
                        </label>
                      </div>

                      {holdingDraft.option_type === "call" && (
                        <div className="row-edit-grid">
                          <label className="row-edit-field">
                            <span>Contracts</span>
                            <input
                              className="input input-sm"
                              type="number"
                              min="1"
                              step="1"
                              placeholder="e.g. 1"
                              value={holdingDraft.contracts}
                              onChange={(e) => setHoldingDraft({ ...holdingDraft, contracts: e.target.value })}
                            />
                          </label>
                          <label className="row-edit-field">
                            <span>Strike ($)</span>
                            <input
                              className="input input-sm"
                              type="number"
                              step="any"
                              placeholder="e.g. 250"
                              value={holdingDraft.strike}
                              onChange={(e) => setHoldingDraft({ ...holdingDraft, strike: e.target.value })}
                            />
                          </label>
                          <label className="row-edit-field">
                            <span>Expiry</span>
                            <input
                              className="input input-sm"
                              type="date"
                              value={holdingDraft.expiry}
                              onChange={(e) => setHoldingDraft({ ...holdingDraft, expiry: e.target.value })}
                            />
                          </label>
                        </div>
                      )}

                      {holdingEditErr && <div className="inline-error">{holdingEditErr}</div>}

                      <div className="row-edit-actions">
                        <span className="muted small-line">Enter to save · Esc to cancel</span>
                        <div className="row-actions">
                          <button className="btn btn-secondary btn-sm" type="button" onClick={cancelEditHolding} disabled={savingHolding}>
                            Cancel
                          </button>
                          <button className="btn btn-primary btn-sm" type="submit" disabled={savingHolding}>
                            {savingHolding ? "Saving…" : "Save"}
                          </button>
                        </div>
                      </div>
                    </form>
                  );
                }

                return (
                  <div key={h.symbol} className="select-row" onDoubleClick={() => startEditHolding(h)}>
                    <input
                      className="select-row-check"
                      type="checkbox"
                      checked={selHoldings.has(h.symbol)}
                      onChange={() => toggleSet(selHoldings, h.symbol, setSelHoldings)}
                    />
                    <div className="select-row-body">
                      <div className="row-between">
                        <div className="row-gap" style={{ flexWrap: "wrap" }}>
                          <code className="pill-ticker">{h.symbol}</code>
                          <span className="muted small-line">{h.sector || "—"}</span>
                          {h.option_type === "call" && h.contracts > 0 && (
                            <span className="badge badge-violet">
                              CC {h.contracts}×{h.strike ? ` $${h.strike}` : ""}{h.expiry ? ` ${h.expiry}` : ""}
                            </span>
                          )}
                        </div>
                        <div className="row-actions">
                          <strong>
                            {h.shares} sh @ ${h.avg_cost.toFixed(2)}
                          </strong>
                          <button
                            type="button"
                            className="edit-btn"
                            aria-label={`Edit ${h.symbol}`}
                            onClick={() => startEditHolding(h)}
                          >
                            Edit
                          </button>
                        </div>
                      </div>
                    </div>
                  </div>
                );
              })}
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
            <div className="row-between" style={{ marginBottom: 10 }}>
              <span className="muted small-line">
                {visibleWatchlist.length === watchlist.length
                  ? `${watchlist.length} watchlist ticker(s)`
                  : `Showing ${visibleWatchlist.length} of ${watchlist.length}`}
              </span>
              <div className="row-gap">
                {watchlist.length > 8 && (
                  <input
                    className="input input-sm"
                    style={{ width: 170 }}
                    placeholder="Filter symbol or note…"
                    value={wFilter}
                    onChange={(e) => setWFilter(e.target.value)}
                  />
                )}
                <button
                  className="link-btn"
                  onClick={() =>
                    setSelWatch(
                      selWatch.size === visibleWatchlist.length && visibleWatchlist.length > 0
                        ? new Set()
                        : new Set(visibleWatchlist.map((w) => w.symbol))
                    )
                  }
                >
                  {selWatch.size === visibleWatchlist.length && visibleWatchlist.length > 0 ? "Clear all" : "Select all"}
                </button>
              </div>
            </div>

            <div className="compact-rows">
              {visibleWatchlist.map((w) => {
                const isEditing = editWatchSym === w.symbol && watchDraft;
                if (isEditing) {
                  return (
                    <form
                      key={w.symbol}
                      className="row-edit-box"
                      onSubmit={saveEditWatch}
                      onKeyDown={(e) => {
                        if (e.key === "Escape") cancelEditWatch();
                      }}
                    >
                      <div className="row-edit-grid-watch">
                        <label className="row-edit-field">
                          <span>Symbol</span>
                          <input
                            className="input input-sm"
                            value={watchDraft.symbol}
                            onChange={(e) => setWatchDraft({ ...watchDraft, symbol: e.target.value.toUpperCase() })}
                            required
                            autoFocus
                          />
                        </label>
                        <label className="row-edit-field">
                          <span>Reason / Thesis Note</span>
                          <input
                            className="input input-sm"
                            placeholder="Why this stock is on your watchlist…"
                            value={watchDraft.reason}
                            onChange={(e) => setWatchDraft({ ...watchDraft, reason: e.target.value })}
                          />
                        </label>
                      </div>
                      {watchEditErr && <div className="inline-error">{watchEditErr}</div>}
                      <div className="row-edit-actions">
                        <span className="muted small-line">Enter to save · Esc to cancel</span>
                        <div className="row-actions">
                          <button className="btn btn-secondary btn-sm" type="button" onClick={cancelEditWatch} disabled={savingWatch}>
                            Cancel
                          </button>
                          <button className="btn btn-primary btn-sm" type="submit" disabled={savingWatch}>
                            {savingWatch ? "Saving…" : "Save"}
                          </button>
                        </div>
                      </div>
                    </form>
                  );
                }

                return (
                  <div key={w.symbol} className="select-row" onDoubleClick={() => startEditWatch(w)}>
                    <input
                      className="select-row-check"
                      type="checkbox"
                      checked={selWatch.has(w.symbol)}
                      onChange={() => toggleSet(selWatch, w.symbol, setSelWatch)}
                    />
                    <div className="select-row-body">
                      <div className="row-between">
                        <div className="row-gap" style={{ minWidth: 0, flex: 1 }}>
                          <code className="pill-ticker">{w.symbol}</code>
                          <span className="reason-text">{w.reason || "—"}</span>
                        </div>
                        <button
                          type="button"
                          className="edit-btn"
                          aria-label={`Edit ${w.symbol}`}
                          onClick={() => startEditWatch(w)}
                        >
                          Edit
                        </button>
                      </div>
                    </div>
                  </div>
                );
              })}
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
