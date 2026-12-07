# How the Portfolio Advisor crew works in CrewAI

How CrewAI loads and runs the nine agents (including the dedicated Level 4 Options Strategy Desk), how data flows between tasks, and why each setting has the value it has. Written for CrewAI 1.15.

## What `crewai run` does

`crewai run` turns two kinds of JSONC files into Python objects, then starts one kickoff. Nothing runs until every agent, tool and task has loaded, so a broken reference fails in seconds, not mid-run.

1. **Load the crew.** `crewai.project.crew_loader.load_crew` reads `crew.jsonc` (crew settings, inputs, risk profile, tasks) and each `agents/<name>.jsonc` (role, goal, backstory, model, tools, skills, limits).
2. **Build the agents.** Each agent's `"llm"` is a Python reference, `{"python": "models.<agent>"}`. CrewAI reads that attribute from `models.py`, which looks up the agent's tier and the chosen provider in `models.jsonc` and returns an `LLM` object. A `deepseek/...` model goes through CrewAI's OpenAI-compatible client to api.deepseek.com; Anthropic and Gemini use CrewAI's native clients. Because the model is picked at load time, `MODEL_PROVIDER=openai crewai run` switches every agent without editing a file. Agents with a `"skills"` entry (e.g., `options_strategist` loading `skills/options-strategy-desk/SKILL.md`) attach reusable institutional playbooks natively via CrewAI's skills loader.
3. **Load the tools.** Each `custom:<name>` entry imports `tools/<name>.py` and takes the first `BaseTool` subclass in it (including `custom:web_reader` for `trafilatura` Markdown extraction, `custom:peer_multiples` for batch peer valuation, and `custom:options_strategy_chain` for full calls+puts Greeks and volatility diagnostics). Built-in tools (Serper web search) load by name.
4. **Resolve Python references.** Every `{"python": "module.attr"}` (guardrails, before/after kickoff callbacks) is imported from the project root, so `guardrails.py`, `observability.py` and `hooks.py` sit beside `crew.jsonc`.
5. **Kick off and exit.** With `CREWAI_DMN=1` in `.env`, CrewAI skips its full-screen display and input prompts, prints plain output, and the process ends when the action plan is saved.

## Kickoff and the run timeline

The run fetches all market data once, before any agent starts, then each task gets only its slice.

```mermaid
flowchart TD
    B["<b>Before kickoff</b><br/>validate_inputs checks the CSVs<br/>data_snapshot fetches all market data once<br/>options_strategy_chain prefetches options.csv (when enabled)<br/>start_run opens the run folder"]
    E["<b>Events calendar</b><br/>sync · fast tier · runs first"]
    subgraph P["parallel (async)"]
        M["<b>Market context</b><br/>research tier<br/>context: []"]
        H["<b>Fundamentals</b><br/>strong tier<br/>context: events"]
        W["<b>Watchlist screen</b><br/>fast tier<br/>context: events"]
        T["<b>Technicals</b><br/>fast tier<br/>context: events"]
        O["<b>Options strategy</b><br/>strong tier · skill<br/>context: [] · options.csv"]
    end
    R["<b>Risk assessment</b><br/>sync · waits for parallel tasks · strong tier"]
    A["<b>Action plan</b><br/>sync · strong tier · reads six core reports<br/>formatted by report_formatter.py"]
    F["<b>After kickoff</b><br/>finish_run writes summary.md; viewer opens"]
    B --> E
    E --> M & H & W & T & O
    M & H & W & T & O --> R
    R --> A --> F
```

- **Before-kickoff callbacks** run in order: `guardrails.validate_inputs` checks the CSVs, sets `file_date`, calls `data_snapshot.build` (filling `{data_*}` and saving `output/YYYYMMDD_00_data_snapshot.md`), and—when `options_strategy_task` is enabled in `crew.jsonc`—runs `tools.options_strategy_chain.build_options_dossier` on `data/options.csv` to fill `{data_options}` in parallel; then `observability.start_run` opens the run folder.
- **Standalone Options Desk mode.** `options_strategist.py` can also run the Options Strategy Desk agent completely on its own (`uv run python options_strategist.py`, reading `data/options.csv` or `--symbols`), reusing the same `skills/options-strategy-desk/SKILL.md` skill, `tools/options_strategy_chain.py` pre-fetcher, `guardrails.check_options_strategy`, and `observability.py` run reports without invoking the rest of the crew. Toggle inclusion in `crewai run` anytime with `uv run python scripts/toggle_options_strategist.py on|off`.
- **Interpolation.** CrewAI replaces every `{placeholder}` in agent goals and backstories, task descriptions and `output_file` paths with the inputs, so `{file_date}` names each report and `{data_events}` pastes the events data into the events prompt. Each agent's goal and backstory, and each task's description and expected output, are themselves placeholders (`{goal_risk_manager}`, `{description_risk_assessment_task}`), filled by `validate_inputs` from `agent_profiles.yaml` and `task_profiles.yaml`. CrewAI does not look inside the text it inserts, so `validate_inputs` fills the placeholders in that text (`{portfolio}`, `{data_events}`) itself, after the data snapshot.
- **Why fetch once.** If each agent called Yahoo on its own, the run would be slow, rate-limited and inconsistent between reports. Now every report reads the same numbers and agents call tools only for a gap or an `ERROR`.
- **After-kickoff callback** `observability.finish_run` writes the run report; with `CREWAI_DMN=1` the process then exits.

## Sequential process with parallel async tasks

The crew uses `Process.sequential`, with up to five tasks marked `async_execution: true` (`market_context_task`, `holdings_fundamental_review_task`, `watchlist_screening_task`, `technical_analysis_task`, and `options_strategy_task`) so they run at the same time. There is no manager agent: the order in `crew.jsonc` is the plan.

How CrewAI treats async tasks in a sequential crew:

- Consecutive async tasks start together, each in its own thread.
- The next sync task waits for all of them, then receives their outputs.
- An async task cannot list another async task in its `context` unless a sync task sits between them.
- A crew may end with at most one async task, so risk and plan stay sync.

Design decisions:

- **Events first, alone.** Holdings, watchlist and technicals read the events calendar (earnings dates change how a stock is judged), so events runs sync before them.
- **Five in parallel.** Market context, holdings fundamentals, watchlist screen, technicals, and the Level 4 options strategy desk do not read each other, so they share one wait instead of five (options strategy adds essentially zero wall-clock time to `crewai run`).
- **A dedicated Level 4 Options Strategy Desk agent.** Separate from the optional covered-call-only `options_income_strategist`, `options_strategist` evaluates tickers in `data/options.csv` across the full Level 4 strategy spectrum (verticals, iron condors, calendars/diagonals, PMCC, covered calls, CSPs, collars, naked puts, short strangles, or `NO TRADE`) using `skills/options-strategy-desk/SKILL.md` and `tools/options_strategy_chain.py`. It saves `output/{file_date}_08_options_strategies.md`, which surfaces in the **Options desk** tab of `ui/app.py`.
- **A separate watchlist agent.** Screening the watchlist is a different job from reviewing holdings; splitting it keeps each prompt short and lets both run in parallel.
- **Technicals covers every symbol.** It reads holdings and watchlist together so the risk and plan steps have one table of levels to work from.
- **Risk, then plan.** Both need everything before them, so they run sync at the end on the stronger model.
- **No delegation.** `allow_delegation: false` on every agent: each agent does its own task, so cost and run time stay predictable.

## Context: how reports flow between tasks

A task reads earlier reports only through its `context` list; CrewAI pastes those reports' raw text into the prompt. Every token pasted is paid for again by the reading agent, so context is kept to what each task needs.

| Task | Reads (context) | Also gets from the data snapshot |
| --- | --- | --- |
| Events calendar | nothing (`[]`) | `{data_events}` (pre-fetched Finnhub/Yahoo earnings & dividends plus official Dec 2026–Dec 2027 Fed/BLS/BEA macro dates from `data/macro_calendar.csv`) |
| Market context | nothing (`[]`) | `{data_market}` (compact SPY/QQQ/IWM table + Market internals: VIX/10Y/DXY, breadth, credit spreads, relative leadership + Finnhub-first 7-day URL-less news with 3-failure Yahoo circuit breaker) |
| Holdings fundamentals | events | `{data_fundamentals_holdings}` (full holdings fundamentals with pre-computed prospective return + 7-day holdings news; uses batch `peer_multiples` for peers) |
| Watchlist screen | events | `{data_fundamentals_watchlist}` (Portfolio fit table + compact 1-row-per-symbol screening table with pre-computed 90d EPS revisions and deterioration flags), `{data_track_record_scores}` |
| Technicals | events | `{data_prices}` (compact horizontal table for all symbols with RS vs both SPY and each name's SPDR sector ETF) |
| Options strategy | nothing (`[]`) | `{data_options}` (full calls+puts Black-Scholes Greeks, IV/HV20/HV60, 52w HV rank, term structure, 25Δ skew, 1σ expected move, technical S/R, earnings/ex-div, 45-day macro catalysts, and share/cash context for `data/options.csv`) |
| Risk | events, holdings, watchlist, technicals (not market) | `{data_portfolio}`, `{data_status}` (summary + non-OK rows only) |
| Action plan | all six earlier reports | `{data_status}` (summary + non-OK rows only), `{data_track_record}` (past plans scored vs SPY, open items of the last plan) |

- **The explicit-context trap.** A task with no `context` key receives every earlier task's output. Events, market, and options strategy set `[]` so they start clean.
- **Length caps.** Each expected output (in `task_profiles.yaml`) ends with a "Length: …" limit, which keeps what risk and plan read short and fast.
- **Memory off.** `memory: false`. Each run starts fresh, so last week's opinions never leak into this week's numbers, and no embedding calls are made.

## Inside one task

Each task is one agent loop followed by one combined check; only a passing or degraded report is saved and passed on.

```mermaid
flowchart TD
    PR["<b>Build the prompt</b><br/>role, goal, backstory + task description + expected output<br/>+ context reports, today's date, Markdown instruction"]
    L["<b>Agent loop</b><br/>LLM reply, tool call, result, until a final answer<br/>capped by max_iter, max_execution_time, max_rpm<br/>hooks.py runs before each tool and LLM call"]
    TL["<b>Tools</b><br/>same-call cache<br/>disk cache, retries<br/>ERROR, not raise"]
    C["<b>Combined check: check_&lt;task&gt;</b><br/>1. safety rules, checked on every attempt<br/>2. Python post-assembly (watchlist/technicals) &amp; content rules<br/>3. plain-English review on provider's judge tier (where needed)<br/>4. action-plan formatting (report_formatter.py)"]
    OK["<b>Pass</b><br/>output_file saved<br/>next task starts"]
    DG["<b>Last attempt fails</b><br/>saved with DEGRADED banner<br/>run continues"]
    ST["<b>Safety still fails</b><br/>no degrade allowed<br/>the run stops"]
    EV["<b>CrewAI event bus</b><br/>events feed observability (events.jsonl, summary.md) and the checkpoint writer"]
    PR --> L
    L <--> TL
    L --> C
    C -- "fail, tries left: retry" --> L
    C --> OK & DG & ST
    OK & DG & ST -.-> EV
    classDef good fill:#e3f4e1,stroke:#2e8b3a
    classDef warn fill:#fdf3dc,stroke:#d49a12
    classDef bad fill:#fbe3e3,stroke:#c83232
    class OK good
    class DG warn
    class ST bad
```

- **Prompt.** CrewAI builds it from the agent (role, goal, backstory with operating rules and the fallback rule) and the task (description, expected output, context reports). `inject_date` adds today's date; `markdown` asks for Markdown.
- **Agent loop.** The model answers, calls tools, reads results, and repeats until it gives a final answer or hits `max_iter` or `max_execution_time`. `respect_context_window` trims history instead of crashing.
- **Hooks.** `hooks.py` runs before and after every tool and LLM call: it blocks trading-like tools, keeps the website reader on an allowlist (also given to the agent in its prompt), enforces hard per-task search/scrape budgets, truncates oversized web/search payloads, flags prompt injection and caps LLM iterations.
- **Caching & batching.** `data_snapshot.py` (and `options_strategy_chain.py`) prefetch 2y daily OHLCV for every ticker in a single batched `yf.download` call (`market_data.prefetch_ohlcv`) shared across `price_indicators`, `market_internals`, `portfolio_analytics`, `events_calendar`, and `options_strategy_chain`. News queries Finnhub first with a 3-failure Yahoo news circuit breaker and compact URL-less headlines. CrewAI's `cache: true` reuses identical tool calls within a run, and `market_data.py` adds a disk cache (15-min on options chains, 2h on news, 12h on FRED/peer multiples, same-day on OHLCV/fundamentals) and retries across runs.
- **Check & post-assembly.** One `check_<task>` runs safety, then optional deterministic Python post-assembly (`assemble_watchlist_report` attaches `Sector`/`Diversification`, sums `Total`, sorts, and ranks; `assemble_technicals_report` merges the 6 factual indicator columns from `PRICE_FACTS`), then content rules (including `technicals_earnings_flagged` and `options_strategy_checks`, which verifies `options.csv` symbol coverage, Level 4 margin and ±15% stress-test reporting, and blocks undefined-risk short options spanning earnings), then the plain-English review on the provider's `judge` tier (`gemini-4-hydrogen` on Gemini & DeepSeek, `gpt-5-mini` on OpenAI, `claude-haiku-5-5` on Anthropic — skipped for tasks checked fully in code: `events`, `technicals`, `risk`, `options_strategy`). Once `check_action_plan` accepts the final plan, `report_formatter.format_action_plan` normalizes it into a uniform Gemini-style layout with an **At a Glance** callout box regardless of LLM provider, and `ui/app.py` + `ui/styling.py` render trade cards, color-coded badges, clickable pre-trade checklists, symbol spotlights, and one-click HTML briefings across every tab. A check failure re-runs the whole agent task with the problems as feedback. On the last attempt the report is kept with a banner, unless safety still fails.
- **Output & observability.** `output_file` is written only after the check, so a saved report has always passed or is marked degraded. Events from every step go to the checkpoint writer and `observability.py`, which parses Gemini's native `prompt_token_count` and `reasoning_tokens`, tracks cached-input discounts (including Gemini 4's 95% cache rate) with an offline LiteLLM fallback table, and writes `output/runs/<timestamp>/summary.md`.

## How each setting shapes behavior

| Setting | Value here | What it does in CrewAI | Why this value |
| --- | --- | --- | --- |
| `process` | `sequential` | Runs tasks in file order, no manager agent | The order is fixed and known; a manager would add cost and drift |
| `async_execution` | `true` on market, holdings, watchlist, technicals, options | Consecutive async tasks run together; next sync task waits | Five independent reports share one wait |
| `skills` | `["skills"]` on `options_strategist` | Loads `skills/options-strategy-desk/SKILL.md` natively into the agent | Keeps the institutional Level 4 options playbook reusable across standalone and crew runs |
| `context` | Set on every task (`[]` for none) | Pastes listed reports into the prompt; missing key = all earlier reports | Controls tokens and stops irrelevant reports leaking in |
| `guardrails` | One `check_<task>` per task | Each guardrail has its own retry loop | One combined check keeps safety checked on every retry |
| `guardrail_max_retries` | 2 (3 on two tasks) | Re-runs the whole agent task after a failed check | Enough to fix a format slip; the last attempt degrades instead of failing |
| `expected_output` "Length: …" | Per task | Shapes the answer and becomes part of the prompt | Short reports make risk and plan faster and cheaper |
| `markdown` | `true` | Asks for Markdown output | Tables the checks and the viewer can parse |
| `llm` | `{"python": "models.<agent>"}` | Loads the agent's model from `models.py` | One file (`models.jsonc`) switches provider or mixes models per agent |
| `reasoning_effort` / provider thinking controls (in `models.py` / `models.jsonc`) | OpenAI/Azure (`minimal`/`low`/`medium`); DeepSeek (`disabled`/`low`/`high`, with `fundamentals` & `risk` at `low` and `judge` on `gemini-4-hydrogen` `MINIMAL`); Gemini (`MINIMAL`/`LOW`/`MEDIUM`); Anthropic (`off`/`budget:4096`) | Translates one unified effort knob into each provider's native thinking/reasoning parameter | Prevents unbounded thinking burn across every provider while keeping deep reasoning where judgement matters |
| `max_iter` | 8–20 | Caps think/tool-call rounds per task | Stops a looping agent |
| `max_execution_time` | 300–900 s | Caps wall time per task | A stuck tool can't hold up the run |
| `max_rpm` | 15–20 per agent, 30 per crew | Throttles requests per minute | Stays under API rate limits with five agents in parallel |
| `max_retry_limit` | 2 | Retries an agent after an LLM or tool error | Absorbs transient API errors |
| `allow_delegation` | `false` | Removes the "ask a coworker" tools | Predictable cost, no agent-to-agent loops |
| `inject_date`, `respect_context_window` | `true` | Adds today's date; trims history if the window fills | Correct "as of" dates; no context-overflow crash |
| `memory` | `false` | No short/long-term memory or embeddings | Fresh numbers every run, fewer calls |
| `cache` | `true` | Reuses identical tool calls within a run | Plus `market_data`'s same-day disk cache across runs |
| `before/after_kickoff_callbacks` | `validate_inputs`, `start_run`, `finish_run` | Run once before and after all tasks | Input checks, data snapshot, run report |
| `checkpoint` | `max_checkpoints: 20` | Saves state after each task | Resume a stopped run with `scripts/resume_run.py` |
| `human_input` + `CREWAI_DMN=1` | `false`, set | No review prompt; no full-screen display | The run exits by itself when the plan is saved |

## Limits of the design and workarounds

| Limit (CrewAI 1.15) | Effect | Workaround |
| --- | --- | --- |
| Checkpoints drop task guardrails and can't import custom tools | A plain resume runs without checks and fails to load tools | `scripts/resume_run.py` re-attaches the checks, registers the tools and sets `CREWAI_DESERIALIZE_CALLBACKS=1` |
| Before-kickoff callbacks get `{}` on resume | Input checks would reject the resume | `validate_inputs` passes empty inputs through |
| Retries re-run the whole task | A format slip costs a full agent run | Length caps, tolerant table parsing, deterministic checks where possible, degrade on the last attempt |
| Parallel tasks finishing together | "dictionary changed size during iteration" from the checkpoint writer | Harmless; at most one checkpoint is skipped |

For the full history of tool and token optimizations (with run-telemetry benchmarks and tuning knobs), see [docs/OPTIMIZATION.md](OPTIMIZATION.md).
