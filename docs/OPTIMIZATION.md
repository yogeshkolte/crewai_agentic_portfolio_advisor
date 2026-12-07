# Tool and Token Optimization Log

This document records the tool-usage, prompt-size, and token optimizations implemented across the Portfolio Advisor crew, the empirical run-telemetry evidence behind each change, and the knobs available to tune them.

## Baseline telemetry (before optimization)

Measured on recent runs with 12 holdings and 48 watchlist symbols:

- **2026-12-04 (Gemini):** 13m 46s, 40 model calls, **173,422 output tokens** (**121,280 / 69.9% hidden reasoning tokens**), 508,538 cached input tokens (uncached input tokens hidden as `0` by an observability bug), 53 tool calls, 4 guardrail retries.
- **Data snapshot (`00_data_snapshot.md`):** **211,336 chars (~52.8K tokens)**, dominated by `Fundamentals: watchlist` (96,789 chars), `Prices and indicators` (45,159 chars), `Fundamentals: holdings` (43,022 chars), and `Benchmarks` (16,778 chars).
- **Cross-provider patterns:**
  - `portfolio_action_plan_task` failed attempt 1 on **every recent run** (`2026-12-04`, `2026-12-02`, `2026-11-25`, `2026-11-22`, `2026-11-17`) due to a false-positive percentage check.
  - `market_context_task` failed attempt 1 on 3 of the last 4 Gemini runs and on DeepSeek (`2026-11-13`) due to a brittle `cites_sources` check.
  - `technical_analysis_task` made **51 `price_indicators` calls** on `2026-11-13` (107.7K input tokens) because sector-ETF relative strength was not pre-fetched.
  - `holdings_fundamental_review_task` made **18 single-ticker `fundamentals` calls** on `2026-12-04` (~36K chars across 3 extra LLM turns) just to fetch peer multiples.

---

## Summary of optimizations (in commit order)

| # | Commit | Area | Problem addressed | Change | Measured / expected impact |
|---|---|---|---|---|---|
| 1 | `373c835` | `observability.py` | Gemini input tokens reported as `0`; reasoning tokens hidden from `summary.md` | Read `prompt_token_count`, clamp `max(0, inp - cached)`, display reasoning tokens in `summary.md` | Accurate Gemini input cost & visibility into thinking-token spend |
| 2 | `1a10cb4` | `guardrails.py` | False-positive retries on `action_plan_checks` (5/5 runs) and `cites_sources` (3/4 runs); LLM judge used for deterministic earnings flag | Parse portfolio-weight `%` only (skip Trim/Exit); recognize dated/named citations; check 2-week earnings flags deterministically in `technicals_earnings_flagged` | Eliminates 2–3 full task retries per run (**-20–30% total tokens**, **-4–5 min** wall time) and removes 1 judge LLM call |
| 3 | `d7b7bdb` | `models.py` | CrewAI auto-enabled unbounded Gemini thinking (69.9% of all output tokens; 94.2% on judge calls) | Map tier/effort to `ThinkingConfig(thinking_level=..., include_thoughts=False)` (`fast`/`judge` → `LOW`, `research`/`strong` → `MEDIUM`; `thinking_budget` on Gemini 2.5) | Cuts Gemini output/thinking tokens by **~40–55%** and cuts wall time by **3–5 min** |
| 4 | `d1facaf` | `market_data.py`, `data_snapshot.py`, `market_internals.py`, `tools/*.py` | ~150+ redundant Yahoo Finance downloads per snapshot (74× `SPY`), double `t.calendar`, uncached FRED, 5 stale `.bak` files | One batched `yf.download` OHLCV prefetch shared across all tools; 12h disk cache for FRED; deduplicate & parallelize `events_calendar`; remove `.bak` files | Eliminates **~150+ Yahoo HTTP calls** per snapshot and prevents repeated FRED timeout stalls |
| 5 | `064cf40` | `market_internals.py`, `market_data.py`, `data_snapshot.py`, `task_profiles.yaml` | Agents spent 2–5 searches on VIX/10Y/DXY, up to 51 calls for sector-ETF RS, and 20–34 searches for routine 7-day news | Pre-fetch `^VIX`, `^TNX`, `DX-Y.NYB`; compute `RS vs sector ETF` from cached OHLCV; pre-fetch 7-day Yahoo/Finnhub headlines (cached 2h) | Eliminates VIX/10Y/DXY searches, eliminates all sector-RS tool calls, and sharply cuts exploratory news searches |
| 6 | `2ef6170` | `data_snapshot.py`, `tools/fundamentals.py` | Verbose per-symbol vertical tables repeated headers/boilerplate 14–60×; `data_status` printed ~130 `OK` rows | Compact horizontal tables for benchmarks, prices, and watchlist; pre-compute 90d EPS revisions, deterioration flags, and prospective return; emit only non-`OK` rows in `data_status` | Verified on `2026-12-04` data: **Prices -71.7%** (45.2K → 12.8K chars), **Watchlist -90.8%** (96.8K → 8.9K chars), **Benchmarks -95%**, **Status -94%** |
| 7 | `28d18f6`, `a6e824a` | `tools/peer_multiples.py`, `agents/fundamental_research_analyst.jsonc`, `task_profiles.yaml` | 18 full `fundamentals` calls (~36K chars, 3 turns) for peer P/E, EV/EBITDA, P/FCF | New batch `peer_multiples` tool (up to 30 symbols in 1 call, `t.info` only, ~80 chars/peer, cached 12h) | Replaces 18 calls / 3 turns with **1 call / 1 turn** (**-96%** peer tool tokens) |
| 8 | `03165f5` | `hooks.py`, `agents/*.jsonc` | Redundant `events_calendar` tool on 3 agents; prompt-only research budgets exceeded (15–20 calls); un-truncated web scrapes | Remove `custom:events_calendar` from market, technical, and risk agents; enforce hard per-task search/scrape budgets and truncate web outputs (5K scrape / 6K search) in `hooks.py` | Prevents runaway search loops and giant scraped pages from multiplying across multi-turn prompts |
| 9 | `1119206` | `crew.jsonc`, `guardrails.py`, `agent_profiles.yaml`, `task_profiles.yaml` | Misplaced `{data_track_record}` in `risk_assessment_task`; duplicate `{portfolio}`/`{watchlist}`/`{risk_profile}`; 45–50 empty rows in market news table | Remove `{data_track_record}` from risk; add compact `{held_symbols}`, `{watchlist_symbols}`, `{hurdle_return_pct}`; trim inapplicable backstory rules; list only symbols with material news in market table | Saves ~1.5K+ strong-model input tokens and cuts market report size passed to the action plan |
| 10 | `6441bd1` | `chat/server.py`, `chat/stock_tools.py` | Unbounded raw JSON tool history in multi-turn chat; after-hours `1m` Yahoo fetches | Compact `role='tool'` payloads older than the latest 6 messages; skip `1m` intraday fetch outside US regular trading hours | Keeps long stock-chat sessions cheap and removes unnecessary off-hours Yahoo calls |
| 11 | `6366847` | `models.py` | Reasoning-token overhead across all providers (DeepSeek 75–79%, OpenAI 60% / 92.8% on judge, Anthropic had no thinking translation, Azure missing from `_EFFORT`) | Unified `_TIER_EFFORT` defaults + `_translate_provider_params()` across Gemini (`ThinkingConfig`), OpenAI/Azure (`reasoning_effort`, judge → `minimal`), DeepSeek (`minimal`/`none` → `extra_body={"thinking": {"type": "disabled"}}`), and Anthropic (`AnthropicThinkingConfig`, budget 4096/8192 on medium/high, off on low/none) | Consistent bounded reasoning across every provider and near-zero reasoning overhead on judges/mechanical tasks |
| 12 | `f7d952d` | `models.jsonc` | `watchlist_screener` and `technical_analyst` were still in `research` tier; Anthropic `research`/`judge` were on Opus | Moved `watchlist_screener` and `technical_analyst` to `fast`; set OpenAI `judge` to `minimal`, DeepSeek `judge`/`events` to `minimal` (thinking disabled), Anthropic `fast`/`judge` to Haiku and `research` to Sonnet | Cuts cost & thinking tokens on two high-output table-reading tasks across every provider |
| 13 | `b557302` | `market_data.py`, `data_snapshot.py` | Yahoo `.news` failed across ~60 tickers (`Data issues: 102`), and long Finnhub redirect URLs expanded `data_market` to 31.8 KB | Query Finnhub first when `FINNHUB_API_KEY` is set; add 3-failure Yahoo news circuit breaker; omit URLs and cap at 2 headlines/holding, 1/watchlist | Clears Yahoo news warning spam and cuts pre-fetched news payload by ~70–75% |
| 14 | `48eff0c` | `observability.py` | `gemini-4-hydrogen`/`gemini-4-neon` showed `+ n/a`; Gemini cached-input discount (90% / 95%) was missing | Added Gemini 4 rates (with 95% cache discount), fixed Gemini 3.x 90% cache rates, and added offline fallback to LiteLLM's local price map | Exact all-in dollar cost reporting with zero `+ n/a` for all configured and future models |
| 15 | `7fa8490`, `d5fff46` | `pyproject.toml`, `uv.lock`, `tools/web_reader.py`, `hooks.py`, `agents/market_intelligence_analyst.jsonc` | CrewAI's `ScrapeWebsiteTool` dumped raw `<nav>`/`<script>` chrome and flattened tables | Added `trafilatura` and created `custom:web_reader` (clean Markdown article + table extraction, BeautifulSoup fallback, 6h cache, SSRF-safe `safe_get`), wired into `hooks.py` allowlist/budget/truncation | Cuts scraped webpage tokens by ~70–90%, keeps full article content inside the 5K cap, and preserves financial tables |
| 16 | `579f561` | `task_profiles.yaml` | `holdings` ran 333 words/holding (25.5 KB pasted into both `risk` and `plan`); `plan` copied 30+ `Keep watching` rows on `$15/1M` model | Tightened holdings prose to concise 1-sentence bullets (<150 words/holding) and limited action plan Section 4 table to actionable verdicts (`Buy now`/`Buy at level`/`Remove`) + 1 summary line | Cuts `gemini-4-neon` output & downstream input across `holdings`, `risk`, and `plan` |
| 17 | `5c0fc1e` | `data_snapshot.py`, `guardrails.py`, `task_profiles.yaml` | `watchlist_screener` spent 67% of output tokens in reasoning summing `Q+V+C+D`, copying `Sector`/`Diversification`, and sorting 43 rows | Python `assemble_watchlist_report()` (via `check_watchlist_screen` transform) attaches `Sector`/`Diversification`, computes `Total`, sorts by `(-Total, -Quality)`, and assigns `Rank 1..N` | Eliminates arithmetic/sorting retries and slashes watchlist reasoning & output tokens while saving the exact standard 11-column table |
| 18 | `a8db0d7` | `data_snapshot.py`, `guardrails.py`, `task_profiles.yaml` | `technical_analyst` copied 6 factual columns × 55 symbols (330 cells) verbatim from `{data_prices}` | Python `assemble_technicals_report()` (via `check_technicals` transform) merges `Trend`, `RSI`, `vs 50/200 DMA`, `RS`, `Support`, `Resistance` from `PRICE_FACTS` into the agent's 5-column levels table | Cuts technicals output tokens by ~55–60% while saving the exact standard 11-column `04_technicals.md` |
| 19 | `be2a3e1` | `data/macro_calendar.csv`, `tools/events_calendar.py`, `task_profiles.yaml` | `events_calendar_task` ran 4 recurring Serper searches every run for fixed annual Fed/BLS/BEA release dates | Added official Dec 2026–Dec 2027 `data/macro_calendar.csv` loaded into `{data_events}` with automatic web-search fallback past coverage | Eliminates 4 Serper searches and extra LLM turn on `events_calendar_task` (verified: 5s, 0 tools, \$0.002 on DeepSeek) |
| 20 | `56e0690`, `596cf80` | `models.jsonc` | DeepSeek `research`/`risk`/`fundamentals` spent 75–91% of output tokens on hidden reasoning; DeepSeek rejects CrewAI `LLMGuardrail` JSON-schema `response_format` with HTTP 400 | Kept latest DeepSeek API endpoints (`deepseek-flash` = V4.1-Flash-1017, `deepseek-v4-pro` = V4-Pro-0813); lowered `research`, `risk_manager`, and `fundamental_research_analyst` to `low` effort; moved `judge` to `gemini/gemini-4-hydrogen` (`minimal`); removed legacy `options_income_strategist` OpenAI override | Cuts DeepSeek tool calls **-90.7%** (86 → 8), input **-57.8%** (436K → 184K), output **-32.9%** (132K → 88.7K), and brings off-peak cost to **~\$0.19/run** while re-enabling plain-English reviews |

---

## Verified Live Benchmarks

### Gemini 4 Stack (`2026-12-04` vs `2026-12-07`)

| Metric | `2026-12-04` (Before) | `2026-12-07 03:23` (Commits 1–12) | `2026-12-07 08:11` (Commits 13–19) |
|---|---:|---:|---:|
| Wall-clock duration | 13m 46s | **5m 34s** | 12m 13s *(~4m active + 8m 18s Gemini 503 wait)* |
| Model calls | 40 | 18 | **14** |
| Tool calls (`Serper` / peer lookups) | 53 (34 / 18) | 13 (11 / 1) | **7 (6 / 1)** |
| Guardrail failures | 4 | **0** | **0** |
| Input tokens | 508,538 cached *(uncached hidden)* | 305,947 | **176,380** |
| Output tokens (reasoning) | 173,422 (121,280) | 73,761 (42,716) | **64,392 (42,571)** |
| Snapshot size | 211.4 KB | 115.7 KB | **93.3 KB** |
| Repriced dollar cost (`48eff0c` rates) | >\$1.705 *(~\$2.10–\$2.35 real)* | \$1.166 all-in | **\$1.097 all-in** |

### DeepSeek Stack (`2026-11-13` vs `2026-12-07`)

| Metric | `2026-11-13` (Before) | `2026-12-07 09:17` (Commit `56e0690`) | Delta |
|---|---:|---:|---:|
| Wall-clock duration | 10m 19s | 12m 25s *(~9m 30s without 3 ZS retries)* | +2m 06s *(before `596cf80` fundamentals cap)* |
| Model calls | 19 | **14** *(11 without retries)* | **-26.3%** |
| Tool calls | 86 *(51 `price_indicators`, 23 Serper)* | **8** *(6 Serper, 1 `peer_multiples`, 1 `ANT`)* | **-90.7%** |
| Input tokens (cached) | 436,355 (219,776) | **184,168** (77,952) | **-57.8%** |
| Output tokens (reasoning) | 132,092 | **88,680** (65,878) | **-32.9%** |
| Est. cost (Peak list price) | \$0.450 | **\$0.382** *(~\$0.30 without retries)* | **-15.1%** |
| Actual billed cost (50% off-peak) | ~\$0.225 | **~\$0.191** *(~\$0.15 without retries)* | **~5.7× cheaper than Gemini 4** |

---

## Tuning knobs

| Knob | Where | Default | Effect |
|---|---|---|---|
| `TOOL_BUDGETS=off` | `.env` / env | `on` | Disables hard per-task search/scrape caps in `hooks.py` (`TASK_TOOL_BUDGETS`) |
| `MAX_TOOL_OUTPUT_CHARS` | `hooks.py` | `scrape: 5000, search: 6000` | Maximum characters retained per web scrape or search result |
| `reasoning_effort` / `thinking_config` / `thinking` | `models.jsonc` / `models.py` | Per-provider tier defaults (`fast`/`judge` low/minimal/off; `research`/`strong` medium/high) | Unified knob translated natively for Gemini (`ThinkingConfig`), OpenAI/Azure (`reasoning_effort`), DeepSeek (`reasoning_effort` or `thinking: disabled`), and Anthropic (`AnthropicThinkingConfig`) |
| `MARKET_DATA_CACHE=off` | `.env` / env | `on` | Disables disk caching in `.cache/market_data/` (OHLCV, FRED, news, fundamentals, peer multiples) |
| `GUARDRAIL_REVIEW=off` | `.env` / env | `on` | Skips remaining `LLMGuardrail` plain-English checks (deterministic checks in `guardrails.py` still run) |
