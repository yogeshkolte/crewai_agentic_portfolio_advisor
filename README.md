# CrewAI Portfolio Advisor

[![Python](https://img.shields.io/badge/python-3.10%E2%80%933.13-blue)](https://www.python.org/)
[![Built with CrewAI](https://img.shields.io/badge/built%20with-CrewAI-orange)](https://www.crewai.com/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

A multi-agent AI stock portfolio advisor and Level 4 options strategy desk built with [CrewAI](https://www.crewai.com/). Nine specialized agents analyze your holdings, watchlist, options ideas, earnings calendar, market regime, and portfolio risk — delivering a dated, prioritized **Action Plan** (`Hold`, `Add`, `Trim`, `Exit`, `Buy` with entry levels and stops) in a mobile-first web app, standalone HTML briefing, or CLI.

> **Not investment advice.** This is a research tool. It never places trades. Verify everything before acting on it.

![CrewAI Multi-Agent Portfolio Advisor Architecture](docs/images/agents_architecture.jpg)

---

## Quickstart

### Prerequisites
- Python 3.10–3.13, [`uv`](https://docs.astral.sh/uv/), and Node.js 20+ (only needed for the web app).

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
uv tool install 'crewai[tools]'
```

### Option A — Mobile-First Web App (Recommended)

Manage your portfolio, watchlist, cash, options desk tickers, risk limits, live stock chat, and runs from your browser or phone with zero manual CSV editing.

```bash
git clone https://github.com/<your-account>/crewai_agentic_portfolio_advisor.git
cd crewai_agentic_portfolio_advisor
uv sync
```

Create `.env` in the project root:

```bash
GEMINI_API_KEY=...          # default provider (Gemini 4) + guardrail judge
SERPER_API_KEY=...          # web search (https://serper.dev)
# DEEPSEEK_API_KEY=sk-...   # optional economical provider (~$0.15-$0.19 off-peak/run)
# FINNHUB_API_KEY=...       # optional earnings/news backup (free at https://finnhub.io)
# SEC_USER_AGENT="Your Name you@example.com"  # optional SEC EDGAR fundamentals backup
```

Launch the full stack (FastAPI backend + SQLite auto-seeder + Next.js PWA):

```bash
./start_web.sh
```

- Open **`http://localhost:3000`** on your computer, or **`http://<your-mac-ip>:3000`** on your phone (same Wi-Fi).
- Use **Bulk Import (`Add / Merge` or `Replace All` with diff preview)** in the **Portfolio** and **Options** tabs to load your positions, then tap **Run Analysis** on the **Plan** tab.

### Option B — CLI Only

```bash
uv sync
cp data/portfolio.example.csv data/portfolio.csv
cp data/watchlist.example.csv data/watchlist.csv
cp data/options.example.csv data/options.csv
cp data/cash.example.csv data/cash.csv
# edit data/*.csv and create .env (above), then run:
crewai run
```

- Reports are written to `output/YYYYMMDD_*.md` and archived under `output/runs/<timestamp>/`.
- A local Streamlit report viewer (`ui/app.py`) opens automatically when `crewai run` finishes (`REPORT_VIEWER=off` disables).
- Run the **Level 4 Options Strategy Desk** standalone anytime: `uv run python options_strategist.py` (or `--symbols AAPL,MSFT` / `--dry-run`).

---

## Agents at a Glance

A run executes in four stages: pre-fetch market data once (`data_snapshot.py`) → **Events Calendar** → **5 parallel specialists** → **Risk Manager** → **Portfolio Manager** (normalized by `report_formatter.py`).

| Stage | Agent | Role | Default Model (`gemini`) | Output |
| :---: | --- | --- | --- | --- |
| 1 | **Events Calendar Clerk** | Earnings, dividends & official US macro dates | `gemini-4-hydrogen` (low) | `events_calendar.md` |
| 2 | **Watchlist Screener** | Ranks watchlist vs hurdle return & diversification | `gemini-4-hydrogen` (low) | `03_watchlist_screen.md` |
| 2 | **Market Intelligence** | Macro regime, breadth, credit spreads & news | `gemini-3.8-flash` (med) | `01_market_context.md` |
| 2 | **Fundamental Analyst** | Valuation, FCF, thesis & peer multiples | `gemini-4-neon` (med) | `02_holdings_fundamentals.md` |
| 2 | **Technical Analyst** | Trend, RSI, support/resistance & volume | `gemini-4-hydrogen` (low) | `04_technicals.md` |
| 2 | **Options Strategy Desk** | Level 4 calls & puts strategies (`options.csv`) | `gemini-4-neon` (med) | `08_options_strategies.md` |
| 3 | **Risk Manager** | Position/sector limits, beta, stress & biases | `gemini-4-neon` (med) | `06_risk.md` |
| 4 | **Portfolio Manager** | Final ranked Action Plan with entries & stops | `gemini-4-neon` (med) | `07_action_plan.md` |
| *Opt.* | **Options Income Strategist** | Covered calls on holdings *(off by default)* | strong tier | `05_covered_calls.md` |

- Toggle **Options Strategy Desk** in `crewai run`: `uv run python scripts/toggle_options_strategist.py off|on`
- Toggle **Covered Calls**: `uv run python scripts/toggle_covered_calls.py on|off`
- **Live Stock Chat** (`chat/server.py`, `stock_chat` fast tier) is built into the web app's **Chat** tab for real-time single-ticker Q&A.
- Deep dive on execution flow and internals: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · Benchmarks & token tuning: [docs/OPTIMIZATION.md](docs/OPTIMIZATION.md).

---

## Web App & Cloud Self-Hosting

The 5-tab Next.js 16 PWA (`chat/web/`) + FastAPI backend (`api/server.py`) uses **local SQLite (`data/advisor.db`)** by default and switches cleanly to **free Neon PostgreSQL** in the cloud via `DATABASE_URL`.

- **5 Mobile-First Tabs:** **Plan** (Breach/Catalyst banners, Trade Cards, persistent Pre-Trade Checklist, live run progress, 1-tap watchlist cleanup), **Portfolio** (Holdings, Watchlist, Cash & Risk Limits), **Options** (Level 4 Options Desk), **Reports** (cross-tab Symbol Spotlight, Run History, HTML Briefing download), and **Chat** (Live Stock Chat).
- **Bulk Import & Batch Ops:** Every list supports **CSV upload or text paste** in `Add / Merge` or `Replace All` mode with a **live dry-run diff preview**, **multi-select Batch Delete**, **Copy to Options Desk**, and **CSV Export**.
- **Cloud-Agnostic & Single-Owner Locked Down:** Deploy to **Google Cloud Run** (`deploy/gcp_deploy.sh`) or **AWS (ECS Fargate + App Runner / Vercel)** with 3-layer Google OAuth2 allowlist auth (`AUTH_MODE=google`, `ALLOWED_EMAILS=you@gmail.com`). See [deploy/DEPLOY.md](deploy/DEPLOY.md).

---

## Choosing Models

All model routing lives in [`models.jsonc`](models.jsonc) by tier (`fast`, `research`, `strong`, `judge`):

| Provider | Fast | Research | Strong | Judge | Env Key |
| --- | --- | --- | --- | --- | --- |
| **`gemini`** *(default)* | `gemini-4-hydrogen` (low) | `gemini-3.8-flash` (med) | `gemini-4-neon` (med) | `gemini-4-hydrogen` (low) | `GEMINI_API_KEY` |
| `deepseek` | `deepseek-flash` (low) | `deepseek-flash` (low) | `deepseek-v4-pro` (high/low) | `gemini-4-hydrogen` (min) | `DEEPSEEK_API_KEY` + `GEMINI_API_KEY` |
| `openai` | `gpt-5-mini` (low) | `gpt-5-mini` (med) | `gpt-5` (med) | `gpt-5-mini` (min) | `OPENAI_API_KEY` |
| `anthropic` | `claude-haiku-5-5` | `claude-sonnet-5-5` | `claude-opus-5-5` (med) | `claude-haiku-5-5` | `ANTHROPIC_API_KEY` |

```bash
uv run python models.py                                   # inspect active models & API keys
uv run python models.py use deepseek                      # switch default provider
MODEL_PROVIDER=openai crewai run                          # one-off provider override
uv run python scripts/run_task.py plan --provider gemini  # test a single task on another provider
```

Per-agent overrides can be mixed under `"agents"` in `models.jsonc`. For Anthropic, run `uv add "crewai[anthropic]"` once (`google-genai`, `openai`, and `deepseek` work out of the box after `uv sync`).

---

## Risk Limits & Options Strategy Desk

### Risk Limits
Configure in the **Web App → Portfolio → Risk** tab (stored in SQLite/Postgres) or under `inputs.risk_profile` in `crew.jsonc` (CLI fallback). Both the data tools (`portfolio_analytics`, watchlist scoring) and deterministic guardrails enforce these live on every run:

| Setting | Default | Enforced By |
| --- | :---: | --- |
| `max_position_pct` | `10%` | Position weight breaches + Action Plan guardrail |
| `max_sector_pct` | `30%` | Sector concentration breaches in Risk & Watchlist |
| `min_cash_pct` | `5%` | Cash floor check across all accounts |
| `max_new_trades_per_week` | `3` | Overtrading limit in Action Plan |
| `hurdle_return_pct` | `10%` | Valuation hurdle for Holdings & Watchlist Screener |
| `covered_calls.*` | `0.20–0.30 Δ` / `30–45 DTE` | Hard bounds (`0.10–0.40 Δ`, `≤90 DTE`, no unapproved earnings) |

### Dedicated Level 4 Options Strategy Desk
Backed by the reusable CrewAI skill [`skills/options-strategy-desk/SKILL.md`](skills/options-strategy-desk/SKILL.md) and full calls+puts Black-Scholes Greeks & vol pre-fetcher (`tools/options_strategy_chain.py`), it evaluates every ticker in `options` (`data/options.csv` or DB) across vertical spreads, iron condors, calendars/diagonals, PMCC, covered calls, CSPs, collars, and Level 4 naked puts/strangles (with margin & ±15% stress sizing) — or outputs `NO TRADE` when edge or liquidity is missing.

```bash
uv run python options_strategist.py                           # run on data/options.csv
uv run python options_strategist.py --symbols AAPL,MSFT,COPX  # ad-hoc tickers
uv run python options_strategist.py --dry-run                 # inspect Greeks & vol dossier (0 LLM tokens)
```

---

## Data Sources, Guardrails & Track Record

- **Market Data (Free):** Yahoo Finance (`yfinance`) with batched OHLCV prefetching, retries, and short-lived `.cache/`; official US Fed/BLS/BEA release dates (`data/macro_calendar.csv`); Finnhub backup for news/earnings; SEC EDGAR backup for 10-K financials; FRED credit spreads; Serper web search + allowlisted Markdown article reader (`hooks.py`). Yahoo & Serper only ever see ticker symbols and search queries.
- **Multi-Layer Guardrails (`guardrails.py` & `hooks.py`):**
  - Blocks any trading/order tools, enforces per-task search/scrape budgets (`TOOL_BUDGETS=off` disables) and domain allowlist (`SCRAPE_ALLOWLIST=off` disables), and screens web pages for prompt injection.
  - Validates inputs before start, runs deterministic checks + plain-English LLM review (`GUARDRAIL_JUDGE_MODEL`) on every task, degrades gracefully on non-safety retries (safety failures always abort), and normalizes every final Action Plan via `report_formatter.py`.
- **Track Record (`track_record.py`):** Crew memory is intentionally off (`"memory": false`) so stale prices never leak across runs. Instead, `track_record.py` logs past Top 5 recommendations and watchlist scores, benchmarks them vs `SPY`, and feeds live hit-rate evidence back into the next run (`uv run python track_record.py`).

---

## Reference & Troubleshooting

<details>
<summary><strong>Project structure</strong></summary>

```text
crewai_agentic_portfolio_advisor/
├── crew.jsonc                 # crew settings, risk limits, and task DAG
├── models.jsonc / models.py   # provider & per-agent model/reasoning routing
├── start_web.sh               # one-command local launcher (FastAPI + Next.js PWA)
├── worker.py                  # cloud-agnostic run worker (local, Cloud Run Job, AWS ECS)
├── api/                       # FastAPI backend (CRUD, bulk import, batch ops, runs, Live Chat)
├── db/                        # SQLAlchemy 2.0 (local SQLite default / cloud Postgres) + seed.py
├── chat/                      # Live Stock Chat CrewAI Flow + 5-tab Next.js 16 PWA (chat/web/)
├── deploy/                    # gcp_deploy.sh + DEPLOY.md (Neon, OAuth lockdown, GCP & AWS)
├── Dockerfile.api             # Python image for advisor-api and advisor-worker
├── docker-compose.yml         # local Docker stack
├── agents/                    # per-agent JSONC configs (role, tools, skills, limits)
├── agent_profiles.yaml        # all agent goals and backstories
├── task_profiles.yaml         # all task descriptions and expected outputs
├── skills/                    # reusable CrewAI skills (options-strategy-desk/SKILL.md)
├── tools/                     # yfinance, Greeks/vol, peer multiples, web_reader tools
├── guardrails.py / hooks.py   # validation, task checks, safety blocks, budgets & allowlist
├── data_snapshot.py           # single run-start market data pre-fetcher
├── market_data.py             # batched OHLCV prefetch, retries, cache, Finnhub/EDGAR
├── market_internals.py        # breadth, FRED credit spreads, relative leadership
├── track_record.py            # SPY-relative scorecard of past plans & watchlist scores
├── observability.py           # output/runs/<ts>/ summaries, costs, live progress snapshots
├── report_formatter.py        # canonical Action Plan normalizer & standalone HTML export
├── options_strategist.py      # standalone Level 4 Options Strategy Desk runner
├── ui/                        # local Streamlit viewer (app.py + styling.py)
├── data/                      # macro_calendar.csv + *.example.csv templates
├── scripts/                   # run_task.py, resume_run.py, toggle_*.py, premarket_snapshot.py
└── docs/                      # ARCHITECTURE.md, OPTIMIZATION.md, images/
```

Keep `guardrails.py` and `hooks.py` in the root, and keep `tools/<name>.py` matching `"custom:<name>"` in `agents/*.jsonc`.

</details>

<details>
<summary><strong>CSV input formats (for CLI or Bulk Import)</strong></summary>

- **`data/portfolio.csv`:** `symbol`, `shares`, `avg_cost` (required); optional `sector`, `option_type` (`call`), `strike`, `expiry` (`YYYY-MM-DD`), `contracts` (must be covered by `100 × contracts` shares).
- **`data/watchlist.csv`:** `symbol`, `reason`.
- **`data/options.csv`:** `symbol` (required); optional `bias`, `max_risk`, `target_dte`, `notes`.
- **`data/cash.csv`:** `account` (label like `Brokerage`/`IRA` — never an account number), `amount` (in USD; use `0` if none).

</details>

<details>
<summary><strong>Editing agents, tasks &amp; running a single task</strong></summary>

All prompts live in [`agent_profiles.yaml`](agent_profiles.yaml) and [`task_profiles.yaml`](task_profiles.yaml) (4-space indented YAML `|-` blocks). Validate edits before running:

```bash
uv run python agent_profiles.py                         # validate agent_profiles.yaml
uv run python task_profiles.py                          # validate task_profiles.yaml
uv run python scripts/run_task.py --list                # list task short names
uv run python scripts/run_task.py events                # run one task only
uv run python scripts/run_task.py plan --model deepseek/deepseek-v4-pro --effort high
```

Set `"human_input": true` on `portfolio_action_plan_task` in `crew.jsonc` if you want CLI runs to pause for terminal approval before saving.

</details>

<details>
<summary><strong>Run reports, HTML export, Streamlit viewer &amp; pre-market snapshot</strong></summary>

- **Run logs & costs:** Every run writes `summary.md`, `events.jsonl`, and timestamped report copies to `output/runs/<date_time>/`. Cost estimates come from `PRICES` in `observability.py`.
- **Standalone HTML briefing:**
  ```bash
  uv run python report_formatter.py -i                                              # normalize latest plan
  uv run python report_formatter.py output/20261207_07_action_plan.md --html --open # export & open HTML
  ```
- **Local Streamlit viewer:** `uv run streamlit run ui/app.py` (localhost-only via `.streamlit/config.toml`).
- **Pre-market snapshot:** `uv run python scripts/premarket_snapshot.py` writes exact Yahoo pre-market prices, levels, earnings flags, and futures/VIX backdrop to `output/premarket/`.

</details>

<details>
<summary><strong>Resuming failed runs &amp; troubleshooting</strong></summary>

Tasks save checkpoints to `.checkpoints/` after each completion. Resume from the last finished task with guardrails and custom tools intact:

```bash
uv run python scripts/resume_run.py          # resume latest checkpoint
uv run python scripts/resume_run.py --list   # list recent checkpoints
```

| Error | Fix |
| --- | --- |
| `No module named ...` | Run `uv sync` (or `rm -rf .venv && uv sync` if you moved/renamed the folder). |
| `Anthropic native provider not available` | Run `uv add "crewai[anthropic]"`. |
| `Input file not found: data/portfolio.csv` | Copy `data/*.example.csv` → `data/*.csv` or launch `./start_web.sh`. |
| `short calls are not fully covered` | Each short call contract requires 100 shares on the same row. |
| Report starts with `DEGRADED REPORT` | Check `output/runs/<ts>/summary.md` and `rejected_<task>_*.md` for the guardrail failure reason. |
| Quick environment check | `uv run --no-sync python -c "import crewai, yfinance, pandas; print('ok')"` |

</details>
