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

export type CashAccount = {
  id: number;
  label: string;
  amount: number;
};

export type WatchlistItem = {
  id: number;
  symbol: string;
  reason: string;
};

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

export type BulkImportResult = {
  mode: "add" | "replace";
  dry_run: boolean;
  added: string[];
  updated: string[];
  removed: string[];
  errors: string[];
  total_after: number;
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
  remaining: {
    runs: number;
    track_record_recs: number;
    track_record_scores: number;
  };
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

export type ChecklistEntry = {
  index: number;
  label: string;
  checked: boolean;
};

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
  reports?: Record<
    string,
    {
      markdown: string;
      parsed: ParsedActionPlan | null;
      is_degraded: boolean;
    }
  >;
  checklist?: ChecklistEntry[];
};
