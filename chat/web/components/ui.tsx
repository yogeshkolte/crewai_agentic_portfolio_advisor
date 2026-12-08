"use client";
// Small client building blocks shared by the forms and lists.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useFormStatus } from "react-dom";
import { formatLocalDateTime } from "@/lib/format";
import type { ActionResult } from "@/lib/types";

// Run timestamps are UTC; show them in the viewer's time zone. The server renders its own zone,
// so the text may differ once the browser takes over.
export function LocalTime({ iso, fallback = "" }: { iso: string | null | undefined; fallback?: string }) {
  return <span suppressHydrationWarning>{formatLocalDateTime(iso, fallback)}</span>;
}

// Submit button that disables itself while its form's Server Action runs.
export function SubmitButton({
  children,
  pendingText,
  className = "btn btn-primary",
  name,
  value,
  disabled,
}: {
  children: ReactNode;
  pendingText?: string;
  className?: string;
  name?: string;
  value?: string;
  disabled?: boolean;
}) {
  const { pending } = useFormStatus();
  return (
    <button type="submit" className={className} name={name} value={value} disabled={disabled || pending}>
      {pending && pendingText ? pendingText : children}
    </button>
  );
}

// Outcome of the last action; dismissible.
export function ResultBanner({ result }: { result: ActionResult | null }) {
  const [hidden, setHidden] = useState<ActionResult | null>(null);
  if (!result || hidden === result) return null;
  return (
    <div className={`toast-bar ${result.ok ? "" : "toast-error"}`} role="status">
      <span>{result.ok ? result.message : result.error}</span>
      <button type="button" className="btn-icon" aria-label="Dismiss" onClick={() => setHidden(result)}>
        ✕
      </button>
    </div>
  );
}

// Modal built on the native <dialog>: focus trapping, Esc to close and the backdrop come for free.
export function Modal({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  // No close() on cleanup: it fires onClose (Strict Mode re-runs effects), and unmounting removes
  // the dialog anyway.
  useEffect(() => {
    const dialog = ref.current;
    if (dialog && !dialog.open) dialog.showModal();
  }, []);
  return (
    <dialog ref={ref} className="modal-sheet" onClose={onClose} aria-label={title}>
      <div className="modal-head">
        <h3>{title}</h3>
        <button type="button" className="btn-icon" aria-label="Close" onClick={onClose}>
          ✕
        </button>
      </div>
      {children}
    </dialog>
  );
}
