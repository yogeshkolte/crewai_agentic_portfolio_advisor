// Shapes returned by the FastAPI backend (api/server.py, db/repository.py).

export type Holding = {
  id: number;
  symbol: string;
  shares: number;
  avg_cost: number;
  sector: string;
  option_type: string;
  strike: number | null;
  expiry: string;
  contracts: number;
};

export type CashAccount = { id: number; label: string; amount: number };

export type WatchlistItem = { id: number; symbol: string; reason: string };

export type OptionsItem = {
  id: number;
  symbol: string;
  bias: string;
  max_risk: string;
  target_dte: number | null;
  notes: string;
};

export type RiskProfile = {
  max_position_pct: number;
  max_sector_pct: number;
  min_cash_pct: number;
  max_new_trades_per_week: number;
  hurdle_return_pct: number;
};

export type AppSettings = {
  risk_profile: RiskProfile;
  model_provider: string;
  options_desk_enabled: boolean;
  covered_calls_enabled: boolean;
};

export type ListResource = "holdings" | "watchlist" | "options";

export type BulkImportResult = {
  mode: "add" | "replace";
  dry_run: boolean;
  added: string[];
  updated: string[];
  removed: string[];
  errors: string[];
  total_after: number;
};

export type TrimRequest = {
  before_date: string;
  include_runs: boolean;
  include_track_record: boolean;
  keep_latest_run: boolean;
  dry_run: boolean;
};

export type TrimDbResult = {
  before_date: string;
  dry_run: boolean;
  include_runs: boolean;
  include_track_record: boolean;
  keep_latest_run: boolean;
  runs: number;
  run_ids: string[];
  run_reports: number;
  checklist_items: number;
  track_record_recs: number;
  track_record_scores: number;
  total_rows: number;
  remaining: { runs: number; track_record_recs: number; track_record_scores: number };
  oldest_remaining_run: string | null;
  vacuumed?: boolean;
};

export type TopAction = {
  priority: string;
  symbol: string;
  action: string;
  size: string;
  level: string;
  stop: string;
  rationale: string;
  conviction: string;
};

export type EventRow = {
  date: string;
  event: string;
  affected?: string;
  action: string;
  days_away: number | null;
  is_overlap: boolean;
  is_key_catalyst: boolean;
};

export type ParsedActionPlan = {
  title: string;
  report_date: string;
  degraded_banner: string;
  risk_alert: string;
  data_warnings: string[];
  next_review: string;
  top_actions: TopAction[];
  holdings_rows: {
    symbol: string;
    weight: string;
    thesis: string;
    technical: string;
    decision: string;
    is_actionable: boolean;
  }[];
  watchlist_rows: {
    symbol: string;
    verdict: string;
    entry: string;
    trigger: string;
    is_actionable: boolean;
  }[];
  watchlist_keep_watching: string;
  events_rows: EventRow[];
  checklist_items: string[];
};

export type ChecklistEntry = { index: number; label: string; checked: boolean };

export type RunReport = { markdown: string; parsed: ParsedActionPlan | null; is_degraded: boolean };

export type RunMode = "full_crew" | "options_desk";

export type RunSummary = {
  id: string;
  mode: string;
  provider: string;
  status: string;
  current_step: string;
  started_at: string | null;
  finished_at: string | null;
  duration_sec: number | null;
  est_cost_usd: number | null;
  tokens_in: number;
  tokens_out: number;
  degraded_count: number;
  data_issues_count: number;
  error: string;
  summary_md: string;
  tasks: Record<string, unknown>[];
  reports?: Record<string, RunReport>;
  checklist?: ChecklistEntry[];
};

export type Bootstrap = {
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

export const ACTIVE_RUN_STATUSES = ["queued", "fetching", "running"];

export function isActive(run: RunSummary | null | undefined): boolean {
  return !!run && ACTIVE_RUN_STATUSES.includes(run.status);
}

// Result every Server Action returns, so forms can show the outcome inline.
export type ActionResult<T = unknown> =
  | { ok: true; message: string; data?: T }
  | { ok: false; error: string };

export const PROVIDERS: { id: string; label: string }[] = [
  { id: "deepseek", label: "DeepSeek (economical)" },
  { id: "gemini", label: "Gemini" },
  { id: "openai", label: "OpenAI" },
  { id: "anthropic", label: "Anthropic" },
];
