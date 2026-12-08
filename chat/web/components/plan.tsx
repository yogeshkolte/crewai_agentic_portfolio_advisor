"use client";
// Interactive parts of the Plan page.
import { useActionState, useOptimistic, useState, useTransition } from "react";
import { deleteItems, setChecklistItem, startRun } from "@/app/actions";
import { Inline } from "@/components/Markdown";
import { Modal, ResultBanner, SubmitButton } from "@/components/ui";
import { PROVIDERS, type ActionResult, type ChecklistEntry } from "@/lib/types";

export function RunAdvisor({ defaultProvider, disabled }: { defaultProvider: string; disabled: boolean }) {
  const [open, setOpen] = useState(false);
  const [result, formAction] = useActionState(async (prev: ActionResult | null, fd: FormData) => {
    const res = await startRun(prev, fd);
    if (res.ok) setOpen(false);
    return res;
  }, null);

  return (
    <>
      <button type="button" className="btn btn-primary" disabled={disabled} onClick={() => setOpen(true)}>
        ▶ Run Advisor
      </button>
      {!open && <ResultBanner result={result} />}
      {open && (
        <Modal title="Run Portfolio Advisor" onClose={() => setOpen(false)}>
          <form action={formAction} className="tab-stack">
            <fieldset className="form-group">
              <legend>Mode</legend>
              <label className="toggle-lbl">
                <input type="radio" name="mode" value="full_crew" defaultChecked /> Full Portfolio (~10–15 min)
              </label>
              <label className="toggle-lbl">
                <input type="radio" name="mode" value="options_desk" /> Options Desk (~1 min)
              </label>
            </fieldset>
            <label className="form-group">
              <span>Model provider</span>
              <select className="input" name="provider" defaultValue={defaultProvider}>
                {PROVIDERS.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.label}
                  </option>
                ))}
              </select>
            </label>
            {result && !result.ok && <div className="inline-error">{result.error}</div>}
            <div className="modal-actions">
              <button type="button" className="btn btn-secondary" onClick={() => setOpen(false)}>
                Cancel
              </button>
              <SubmitButton pendingText="Starting…">Start Run</SubmitButton>
            </div>
          </form>
        </Modal>
      )}
    </>
  );
}

export function Checklist({ runId, items }: { runId: string; items: ChecklistEntry[] }) {
  const [optimistic, setOptimistic] = useOptimistic(items, (state, next: { index: number; checked: boolean }) =>
    state.map((c) => (c.index === next.index ? { ...c, checked: next.checked } : c)),
  );
  const [error, setError] = useState<string | null>(null);
  const [, startTransition] = useTransition();
  const done = optimistic.filter((c) => c.checked).length;

  function toggle(index: number, checked: boolean) {
    startTransition(async () => {
      setOptimistic({ index, checked });
      const res = await setChecklistItem(runId, index, checked);
      setError(res.ok ? null : res.error);
    });
  }

  return (
    <section className="card">
      <div className="row-between">
        <h3 className="sub-title" style={{ margin: 0 }}>
          Pre-Trade Checklist
        </h3>
        <span className={`badge ${done === optimistic.length ? "badge-green" : "badge-blue"}`}>
          {done} / {optimistic.length}
        </span>
      </div>
      <div className="progress-track">
        <div className="progress-fill" style={{ width: `${(done / optimistic.length) * 100}%` }} />
      </div>
      <div className="checklist-list">
        {optimistic.map((item) => (
          <label key={item.index} className={`check-row ${item.checked ? "checked" : ""}`}>
            <input type="checkbox" checked={item.checked} onChange={(e) => toggle(item.index, e.target.checked)} />
            <span>
              <Inline text={item.label} />
            </span>
          </label>
        ))}
      </div>
      {error && <div className="inline-error">{error}</div>}
      {done === optimistic.length && (
        <div className="alert-banner alert-success" style={{ marginTop: 10 }}>
          All pre-trade checks confirmed.
        </div>
      )}
    </section>
  );
}

export function RemoveFromWatchlist({ symbols }: { symbols: string[] }) {
  const [result, setResult] = useState<ActionResult | null>(null);
  const [pending, startTransition] = useTransition();
  return (
    <>
      <button
        type="button"
        className="btn btn-danger btn-sm"
        disabled={pending}
        onClick={() =>
          startTransition(async () => {
            if (!confirm(`Remove ${symbols.join(", ")} from the watchlist?`)) return;
            setResult(await deleteItems("watchlist", symbols));
          })
        }
      >
        {pending ? "Removing…" : `Remove All (${symbols.length})`}
      </button>
      <ResultBanner result={result} />
    </>
  );
}
