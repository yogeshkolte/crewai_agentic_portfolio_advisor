"use client";
// Navigation links (active state) and the live status of a running crew.
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { runLabel } from "@/lib/format";
import { isActive, type RunSummary } from "@/lib/types";

export const NAV_ITEMS = [
  { href: "/plan", icon: "⚡", label: "Plan" },
  { href: "/portfolio", icon: "💼", label: "Portfolio" },
  { href: "/options", icon: "🎯", label: "Options" },
  { href: "/reports", icon: "📊", label: "Reports" },
  { href: "/chat", icon: "💬", label: "Chat" },
] as const;

export function NavLinks({ variant }: { variant: "side" | "bottom" }) {
  const pathname = usePathname();
  return NAV_ITEMS.map((n) => {
    const active = pathname === n.href || pathname.startsWith(`${n.href}/`);
    return (
      <Link
        key={n.href}
        href={n.href}
        className={`${variant}-nav-btn ${active ? "active" : ""}`}
        aria-current={active ? "page" : undefined}
      >
        <span className={variant === "bottom" ? "bottom-icon" : undefined}>{n.icon}</span>
        <span className={variant === "bottom" ? "bottom-label" : undefined}>{n.label}</span>
      </Link>
    );
  });
}

const POLL_MS = 4000;

// Polls a queued/running run until it ends, then re-renders the page with the new reports.
// The layout remounts it (key = run id) whenever a new run starts.
export function RunWatcher({ initialRun }: { initialRun: RunSummary | null }) {
  const router = useRouter();
  const [run, setRun] = useState(initialRun);
  const running = isActive(run);

  useEffect(() => {
    if (!running || !run) return;
    const id = setInterval(async () => {
      try {
        const res = await fetch(`/api/backend/api/runs/${encodeURIComponent(run.id)}`, { cache: "no-store" });
        if (!res.ok) return;
        const next = ((await res.json()) as { run: RunSummary }).run;
        setRun(next);
        if (!isActive(next)) router.refresh();
      } catch {
        /* transient; try again on the next tick */
      }
    }, POLL_MS);
    return () => clearInterval(id);
  }, [running, run, router]);

  if (!run) return null;
  if (running) {
    return (
      <div className="alert-banner alert-info run-banner" role="status">
        <div className="row-between">
          <strong>
            <span className="spinner-sm" aria-hidden="true" /> Running {runLabel(run.mode)} ({run.provider})
          </strong>
          <span className="badge badge-blue">{run.status.toUpperCase()}</span>
        </div>
        {run.current_step && <div className="muted small-line">{run.current_step}</div>}
      </div>
    );
  }
  const failed = run.status === "failed";
  return (
    <div className={`alert-banner ${failed ? "alert-danger" : "alert-success"} run-banner`} role="status">
      {runLabel(run.mode)} {failed ? `failed: ${run.error || "see Reports → Run Summary"}` : "finished. Reports updated."}
    </div>
  );
}
