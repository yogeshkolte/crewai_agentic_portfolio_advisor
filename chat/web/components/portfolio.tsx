"use client";
// Cash accounts and risk/model settings forms (Server Actions via useActionState).
import { useActionState } from "react";
import { deleteCash, saveCash, saveSettings } from "@/app/actions";
import { ResultBanner, SubmitButton } from "@/components/ui";
import { formatUsd } from "@/lib/format";
import { PROVIDERS, type AppSettings, type CashAccount, type RiskProfile } from "@/lib/types";

export function CashPanel({ accounts, total }: { accounts: CashAccount[]; total: number }) {
  const [saved, saveAction] = useActionState(saveCash, null);
  const [removed, removeAction] = useActionState(deleteCash, null);
  return (
    <div className="card tab-stack">
      <div className="row-between">
        <h3 className="sub-title" style={{ margin: 0 }}>
          Cash Accounts
        </h3>
        <strong>Total: {formatUsd(total)}</strong>
      </div>
      <form className="inline-form" action={saveAction}>
        <input className="input" name="label" placeholder="Account label (no account numbers)" required aria-label="Account label" />
        <input className="input" name="amount" placeholder="Amount ($)" type="number" step="any" required aria-label="Amount" />
        <SubmitButton pendingText="Saving…">Save</SubmitButton>
      </form>
      <ResultBanner result={saved} />
      <ResultBanner result={removed} />
      <div className="compact-rows">
        {accounts.length === 0 && <p className="muted">No cash accounts yet.</p>}
        {accounts.map((c) => (
          <form key={c.label} className="row-between compact-row" action={removeAction}>
            <span>{c.label}</span>
            <div className="row-gap">
              <strong>{formatUsd(c.amount)}</strong>
              <input type="hidden" name="label" value={c.label} />
              <SubmitButton className="btn-icon" pendingText="…">
                <span aria-label={`Remove ${c.label}`}>✕</span>
              </SubmitButton>
            </div>
          </form>
        ))}
      </div>
    </div>
  );
}

const RISK_FIELDS: { name: keyof RiskProfile; label: string; min: number; max: number }[] = [
  { name: "max_position_pct", label: "Max Single Position (%)", min: 1, max: 25 },
  { name: "max_sector_pct", label: "Max Sector Weight (%)", min: 5, max: 60 },
  { name: "min_cash_pct", label: "Min Cash Floor (%)", min: 0, max: 50 },
  { name: "max_new_trades_per_week", label: "Max New Trades / Week", min: 1, max: 15 },
  { name: "hurdle_return_pct", label: "Hurdle Return (%)", min: 1, max: 50 },
];

export function SettingsForm({ settings }: { settings: AppSettings }) {
  const [result, action] = useActionState(saveSettings, null);
  return (
    <form className="card tab-stack" action={action}>
      <h3 className="sub-title" style={{ margin: 0 }}>
        Risk Limits &amp; Model Settings
      </h3>
      <div className="settings-grid">
        {RISK_FIELDS.map((f) => (
          <label key={f.name} className="form-group">
            <span>{f.label}</span>
            <input
              className="input"
              type="number"
              step="any"
              name={f.name}
              min={f.min}
              max={f.max}
              required
              defaultValue={settings.risk_profile[f.name] ?? ""}
            />
          </label>
        ))}
        <label className="form-group">
          <span>Default Model Provider</span>
          <select className="input" name="model_provider" defaultValue={settings.model_provider}>
            {PROVIDERS.map((p) => (
              <option key={p.id} value={p.id}>
                {p.label}
              </option>
            ))}
          </select>
        </label>
        <label className="toggle-lbl" style={{ alignSelf: "end", paddingBottom: 8 }}>
          <input type="checkbox" name="options_desk_enabled" defaultChecked={settings.options_desk_enabled} />
          <span>Include Options Desk in full runs</span>
        </label>
      </div>
      <SubmitButton pendingText="Saving…">Save Risk &amp; Model Settings</SubmitButton>
      <ResultBanner result={result} />
    </form>
  );
}
