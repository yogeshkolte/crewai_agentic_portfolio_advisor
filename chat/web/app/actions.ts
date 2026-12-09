"use server";
// Every mutation in the app. Each action re-checks the session (Server Actions are reachable by
// direct POST), calls the backend, and on success re-renders the current route with fresh data.
import { refresh } from "next/cache";
import { backendFetch } from "@/lib/backend";
import { toSymbol } from "@/lib/format";
import { requireViewer } from "@/lib/session";
import type {
  ActionResult,
  BulkImportResult,
  ListResource,
  RunMode,
  RunSummary,
  TrimDbResult,
  TrimRequest,
} from "@/lib/types";

const RESOURCES: ListResource[] = ["holdings", "watchlist", "options"];
const MODES: RunMode[] = ["full_crew", "options_desk"];

async function perform<T>(
  work: () => Promise<T>,
  message: (result: T) => string,
  { rerender = true }: { rerender?: boolean } = {},
): Promise<ActionResult<T>> {
  try {
    await requireViewer();
    const result = await work();
    if (rerender) refresh();
    return { ok: true, message: message(result), data: result };
  } catch (err) {
    return { ok: false, error: err instanceof Error ? err.message : String(err) };
  }
}

function text(fd: FormData, key: string): string {
  return String(fd.get(key) ?? "").trim();
}

function num(fd: FormData, key: string): number | null {
  const raw = text(fd, key);
  if (!raw) return null;
  const n = Number(raw);
  if (!Number.isFinite(n)) throw new Error(`${key.replace(/_/g, " ")} must be a number`);
  return n;
}

function required(fd: FormData, key: string): number {
  const n = num(fd, key);
  if (n === null) throw new Error(`${key.replace(/_/g, " ")} is required`);
  return n;
}

function checkResource(resource: ListResource): void {
  if (!RESOURCES.includes(resource)) throw new Error(`Unknown list: ${resource}`);
}

// ---------------------------------------------------------------------------------------------
// Form actions (used with useActionState; they also work before the page's JavaScript loads)
// ---------------------------------------------------------------------------------------------

export async function addHolding(_prev: ActionResult | null, fd: FormData): Promise<ActionResult> {
  return perform(async () => {
    const symbol = toSymbol(fd.get("symbol"));
    await backendFetch("/api/holdings/batch", {
      method: "POST",
      body: {
        items: [{ symbol, shares: required(fd, "shares"), avg_cost: required(fd, "avg_cost"), sector: text(fd, "sector") }],
      },
    });
    return symbol;
  }, (symbol) => `Saved ${symbol}.`);
}

export async function addWatchlistTickers(_prev: ActionResult | null, fd: FormData): Promise<ActionResult> {
  return perform(
    async () => {
      const tickers = text(fd, "tickers");
      if (!tickers) throw new Error("Enter one or more tickers.");
      return backendFetch<BulkImportResult>("/api/watchlist/import", {
        method: "POST",
        body: { mode: "add", dry_run: false, csv_text: tickers },
      });
    },
    (r) => `Added ${r.added.length} ticker(s)${r.updated.length ? `, ${r.updated.length} already listed` : ""}.`,
  );
}

export async function addOption(_prev: ActionResult | null, fd: FormData): Promise<ActionResult> {
  return perform(async () => {
    const symbol = toSymbol(fd.get("symbol"));
    await backendFetch("/api/options/batch", {
      method: "POST",
      body: {
        items: [{ symbol, bias: text(fd, "bias"), max_risk: text(fd, "max_risk"), target_dte: num(fd, "target_dte") }],
      },
    });
    return symbol;
  }, (symbol) => `Saved ${symbol} to the Options Desk.`);
}

export async function saveCash(_prev: ActionResult | null, fd: FormData): Promise<ActionResult> {
  return perform(async () => {
    const label = text(fd, "label");
    if (!label) throw new Error("Account label is required.");
    await backendFetch("/api/cash", { method: "PUT", body: { label, amount: required(fd, "amount") } });
    return label;
  }, (label) => `Saved cash account "${label}".`);
}

export async function deleteCash(_prev: ActionResult | null, fd: FormData): Promise<ActionResult> {
  return perform(async () => {
    const label = text(fd, "label");
    await backendFetch(`/api/cash/${encodeURIComponent(label)}`, { method: "DELETE" });
    return label;
  }, (label) => `Removed cash account "${label}".`);
}

export async function saveSettings(_prev: ActionResult | null, fd: FormData): Promise<ActionResult> {
  return perform(async () => {
    await backendFetch("/api/settings", {
      method: "PUT",
      body: {
        risk_profile: {
          max_position_pct: required(fd, "max_position_pct"),
          max_sector_pct: required(fd, "max_sector_pct"),
          min_cash_pct: required(fd, "min_cash_pct"),
          max_new_trades_per_week: required(fd, "max_new_trades_per_week"),
          hurdle_return_pct: required(fd, "hurdle_return_pct"),
        },
        model_provider: text(fd, "model_provider"),
        options_desk_enabled: fd.get("options_desk_enabled") === "on",
      },
    });
  }, () => "Settings saved.");
}

export async function startRun(_prev: ActionResult | null, fd: FormData): Promise<ActionResult> {
  return perform(async () => {
    const mode = text(fd, "mode") as RunMode;
    if (!MODES.includes(mode)) throw new Error(`Unknown run mode: ${mode}`);
    const provider = text(fd, "provider") || undefined;
    // Remember the choice: the saved provider is the default the next time the dialog opens.
    if (provider) await backendFetch("/api/settings", { method: "PUT", body: { model_provider: provider } });
    const res = await backendFetch<{ run: RunSummary }>("/api/runs", { method: "POST", body: { mode, provider } });
    return res.run;
  }, (run) => `Started ${run.mode === "options_desk" ? "Options Desk" : "Full Review"} (${run.provider}).`);
}

// ---------------------------------------------------------------------------------------------
// Programmatic actions (called from client event handlers)
// ---------------------------------------------------------------------------------------------

export async function updateItem(
  resource: ListResource,
  originalSymbol: string,
  payload: Record<string, unknown>,
): Promise<ActionResult> {
  return perform(async () => {
    checkResource(resource);
    await backendFetch(`/api/${resource}/${encodeURIComponent(originalSymbol)}`, { method: "PUT", body: payload });
    return String(payload.symbol ?? originalSymbol);
  }, (symbol) => `Updated ${symbol}.`);
}

export async function deleteItems(resource: ListResource, symbols: string[]): Promise<ActionResult> {
  return perform(async () => {
    checkResource(resource);
    const res = await backendFetch<{ removed: string[] }>(`/api/${resource}/batch`, {
      method: "DELETE",
      body: { symbols },
    });
    return res.removed;
  }, (removed) => (removed.length ? `Removed ${removed.join(", ")}.` : "Nothing to remove."));
}

export async function copyToOptions(symbols: string[]): Promise<ActionResult> {
  return perform(
    () => backendFetch("/api/options/copy-from", { method: "POST", body: { symbols } }),
    () => `Copied ${symbols.length} symbol(s) to the Options Desk.`,
  );
}

export async function importList(
  resource: ListResource,
  mode: "add" | "replace",
  csvText: string,
  dryRun: boolean,
): Promise<ActionResult<BulkImportResult>> {
  return perform(
    async () => {
      checkResource(resource);
      if (!csvText.trim()) throw new Error("Paste tickers or CSV, or choose a .csv file first.");
      return backendFetch<BulkImportResult>(`/api/${resource}/import`, {
        method: "POST",
        body: { mode, dry_run: dryRun, csv_text: csvText },
      });
    },
    (r) => (dryRun ? "Preview ready." : `Import applied: +${r.added.length} ~${r.updated.length} -${r.removed.length}.`),
    { rerender: !dryRun },
  );
}

export async function setChecklistItem(runId: string, index: number, checked: boolean): Promise<ActionResult> {
  return perform(
    () =>
      backendFetch(`/api/runs/${encodeURIComponent(runId)}/checklist/${index}`, {
        method: "PATCH",
        body: { checked },
      }),
    () => (checked ? "Checked." : "Unchecked."),
  );
}

export async function trimDatabase(req: TrimRequest): Promise<ActionResult<TrimDbResult>> {
  return perform(
    () => backendFetch<TrimDbResult>("/api/admin/trim", { method: "POST", body: req }),
    (r) =>
      req.dry_run
        ? "Preview ready."
        : `Trimmed ${r.runs} run(s), ${r.run_reports} report(s), ${r.checklist_items} checklist item(s)` +
          (r.track_record_recs || r.track_record_scores
            ? `, ${r.track_record_recs} track-record rec(s), ${r.track_record_scores} score(s)`
            : "") +
          ` older than ${r.before_date}.`,
    { rerender: !req.dry_run },
  );
}
