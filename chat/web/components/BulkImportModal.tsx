"use client";

import { useState } from "react";
import { api } from "./api";
import type { BulkImportResult } from "./types";

type Props = {
  resource: "holdings" | "watchlist" | "options";
  title: string;
  placeholder: string;
  onClose: () => void;
  onImported: () => void;
};

export function BulkImportModal({ resource, title, placeholder, onClose, onImported }: Props) {
  const [mode, setMode] = useState<"add" | "replace">("add");
  const [csvText, setCsvText] = useState("");
  const [preview, setPreview] = useState<BulkImportResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function runImport(dryRun: boolean) {
    if (!csvText.trim()) {
      setError("Paste tickers/CSV or choose a .csv file first.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const fn =
        resource === "holdings"
          ? api.importHoldings
          : resource === "watchlist"
            ? api.importWatchlist
            : api.importOptions;
      const res = await fn(mode, csvText, dryRun);
      if (dryRun) {
        setPreview(res);
      } else {
        onImported();
        onClose();
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  function handleFile(file: File | null) {
    if (!file) return;
    file.text().then((txt) => {
      setCsvText(txt);
      setPreview(null);
      setError(null);
    });
  }

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true">
      <div className="modal-sheet">
        <div className="modal-head">
          <h3>{title}</h3>
          <button className="btn-icon" onClick={onClose} aria-label="Close">
            ✕
          </button>
        </div>

        <div className="segmented">
          <button
            type="button"
            className={mode === "add" ? "seg-btn active" : "seg-btn"}
            onClick={() => {
              setMode("add");
              setPreview(null);
            }}
          >
            Add / Merge
          </button>
          <button
            type="button"
            className={mode === "replace" ? "seg-btn active seg-danger" : "seg-btn"}
            onClick={() => {
              setMode("replace");
              setPreview(null);
            }}
          >
            Replace All
          </button>
        </div>
        {mode === "replace" && (
          <div className="alert-banner alert-warn">
            <strong>Replace All</strong> removes any existing tickers not present in your upload/paste. Always preview
            the diff first.
          </div>
        )}

        <label className="file-drop">
          <span>Upload .csv file</span>
          <input
            type="file"
            accept=".csv,text/csv,text/plain"
            onChange={(e) => handleFile(e.target.files?.[0] ?? null)}
          />
        </label>

        <textarea
          className="bulk-textarea"
          rows={6}
          value={csvText}
          onChange={(e) => {
            setCsvText(e.target.value);
            setPreview(null);
          }}
          placeholder={placeholder}
        />

        {error && <div className="alert-banner alert-danger">{error}</div>}

        {preview && (
          <div className="diff-card">
            <div className="diff-row">
              <span className="badge badge-green">+{preview.added.length} Added</span>
              <span className="badge badge-blue">~{preview.updated.length} Updated</span>
              {mode === "replace" && (
                <span className="badge badge-red">-{preview.removed.length} Removed</span>
              )}
              <span className="muted">Total after: {preview.total_after}</span>
            </div>
            {preview.added.length > 0 && (
              <div className="diff-list">
                <strong>Add:</strong> {preview.added.join(", ")}
              </div>
            )}
            {preview.removed.length > 0 && (
              <div className="diff-list diff-removed">
                <strong>Remove:</strong> {preview.removed.join(", ")}
              </div>
            )}
            {preview.errors.length > 0 && (
              <div className="alert-banner alert-danger">
                {preview.errors.map((er, i) => (
                  <div key={i}>• {er}</div>
                ))}
              </div>
            )}
          </div>
        )}

        <div className="modal-actions">
          <button type="button" className="btn btn-secondary" disabled={busy} onClick={() => runImport(true)}>
            {busy ? "Checking…" : "Preview Diff"}
          </button>
          <button
            type="button"
            className={mode === "replace" ? "btn btn-danger" : "btn btn-primary"}
            disabled={busy || (preview !== null && preview.errors.length > 0)}
            onClick={() => runImport(false)}
          >
            {busy ? "Applying…" : mode === "replace" ? "Confirm Replace All" : "Apply Merge"}
          </button>
        </div>
      </div>
    </div>
  );
}
