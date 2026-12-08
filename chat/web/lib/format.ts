// Formatting helpers usable on server and client.

export function parseUtc(iso: string): Date {
  // The backend sends UTC; older rows may lack the trailing "Z".
  return new Date(/[zZ]|[+-]\d{2}:\d{2}$/.test(iso) ? iso : `${iso}Z`);
}

export function formatLocalDateTime(iso: string | null | undefined, fallback = ""): string {
  if (!iso) return fallback;
  const d = parseUtc(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 16).replace("T", " ");
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function formatUsd(n: number, digits = 2): string {
  return `$${n.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;
}

export function daysAgoIso(days: number): string {
  const d = new Date();
  d.setDate(d.getDate() - days);
  return d.toISOString().slice(0, 10);
}

export function runLabel(mode: string): string {
  return mode === "options_desk" ? "Options Desk" : "Full Review";
}

// Normalise a ticker form field ("  aapl ") to "AAPL".
export function toSymbol(raw: FormDataEntryValue | string | null): string {
  return String(raw ?? "").trim().toUpperCase();
}
