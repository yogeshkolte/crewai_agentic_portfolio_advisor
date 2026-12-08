"use client";
// Editable ticker lists: select rows for batch actions, edit a row inline, bulk import, CSV export.
import { useActionState, useState, useTransition, type ReactNode } from "react";
import {
  addHolding,
  addOption,
  addWatchlistTickers,
  copyToOptions,
  deleteItems,
  importList,
  updateItem,
} from "@/app/actions";
import { Modal, ResultBanner, SubmitButton } from "@/components/ui";
import type { ActionResult, BulkImportResult, Holding, ListResource, OptionsItem, WatchlistItem } from "@/lib/types";

type Draft = Record<string, string>;
type Setter = (patch: Draft) => void;

const BIAS_OPTIONS = [
  ["", "Auto"],
  ["bullish", "Bullish"],
  ["bearish", "Bearish"],
  ["neutral", "Neutral"],
  ["income", "Income"],
] as const;

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="row-edit-field">
      <span>{label}</span>
      {children}
    </label>
  );
}

function TextInput({ draft, set, name, ...rest }: { draft: Draft; set: Setter; name: string } & React.InputHTMLAttributes<HTMLInputElement>) {
  return <input className="input input-sm" value={draft[name] ?? ""} onChange={(e) => set({ [name]: e.target.value })} {...rest} />;
}

// ---------------------------------------------------------------------------------------------
// Generic list
// ---------------------------------------------------------------------------------------------

type ListProps<T extends { symbol: string }> = {
  resource: ListResource;
  items: T[];
  emptyText: string;
  summary: (item: T) => ReactNode;
  toDraft: (item: T) => Draft;
  editor: (draft: Draft, set: Setter) => ReactNode;
  toPayload: (draft: Draft) => Record<string, unknown>;
  filterText?: (item: T) => string;
  canCopyToOptions?: boolean;
  importPlaceholder: string;
};

function ItemList<T extends { symbol: string }>(props: ListProps<T>) {
  const { resource, items, filterText } = props;
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [filter, setFilter] = useState("");
  const [editing, setEditing] = useState<{ symbol: string; draft: Draft } | null>(null);
  const [editError, setEditError] = useState<string | null>(null);
  const [showImport, setShowImport] = useState(false);
  const [result, setResult] = useState<ActionResult | null>(null);
  const [pending, startTransition] = useTransition();

  const term = filter.trim().toLowerCase();
  const visible = term && filterText ? items.filter((it) => filterText(it).toLowerCase().includes(term)) : items;
  // Drop selections that no longer exist (deleted or renamed elsewhere).
  const chosen = [...selected].filter((s) => items.some((it) => it.symbol === s));
  const allVisibleChosen = visible.length > 0 && visible.every((it) => selected.has(it.symbol));

  function toggle(symbol: string) {
    const next = new Set(selected);
    if (next.has(symbol)) next.delete(symbol);
    else next.add(symbol);
    setSelected(next);
  }

  function run(action: () => Promise<ActionResult>, after?: (r: ActionResult) => void) {
    startTransition(async () => {
      const r = await action();
      setResult(r);
      after?.(r);
    });
  }

  function saveEdit(e: React.FormEvent) {
    e.preventDefault();
    if (!editing) return;
    const payload = props.toPayload(editing.draft);
    startTransition(async () => {
      const r = await updateItem(resource, editing.symbol, payload);
      if (r.ok) {
        setEditing(null);
        setEditError(null);
        setResult(r);
      } else {
        setEditError(r.error);
      }
    });
  }

  return (
    <>
      <div className="action-toolbar">
        <button type="button" className="btn btn-primary btn-sm" onClick={() => setShowImport(true)}>
          ⬆ Bulk Import
        </button>
        <a className="btn btn-secondary btn-sm" href={`/api/backend/api/${resource}/export.csv`}>
          ⬇ Export CSV
        </a>
        {chosen.length > 0 && props.canCopyToOptions && (
          <button type="button" className="btn btn-secondary btn-sm" disabled={pending} onClick={() => run(() => copyToOptions(chosen))}>
            Copy to Options ({chosen.length})
          </button>
        )}
        {chosen.length > 0 && (
          <button
            type="button"
            className="btn btn-danger btn-sm"
            disabled={pending}
            onClick={() => {
              if (!confirm(`Delete ${chosen.join(", ")}?`)) return;
              run(() => deleteItems(resource, chosen), (r) => r.ok && setSelected(new Set()));
            }}
          >
            Delete ({chosen.length})
          </button>
        )}
      </div>
      <ResultBanner result={result} />

      <div className="card">
        <div className="row-between" style={{ marginBottom: 8 }}>
          <span className="muted small-line">
            {visible.length === items.length ? `${items.length} ticker(s)` : `Showing ${visible.length} of ${items.length}`} · Edit or
            double-click a row to change it
          </span>
          <div className="row-gap">
            {filterText && items.length > 8 && (
              <input
                className="input input-sm"
                style={{ width: 170 }}
                placeholder="Filter symbol or note…"
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
              />
            )}
            {visible.length > 0 && (
              <button
                type="button"
                className="link-btn"
                onClick={() => setSelected(allVisibleChosen ? new Set() : new Set(visible.map((it) => it.symbol)))}
              >
                {allVisibleChosen ? "Clear all" : "Select all"}
              </button>
            )}
          </div>
        </div>

        {items.length === 0 && <p className="muted">{props.emptyText}</p>}
        <div className="compact-rows">
          {visible.map((it) =>
            editing?.symbol === it.symbol ? (
              <form
                key={it.symbol}
                className="row-edit-box"
                onSubmit={saveEdit}
                onKeyDown={(e) => e.key === "Escape" && setEditing(null)}
              >
                {props.editor(editing.draft, (patch) => setEditing({ ...editing, draft: { ...editing.draft, ...patch } }))}
                {editError && <div className="inline-error">{editError}</div>}
                <div className="row-edit-actions">
                  <span className="muted small-line">Enter to save · Esc to cancel</span>
                  <div className="row-actions">
                    <button type="button" className="btn btn-secondary btn-sm" disabled={pending} onClick={() => setEditing(null)}>
                      Cancel
                    </button>
                    <button type="submit" className="btn btn-primary btn-sm" disabled={pending}>
                      {pending ? "Saving…" : "Save"}
                    </button>
                  </div>
                </div>
              </form>
            ) : (
              <div
                key={it.symbol}
                className="select-row"
                onDoubleClick={() => {
                  setEditError(null);
                  setEditing({ symbol: it.symbol, draft: props.toDraft(it) });
                }}
              >
                <input
                  className="select-row-check"
                  type="checkbox"
                  aria-label={`Select ${it.symbol}`}
                  checked={selected.has(it.symbol)}
                  onChange={() => toggle(it.symbol)}
                />
                <div className="select-row-body row-between">
                  {props.summary(it)}
                  <button
                    type="button"
                    className="edit-btn"
                    aria-label={`Edit ${it.symbol}`}
                    onClick={() => {
                      setEditError(null);
                      setEditing({ symbol: it.symbol, draft: props.toDraft(it) });
                    }}
                  >
                    Edit
                  </button>
                </div>
              </div>
            ),
          )}
        </div>
      </div>

      {showImport && (
        <BulkImport
          resource={resource}
          placeholder={props.importPlaceholder}
          onClose={() => setShowImport(false)}
          onApplied={(r) => {
            setShowImport(false);
            setResult(r);
          }}
        />
      )}
    </>
  );
}

// ---------------------------------------------------------------------------------------------
// Bulk import: paste or upload, preview the diff (dry run), then apply
// ---------------------------------------------------------------------------------------------

const TITLES: Record<ListResource, string> = {
  holdings: "Bulk Import Holdings",
  watchlist: "Bulk Import Watchlist",
  options: "Bulk Import Options Desk Tickers",
};

function BulkImport({
  resource,
  placeholder,
  onClose,
  onApplied,
}: {
  resource: ListResource;
  placeholder: string;
  onClose: () => void;
  onApplied: (r: ActionResult) => void;
}) {
  const [mode, setMode] = useState<"add" | "replace">("add");
  const [csv, setCsv] = useState("");
  const [preview, setPreview] = useState<BulkImportResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();

  function edit(next: string) {
    setCsv(next);
    setPreview(null);
    setError(null);
  }

  function submit(dryRun: boolean) {
    startTransition(async () => {
      const r = await importList(resource, mode, csv, dryRun);
      if (!r.ok) return setError(r.error);
      if (dryRun) setPreview(r.data ?? null);
      else onApplied(r);
    });
  }

  return (
    <Modal title={TITLES[resource]} onClose={onClose}>
      <div className="segmented" role="radiogroup" aria-label="Import mode">
        {(["add", "replace"] as const).map((m) => (
          <button
            key={m}
            type="button"
            role="radio"
            aria-checked={mode === m}
            className={`seg-btn ${mode === m ? "active" : ""} ${m === "replace" && mode === m ? "seg-danger" : ""}`}
            onClick={() => {
              setMode(m);
              setPreview(null);
            }}
          >
            {m === "add" ? "Add / Merge" : "Replace All"}
          </button>
        ))}
      </div>
      {mode === "replace" && (
        <div className="alert-banner alert-warn">
          <strong>Replace All</strong> removes every existing ticker not in your upload. Preview the diff first.
        </div>
      )}
      <label className="file-drop">
        <span>Upload .csv file</span>
        <input type="file" accept=".csv,text/csv,text/plain" onChange={(e) => e.target.files?.[0]?.text().then(edit)} />
      </label>
      <textarea className="bulk-textarea" rows={6} value={csv} placeholder={placeholder} onChange={(e) => edit(e.target.value)} />
      {error && <div className="alert-banner alert-danger">{error}</div>}
      {preview && (
        <div className="diff-card">
          <div className="diff-row">
            <span className="badge badge-green">+{preview.added.length} Added</span>
            <span className="badge badge-blue">~{preview.updated.length} Updated</span>
            {mode === "replace" && <span className="badge badge-red">-{preview.removed.length} Removed</span>}
            <span className="muted">Total after: {preview.total_after}</span>
          </div>
          {preview.added.length > 0 && (
            <div>
              <strong>Add:</strong> {preview.added.join(", ")}
            </div>
          )}
          {preview.removed.length > 0 && (
            <div className="diff-removed">
              <strong>Remove:</strong> {preview.removed.join(", ")}
            </div>
          )}
          {preview.errors.length > 0 && (
            <div className="alert-banner alert-danger">
              {preview.errors.map((er, i) => (
                <div key={i}>• {er}</div>
              ))}
            </div>
          )}
        </div>
      )}
      <div className="modal-actions">
        <button type="button" className="btn btn-secondary" disabled={pending} onClick={() => submit(true)}>
          {pending ? "Checking…" : "Preview Diff"}
        </button>
        <button
          type="button"
          className={mode === "replace" ? "btn btn-danger" : "btn btn-primary"}
          disabled={pending || (preview !== null && preview.errors.length > 0)}
          onClick={() => submit(false)}
        >
          {mode === "replace" ? "Confirm Replace All" : "Apply Merge"}
        </button>
      </div>
    </Modal>
  );
}

// ---------------------------------------------------------------------------------------------
// Add forms (Server Actions; React resets the form after a successful submit)
// ---------------------------------------------------------------------------------------------

function AddForm({
  action,
  children,
  button,
}: {
  action: (prev: ActionResult | null, fd: FormData) => Promise<ActionResult>;
  children: ReactNode;
  button: string;
}) {
  const [result, formAction] = useActionState(action, null);
  return (
    <>
      <form className="card inline-form" action={formAction}>
        {children}
        <SubmitButton pendingText="Saving…">{button}</SubmitButton>
      </form>
      <ResultBanner result={result} />
    </>
  );
}

// ---------------------------------------------------------------------------------------------
// Holdings
// ---------------------------------------------------------------------------------------------

export function HoldingsPanel({ items }: { items: Holding[] }) {
  return (
    <>
      <AddForm action={addHolding} button="+ Add / Update">
        <input className="input" name="symbol" placeholder="Ticker" required aria-label="Ticker" />
        <input className="input" name="shares" placeholder="Shares" type="number" step="any" min="0" required aria-label="Shares" />
        <input className="input" name="avg_cost" placeholder="Avg Cost" type="number" step="any" min="0" required aria-label="Average cost" />
        <input className="input" name="sector" placeholder="Sector (optional)" aria-label="Sector" />
      </AddForm>
      <ItemList
        resource="holdings"
        items={items}
        emptyText="No holdings yet. Add one above or use Bulk Import."
        canCopyToOptions
        importPlaceholder={"Paste CSV:\nsymbol,shares,avg_cost,sector\nAAPL,100,220.50,Technology"}
        summary={(h) => (
          <>
            <div className="row-gap" style={{ flexWrap: "wrap" }}>
              <code className="pill-ticker">{h.symbol}</code>
              <span className="muted small-line">{h.sector || "—"}</span>
              {h.option_type === "call" && h.contracts > 0 && (
                <span className="badge badge-violet">
                  CC {h.contracts}×{h.strike ? ` $${h.strike}` : ""}
                  {h.expiry ? ` ${h.expiry}` : ""}
                </span>
              )}
            </div>
            <strong className="ml-auto">
              {h.shares} sh @ ${h.avg_cost.toFixed(2)}
            </strong>
          </>
        )}
        toDraft={(h) => ({
          symbol: h.symbol,
          shares: String(h.shares),
          avg_cost: String(h.avg_cost),
          sector: h.sector || "",
          option_type: h.option_type || "",
          contracts: h.contracts ? String(h.contracts) : "",
          strike: h.strike != null ? String(h.strike) : "",
          expiry: h.expiry || "",
        })}
        toPayload={(d) => {
          const call = d.option_type === "call";
          return {
            symbol: d.symbol.trim().toUpperCase(),
            shares: Number(d.shares),
            avg_cost: Number(d.avg_cost),
            sector: d.sector.trim(),
            option_type: call ? "call" : "",
            contracts: call && d.contracts ? Number(d.contracts) : 0,
            strike: call && d.strike ? Number(d.strike) : null,
            expiry: call ? d.expiry.trim() : "",
          };
        }}
        editor={(d, set) => (
          <>
            <div className="row-edit-grid">
              <Field label="Symbol">
                <TextInput draft={d} set={set} name="symbol" required autoFocus />
              </Field>
              <Field label="Shares">
                <TextInput draft={d} set={set} name="shares" type="number" step="any" min="0.0001" required />
              </Field>
              <Field label="Avg Cost ($)">
                <TextInput draft={d} set={set} name="avg_cost" type="number" step="any" min="0.0001" required />
              </Field>
              <Field label="Sector">
                <TextInput draft={d} set={set} name="sector" placeholder="Optional" />
              </Field>
              <Field label="Short Call">
                <select className="input input-sm" value={d.option_type} onChange={(e) => set({ option_type: e.target.value })}>
                  <option value="">None</option>
                  <option value="call">Covered Call</option>
                </select>
              </Field>
            </div>
            {d.option_type === "call" && (
              <div className="row-edit-grid">
                <Field label="Contracts">
                  <TextInput draft={d} set={set} name="contracts" type="number" min="1" step="1" />
                </Field>
                <Field label="Strike ($)">
                  <TextInput draft={d} set={set} name="strike" type="number" step="any" />
                </Field>
                <Field label="Expiry">
                  <TextInput draft={d} set={set} name="expiry" type="date" />
                </Field>
              </div>
            )}
          </>
        )}
      />
    </>
  );
}

// ---------------------------------------------------------------------------------------------
// Watchlist
// ---------------------------------------------------------------------------------------------

export function WatchlistPanel({ items }: { items: WatchlistItem[] }) {
  return (
    <>
      <AddForm action={addWatchlistTickers} button="+ Batch Add">
        <input className="input" name="tickers" placeholder="Batch add tickers: NVDA, AVGO, TSM, LLY…" required aria-label="Tickers" />
      </AddForm>
      <ItemList
        resource="watchlist"
        items={items}
        emptyText="Watchlist is empty. Add tickers above."
        canCopyToOptions
        importPlaceholder={"Paste tickers (comma or newline separated) or CSV:\nNVDA, AVGO, TSM, LLY"}
        filterText={(w) => `${w.symbol} ${w.reason}`}
        summary={(w) => (
          <div className="row-gap" style={{ minWidth: 0, flex: 1 }}>
            <code className="pill-ticker">{w.symbol}</code>
            <span className="reason-text">{w.reason || "—"}</span>
          </div>
        )}
        toDraft={(w) => ({ symbol: w.symbol, reason: w.reason || "" })}
        toPayload={(d) => ({ symbol: d.symbol.trim().toUpperCase(), reason: d.reason.trim() })}
        editor={(d, set) => (
          <div className="row-edit-grid-watch">
            <Field label="Symbol">
              <TextInput draft={d} set={set} name="symbol" required autoFocus />
            </Field>
            <Field label="Reason / Thesis Note">
              <TextInput draft={d} set={set} name="reason" placeholder="Why this stock is on your watchlist…" />
            </Field>
          </div>
        )}
      />
    </>
  );
}

// ---------------------------------------------------------------------------------------------
// Options Desk list
// ---------------------------------------------------------------------------------------------

export function OptionsPanel({ items }: { items: OptionsItem[] }) {
  return (
    <>
      <AddForm action={addOption} button="+ Add">
        <input className="input" name="symbol" placeholder="Ticker (e.g. AAPL)" required aria-label="Ticker" />
        <select className="input" name="bias" defaultValue="" aria-label="Bias">
          {BIAS_OPTIONS.map(([v, l]) => (
            <option key={v} value={v}>
              Bias: {l}
            </option>
          ))}
        </select>
        <input className="input" name="max_risk" placeholder="Max risk ($)" aria-label="Max risk" />
        <input className="input" name="target_dte" placeholder="DTE (38)" type="number" min="7" max="365" aria-label="Target DTE" />
      </AddForm>
      <ItemList
        resource="options"
        items={items}
        emptyText="No options tickers yet. Add one above, or copy from Portfolio."
        importPlaceholder={"Paste tickers (AAPL, MSFT) or CSV:\nsymbol,bias,max_risk,target_dte,notes\nAAPL,neutral,$5000,38,"}
        summary={(it) => (
          <>
            <div className="row-gap" style={{ flexWrap: "wrap" }}>
              <code className="pill-ticker">{it.symbol}</code>
              {it.bias && <span className="badge badge-blue">{it.bias.toUpperCase()}</span>}
            </div>
            <span className="muted small-line ml-auto">
              {[it.max_risk && `Cap ${it.max_risk}`, it.target_dte && `${it.target_dte}d`, it.notes].filter(Boolean).join(" · ") ||
                "Default (38d, 2% cap)"}
            </span>
          </>
        )}
        toDraft={(it) => ({
          symbol: it.symbol,
          bias: it.bias || "",
          max_risk: it.max_risk || "",
          target_dte: it.target_dte != null ? String(it.target_dte) : "",
          notes: it.notes || "",
        })}
        toPayload={(d) => ({
          symbol: d.symbol.trim().toUpperCase(),
          bias: d.bias,
          max_risk: d.max_risk.trim(),
          target_dte: d.target_dte.trim() ? Number(d.target_dte) : null,
          notes: d.notes.trim(),
        })}
        editor={(d, set) => (
          <>
            <div className="row-edit-grid">
              <Field label="Symbol">
                <TextInput draft={d} set={set} name="symbol" required autoFocus />
              </Field>
              <Field label="Bias">
                <select className="input input-sm" value={d.bias} onChange={(e) => set({ bias: e.target.value })}>
                  {BIAS_OPTIONS.map(([v, l]) => (
                    <option key={v} value={v}>
                      {l}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Max Risk ($)">
                <TextInput draft={d} set={set} name="max_risk" placeholder="e.g. $5000" />
              </Field>
              <Field label="Target DTE">
                <TextInput draft={d} set={set} name="target_dte" type="number" min="7" max="365" placeholder="38" />
              </Field>
            </div>
            <Field label="Notes">
              <TextInput draft={d} set={set} name="notes" placeholder="Strategy notes or constraints…" />
            </Field>
          </>
        )}
      />
    </>
  );
}
