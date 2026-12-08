import type {
  AppSettings,
  BulkImportResult,
  CashAccount,
  Holding,
  OptionsItem,
  RunSummary,
  TrimDbResult,
  WatchlistItem,
} from "./types";

const BASE = "/api/backend";

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), 15000);
  try {
    const res = await fetch(`${BASE}${path}`, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        ...(init?.headers || {}),
      },
      cache: "no-store",
      signal: init?.signal ?? controller.signal,
    });
    if (!res.ok) {
      let msg = `HTTP ${res.status}`;
      try {
        const err = await res.json();
        msg = err?.detail?.errors?.join("; ") || err?.detail || err?.error || msg;
      } catch {
        /* ignore */
      }
      throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
    }
    return (await res.json()) as T;
  } catch (err) {
    if (err instanceof Error && err.name === "AbortError") {
      throw new Error("Request timed out waiting for backend API (:8000)");
    }
    throw err;
  } finally {
    clearTimeout(timeoutId);
  }
}

export function formatLocalDateTime(iso: string | null | undefined, fallback = ""): string {
  if (!iso) return fallback;
  const normalized = /[zZ]|[+-]\d{2}:\d{2}$/.test(iso) ? iso : `${iso}Z`;
  const d = new Date(normalized);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 16).replace("T", " ");
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export type BootstrapPayload = {
  holdings: Holding[];
  watchlist: WatchlistItem[];
  options: OptionsItem[];
  cash_accounts: CashAccount[];
  cash_total: number;
  settings: AppSettings;
  runs: RunSummary[];
  latest_plan_run: RunSummary | null;
  latest_options_run: RunSummary | null;
};

export const api = {
  getBootstrap: () => req<BootstrapPayload>("/api/bootstrap"),

  // Holdings
  getHoldings: () => req<{ items: Holding[] }>("/api/holdings"),
  batchAddHoldings: (items: Record<string, unknown>[]) =>
    req<{ items: Holding[] }>("/api/holdings/batch", { method: "POST", body: JSON.stringify({ items }) }),
  updateHolding: (originalSymbol: string, payload: Record<string, unknown>) =>
    req<{ item: Holding; items: Holding[] }>(`/api/holdings/${encodeURIComponent(originalSymbol)}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  batchDeleteHoldings: (symbols: string[]) =>
    req<{ removed: string[]; items: Holding[] }>("/api/holdings/batch", {
      method: "DELETE",
      body: JSON.stringify({ symbols }),
    }),
  importHoldings: (mode: "add" | "replace", csvText: string, dryRun: boolean) =>
    req<BulkImportResult & { items?: Holding[] }>("/api/holdings/import", {
      method: "POST",
      body: JSON.stringify({ mode, dry_run: dryRun, csv_text: csvText }),
    }),

  // Watchlist
  getWatchlist: () => req<{ items: WatchlistItem[] }>("/api/watchlist"),
  batchAddWatchlist: (items: Record<string, unknown>[]) =>
    req<{ items: WatchlistItem[] }>("/api/watchlist/batch", { method: "POST", body: JSON.stringify({ items }) }),
  updateWatchlist: (originalSymbol: string, payload: { symbol: string; reason: string }) =>
    req<{ item: WatchlistItem; items: WatchlistItem[] }>(`/api/watchlist/${encodeURIComponent(originalSymbol)}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  batchDeleteWatchlist: (symbols: string[]) =>
    req<{ removed: string[]; items: WatchlistItem[] }>("/api/watchlist/batch", {
      method: "DELETE",
      body: JSON.stringify({ symbols }),
    }),
  importWatchlist: (mode: "add" | "replace", csvText: string, dryRun: boolean) =>
    req<BulkImportResult & { items?: WatchlistItem[] }>("/api/watchlist/import", {
      method: "POST",
      body: JSON.stringify({ mode, dry_run: dryRun, csv_text: csvText }),
    }),

  // Options Desk
  getOptions: () => req<{ items: OptionsItem[] }>("/api/options"),
  batchAddOptions: (items: Record<string, unknown>[]) =>
    req<{ items: OptionsItem[] }>("/api/options/batch", { method: "POST", body: JSON.stringify({ items }) }),
  updateOption: (originalSymbol: string, payload: Record<string, unknown>) =>
    req<{ item: OptionsItem; items: OptionsItem[] }>(`/api/options/${encodeURIComponent(originalSymbol)}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  batchDeleteOptions: (symbols: string[]) =>
    req<{ removed: string[]; items: OptionsItem[] }>("/api/options/batch", {
      method: "DELETE",
      body: JSON.stringify({ symbols }),
    }),
  copyToOptions: (symbols: string[]) =>
    req<{ items: OptionsItem[] }>("/api/options/copy-from", {
      method: "POST",
      body: JSON.stringify({ symbols }),
    }),
  importOptions: (mode: "add" | "replace", csvText: string, dryRun: boolean) =>
    req<BulkImportResult & { items?: OptionsItem[] }>("/api/options/import", {
      method: "POST",
      body: JSON.stringify({ mode, dry_run: dryRun, csv_text: csvText }),
    }),

  // Cash & Settings
  getCash: () => req<{ items: CashAccount[]; total: number }>("/api/cash"),
  upsertCash: (label: string, amount: number) =>
    req<{ items: CashAccount[]; total: number }>("/api/cash", {
      method: "PUT",
      body: JSON.stringify({ label, amount }),
    }),
  deleteCash: (label: string) =>
    req<{ items: CashAccount[]; total: number }>(`/api/cash/${encodeURIComponent(label)}`, { method: "DELETE" }),
  getSettings: () => req<AppSettings>("/api/settings"),
  updateSettings: (patch: Partial<AppSettings>) =>
    req<AppSettings>("/api/settings", { method: "PUT", body: JSON.stringify(patch) }),

  // Runs, Reports & Checklist
  getRuns: () => req<{ items: RunSummary[] }>("/api/runs"),
  getLatestRun: (mode?: string) =>
    req<{ run: RunSummary | null }>(`/api/runs/latest${mode ? `?mode=${encodeURIComponent(mode)}` : ""}`),
  getRun: (runId: string) => req<{ run: RunSummary }>(`/api/runs/${encodeURIComponent(runId)}`),
  startRun: (mode: "full_crew" | "options_desk", provider?: string) =>
    req<{ run: RunSummary }>("/api/runs", { method: "POST", body: JSON.stringify({ mode, provider }) }),
  toggleChecklist: (runId: string, idx: number, checked: boolean) =>
    req<{ item: { index: number; label: string; checked: boolean } }>(
      `/api/runs/${encodeURIComponent(runId)}/checklist/${idx}`,
      { method: "PATCH", body: JSON.stringify({ checked }) }
    ),
  trimDatabase: (payload: {
    before_date: string;
    include_runs: boolean;
    include_track_record: boolean;
    keep_latest_run: boolean;
    dry_run: boolean;
  }) =>
    req<TrimDbResult>("/api/admin/trim", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  exportCsvUrl: (resource: "holdings" | "watchlist" | "options") => `${BASE}/api/${resource}/export.csv`,
  htmlBriefingUrl: (runId: string) => `${BASE}/api/runs/${encodeURIComponent(runId)}/action-plan.html`,
};
