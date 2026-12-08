"use client";
// Shown inside the app shell when a page can't load its data (usually: the API isn't running).
export default function PageError({ error, retry }: { error: Error & { digest?: string }; retry: () => void }) {
  return (
    <div className="alert-banner alert-danger row-between" role="alert">
      <span>
        Could not load this page: {error.message || "unknown error"}. Make sure <code>./start_web.sh</code> is running.
      </span>
      <button type="button" className="btn btn-secondary btn-sm" onClick={() => retry()}>
        Retry
      </button>
    </div>
  );
}
