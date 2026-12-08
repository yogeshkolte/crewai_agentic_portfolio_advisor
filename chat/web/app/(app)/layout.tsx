import { NavLinks, RunWatcher } from "@/components/shell";
import { getBootstrap } from "@/lib/backend";
import { getViewer } from "@/lib/session";
import { isActive } from "@/lib/types";

// App shell: sidebar on desktop, bottom bar on phones. Links are plain anchors, so navigation
// works even before (or without) the page's JavaScript.
export default async function AppLayout({ children }: { children: React.ReactNode }) {
  const viewer = await getViewer();
  // A backend outage is shown by the page's error boundary; the shell still renders.
  const activeRun = await getBootstrap()
    .then((b) => b.runs.find(isActive) ?? null)
    .catch(() => null);

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <span className="brand-dot" />
          <div>
            <div className="brand-title">Portfolio Advisor</div>
            <div className="brand-sub">Personal Cloud Desk</div>
          </div>
        </div>
        <nav className="side-nav" aria-label="Primary">
          <NavLinks variant="side" />
        </nav>
        <div className="side-foot">
          {viewer?.authMode === "google" && (
            <div className="row-between" style={{ marginBottom: 8 }}>
              <span className="muted small-line">{viewer.email}</span>
              <a href="/api/auth/logout" className="link-btn">
                Sign out
              </a>
            </div>
          )}
          <div className="muted small-line">Research output, not investment advice.</div>
        </div>
      </aside>

      <div className="main-col">
        <header className="mobile-header">
          <div className="brand-inline">
            <span className="brand-dot" />
            <strong>Portfolio Advisor</strong>
          </div>
          {viewer?.authMode === "google" && (
            <a href="/api/auth/logout" className="link-btn">
              Sign out
            </a>
          )}
        </header>
        <main className="content-area">
          <RunWatcher key={activeRun?.id ?? "idle"} initialRun={activeRun} />
          {children}
        </main>
      </div>

      <nav className="bottom-nav" aria-label="Primary">
        <NavLinks variant="bottom" />
      </nav>
    </div>
  );
}
