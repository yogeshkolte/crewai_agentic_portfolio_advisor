import Link from "next/link";
import { HoldingsPanel, WatchlistPanel } from "@/components/lists";
import { CashPanel, SettingsForm } from "@/components/portfolio";
import { getBootstrap } from "@/lib/backend";

const VIEWS = ["holdings", "watchlist", "cash", "risk"] as const;
type View = (typeof VIEWS)[number];

export default async function PortfolioPage({ searchParams }: { searchParams: Promise<{ view?: string }> }) {
  const [{ view: raw }, data] = await Promise.all([searchParams, getBootstrap()]);
  const view: View = VIEWS.includes(raw as View) ? (raw as View) : "holdings";
  const labels: Record<View, string> = {
    holdings: `Holdings (${data.holdings.length})`,
    watchlist: `Watchlist (${data.watchlist.length})`,
    cash: "Cash",
    risk: "Risk",
  };

  return (
    <div className="tab-stack">
      <nav className="segmented" aria-label="Portfolio sections">
        {VIEWS.map((v) => (
          <Link
            key={v}
            href={`/portfolio?view=${v}`}
            className={`seg-btn ${view === v ? "active" : ""}`}
            aria-current={view === v ? "page" : undefined}
            scroll={false}
          >
            {labels[v]}
          </Link>
        ))}
      </nav>
      {view === "holdings" && <HoldingsPanel items={data.holdings} />}
      {view === "watchlist" && <WatchlistPanel items={data.watchlist} />}
      {view === "cash" && <CashPanel accounts={data.cash_accounts} total={data.cash_total} />}
      {view === "risk" && <SettingsForm settings={data.settings} />}
    </div>
  );
}
