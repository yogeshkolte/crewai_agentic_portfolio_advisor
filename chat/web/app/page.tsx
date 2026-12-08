"use client";

import { useCallback, useEffect, useState } from "react";
import { api } from "../components/api";
import { ChatTab } from "../components/ChatTab";
import { OptionsTab } from "../components/OptionsTab";
import { PlanTab } from "../components/PlanTab";
import { PortfolioTab } from "../components/PortfolioTab";
import { ReportsTab } from "../components/ReportsTab";
import type {
  AppSettings,
  CashAccount,
  Holding,
  OptionsItem,
  RunSummary,
  WatchlistItem,
} from "../components/types";

type TabId = "plan" | "portfolio" | "options" | "reports" | "chat";

const NAV_ITEMS: { id: TabId; icon: string; label: string }[] = [
  { id: "plan", icon: "⚡", label: "Plan" },
  { id: "portfolio", icon: "💼", label: "Portfolio" },
  { id: "options", icon: "🎯", label: "Options" },
  { id: "reports", icon: "📊", label: "Reports" },
  { id: "chat", icon: "💬", label: "Chat" },
];

export default function HomePage() {
  const [tab, setTab] = useState<TabId>("plan");
  const [holdings, setHoldings] = useState<Holding[]>([]);
  const [watchlist, setWatchlist] = useState<WatchlistItem[]>([]);
  const [optionsList, setOptionsList] = useState<OptionsItem[]>([]);
  const [cashAccounts, setCashAccounts] = useState<CashAccount[]>([]);
  const [cashTotal, setCashTotal] = useState(0);
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [latestPlanRun, setLatestPlanRun] = useState<RunSummary | null>(null);
  const [latestOptionsRun, setLatestOptionsRun] = useState<RunSummary | null>(null);
  const [activeRun, setActiveRun] = useState<RunSummary | null>(null);
  const [spotlightSymbol, setSpotlightSymbol] = useState("");
  const [authUser, setAuthUser] = useState<{ auth_mode: string; email?: string } | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [initialLoading, setInitialLoading] = useState(true);

  const loadAll = useCallback(async () => {
    try {
      const data = await api.getBootstrap();
      setHoldings(data.holdings);
      setWatchlist(data.watchlist);
      setOptionsList(data.options);
      setCashAccounts(data.cash_accounts);
      setCashTotal(data.cash_total);
      setSettings(data.settings);
      setRuns(data.runs);
      setLatestPlanRun(data.latest_plan_run);
      // Options report may come from either an options_desk run or a full_crew run with options enabled
      setLatestOptionsRun(
        data.latest_options_run || (data.latest_plan_run?.reports?.options ? data.latest_plan_run : null)
      );
      const running = data.runs.find((x) => ["queued", "fetching", "running"].includes(x.status)) || null;
      setActiveRun(running);
      setLoadError(null);
      setInitialLoading(false);
      return true;
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : String(e));
      setInitialLoading(false);
      return false;
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    let retryTimer: ReturnType<typeof setTimeout> | null = null;
    loadAll().then((ok) => {
      if (!ok && !cancelled) {
        retryTimer = setTimeout(() => {
          if (!cancelled) loadAll();
        }, 2000);
      }
    });
    fetch("/api/auth/me", { cache: "no-store" })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (!cancelled) setAuthUser(d);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
      if (retryTimer) clearTimeout(retryTimer);
    };
  }, [loadAll]);

  // Poll active run every 4 seconds until completed/failed
  useEffect(() => {
    if (!activeRun || !["queued", "fetching", "running"].includes(activeRun.status)) return;
    const id = setInterval(async () => {
      try {
        const res = await api.getRun(activeRun.id);
        setActiveRun(res.run);
        if (!["queued", "fetching", "running"].includes(res.run.status)) {
          loadAll();
        }
      } catch {
        /* ignore transient poll error */
      }
    }, 4000);
    return () => clearInterval(id);
  }, [activeRun, loadAll]);

  function handleJumpToSymbol(symbol: string) {
    setSpotlightSymbol(symbol);
    setTab("reports");
  }

  return (
    <div className="app-shell">
      {/* Desktop Sidebar */}
      <aside className="sidebar">
        <div className="brand">
          <span className="brand-dot" />
          <div>
            <div className="brand-title">Portfolio Advisor</div>
            <div className="brand-sub">Personal Cloud Desk</div>
          </div>
        </div>
        <nav className="side-nav">
          {NAV_ITEMS.map((n) => (
            <button
              key={n.id}
              className={`side-nav-btn ${tab === n.id ? "active" : ""}`}
              onClick={() => setTab(n.id)}
            >
              <span>{n.icon}</span>
              <span>{n.label}</span>
            </button>
          ))}
        </nav>
        <div className="side-foot">
          {activeRun && ["queued", "fetching", "running"].includes(activeRun.status) && (
            <div className="badge badge-blue" style={{ marginBottom: 8 }}>
              Running: {activeRun.status}
            </div>
          )}
          {authUser?.auth_mode === "google" && (
            <div className="row-between" style={{ marginBottom: 8 }}>
              <span className="muted small-line">{authUser.email}</span>
              <a href="/api/auth/logout" className="link-btn">Sign out</a>
            </div>
          )}
          <div className="muted small-line">Research output, not investment advice.</div>
        </div>
      </aside>

      {/* Main Content */}
      <div className="main-col">
        <header className="mobile-header">
          <div className="brand-inline">
            <span className="brand-dot" />
            <strong>Portfolio Advisor</strong>
          </div>
          <div className="row-gap">
            {activeRun && ["queued", "fetching", "running"].includes(activeRun.status) && (
              <span className="badge badge-blue">Running</span>
            )}
            <button className="btn-icon" onClick={loadAll} title="Refresh">↻</button>
            {authUser?.auth_mode === "google" && (
              <a href="/api/auth/logout" className="link-btn">Out</a>
            )}
          </div>
        </header>

        <main className="content-area">
          {loadError && (
            <div className="alert-banner alert-danger row-between" style={{ marginBottom: 12 }}>
              <span>
                API connection error: {loadError} — make sure <code>./start_web.sh</code> is running.
              </span>
              <button type="button" className="btn btn-secondary btn-sm" onClick={loadAll}>
                Retry
              </button>
            </div>
          )}

          {initialLoading && !latestPlanRun && (
            <div className="card" style={{ marginBottom: 12 }}>
              <span className="spinner-sm" /> Loading portfolio data…
            </div>
          )}

          {tab === "plan" && !initialLoading && (
            <PlanTab
              run={latestPlanRun}
              activeRun={activeRun}
              settings={settings}
              onRefresh={loadAll}
              onRunStarted={(r) => setActiveRun(r)}
              onJumpToSymbol={handleJumpToSymbol}
            />
          )}

          {tab === "portfolio" && (
            <PortfolioTab
              holdings={holdings}
              watchlist={watchlist}
              cashAccounts={cashAccounts}
              cashTotal={cashTotal}
              settings={settings}
              onRefresh={loadAll}
            />
          )}

          {tab === "options" && (
            <OptionsTab
              items={optionsList}
              latestOptionsRun={latestOptionsRun}
              defaultProvider={settings?.model_provider || "gemini"}
              onRefresh={loadAll}
              onRunStarted={(r) => setActiveRun(r)}
            />
          )}

          {tab === "reports" && <ReportsTab runs={runs} initialSpotlight={spotlightSymbol} onRefresh={loadAll} />}

          {tab === "chat" && <ChatTab heldSymbols={holdings.map((h) => h.symbol)} />}
        </main>
      </div>

      {/* Mobile Bottom Navigation */}
      <nav className="bottom-nav" aria-label="Primary navigation">
        {NAV_ITEMS.map((n) => (
          <button
            key={n.id}
            className={`bottom-nav-btn ${tab === n.id ? "active" : ""}`}
            onClick={() => setTab(n.id)}
          >
            <span className="bottom-icon">{n.icon}</span>
            <span className="bottom-label">{n.label}</span>
          </button>
        ))}
      </nav>
    </div>
  );
}
