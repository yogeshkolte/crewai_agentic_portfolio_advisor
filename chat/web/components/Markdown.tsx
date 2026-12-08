// Renders the crew's Markdown reports (headings, tables, lists, callouts, inline code/bold).
// No hooks, so it renders on the server by default and inside client components when imported there.
import { Fragment, type ReactNode } from "react";

const ISO_DATE = /^20\d{2}-\d{2}-\d{2}(?:[–—-](?:20\d{2}-)?\d{2}(?:-\d{2})?)?$/;
const EMOJI_TAG = /^[🔴🟠🟢❌⚪]\s*\*\*(.+)\*\*$/u;
const INLINE_TOKENS = /(`[^`]+`|[🔴🟠🟢❌⚪]\s*\*\*[^*]+\*\*|\*\*[^*]+\*\*)/u;

function escapeRegExp(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function wordRegExp(word: string, flags = "i"): RegExp {
  return new RegExp(`\\b(${escapeRegExp(word)})\\b`, flags);
}

function clean(raw: string): string {
  return raw.replace(/[*_`🔴🟠🟢⚪❌]/gu, "").trim();
}

export function actionBadgeClass(raw: string): string {
  const low = clean(raw).toLowerCase();
  if (["exit", "remove", "undefined", "breach", "broken"].some((w) => low.includes(w))) return "badge badge-red";
  if (["trim", "sto", "weakening", "warn", "rich"].some((w) => low.includes(w))) return "badge badge-orange";
  if (["buy", "add", "bto", "shortlist", "defined", "intact", "cheap"].some((w) => low.includes(w)) || low === "ok") {
    return "badge badge-green";
  }
  return "badge badge-gray";
}

export function convictionBadgeClass(conv: string): string {
  const c = clean(conv).toUpperCase().slice(0, 1);
  if (c === "H") return "badge badge-violet";
  if (c === "M") return "badge badge-blue";
  return "badge badge-gray";
}

function highlight(text: string, spot: string): ReactNode {
  if (!spot || !wordRegExp(spot).test(text)) return text;
  return text.split(wordRegExp(spot, "gi")).map((part, j) =>
    part.toUpperCase() === spot ? (
      <mark key={j} className="spot-mark">
        {part}
      </mark>
    ) : (
      part
    ),
  );
}

export function Inline({ text, spotlight = "" }: { text: string; spotlight?: string }) {
  const spot = spotlight.trim().toUpperCase();
  const parts = text.split(new RegExp(INLINE_TOKENS.source, "gu"));
  return parts.map((tok, i) => {
    if (!tok) return null;
    const tag = EMOJI_TAG.exec(tok);
    if (tag) {
      const label = tag[1].trim();
      return (
        <span key={i} className={actionBadgeClass(label)}>
          {label.toUpperCase()}
        </span>
      );
    }
    if (tok.startsWith("`") && tok.endsWith("`")) {
      const inner = tok.slice(1, -1);
      if (spot && inner.toUpperCase() === spot) {
        return (
          <mark key={i} className="spot-mark">
            {inner}
          </mark>
        );
      }
      return (
        <code key={i} className={ISO_DATE.test(inner) ? "pill-date" : "pill-ticker"}>
          {inner}
        </code>
      );
    }
    if (tok.startsWith("**") && tok.endsWith("**")) return <strong key={i}>{tok.slice(2, -2)}</strong>;
    return <Fragment key={i}>{highlight(tok, spot)}</Fragment>;
  });
}

function splitCells(line: string): string[] {
  let s = line.trim();
  if (s.startsWith("|")) s = s.slice(1);
  if (s.endsWith("|")) s = s.slice(0, -1);
  return s.split("|").map((c) => c.trim());
}

function isSeparator(line: string): boolean {
  const s = line.trim();
  return s.includes("|") && s.includes("-") && /^\|?[\s:\-|—]+$/.test(s);
}

function Cell({ cell, header, spot }: { cell: string; header: string; spot: string }) {
  const value = clean(cell);
  if ((header === "symbol" || header === "ticker") && value && value !== "N/A") {
    return spot && value.toUpperCase() === spot ? (
      <mark className="spot-mark">{value}</mark>
    ) : (
      <code className="pill-ticker">{value}</code>
    );
  }
  if (value && (header === "action" || header === "verdict" || header.includes("risk type") || header === "status")) {
    return <span className={actionBadgeClass(value)}>{value.toUpperCase()}</span>;
  }
  if (header.includes("conviction") && ["H", "M", "L"].includes(value.toUpperCase().slice(0, 1))) {
    return <span className={convictionBadgeClass(value)}>{value.toUpperCase()}</span>;
  }
  return <Inline text={cell} spotlight={spot} />;
}

function Table({ header, rows, spot, filter }: { header: string[]; rows: string[][]; spot: string; filter: boolean }) {
  const headersLow = header.map((h) => clean(h).toLowerCase());
  const shown = filter && spot ? rows.filter((r) => r.some((c) => wordRegExp(spot).test(c))) : rows;
  return (
    <div className="table-scroll">
      <table className="md-table">
        <thead>
          <tr>
            {header.map((h, i) => (
              <th key={i}>{clean(h)}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {shown.length === 0 ? (
            <tr>
              <td colSpan={header.length} className="muted">
                No rows matching {spot}.
              </td>
            </tr>
          ) : (
            shown.map((r, ri) => (
              <tr key={ri}>
                {header.map((_, ci) => (
                  <td key={ci}>
                    <Cell cell={r[ci] ?? ""} header={headersLow[ci] ?? ""} spot={spot} />
                  </td>
                ))}
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  );
}

export function Markdown({
  markdown,
  spotlight = "",
  filterTables = false,
}: {
  markdown: string;
  spotlight?: string;
  filterTables?: boolean;
}) {
  const spot = spotlight.trim().toUpperCase();
  const lines = (markdown || "").split(/\r?\n/);
  const blocks: ReactNode[] = [];
  let i = 0;

  while (i < lines.length) {
    const s = lines[i].trim();
    const key = i;
    if (!s) {
      i++;
    } else if (s === "---") {
      blocks.push(<hr key={key} className="md-hr" />);
      i++;
    } else if (/^#{1,3} /.test(s)) {
      const level = s.indexOf(" ");
      const Tag = (["h2", "h3", "h4"] as const)[level - 1];
      blocks.push(
        <Tag key={key} className={`md-h${level}`}>
          <Inline text={s.slice(level + 1)} spotlight={spot} />
        </Tag>,
      );
      i++;
    } else if (s.startsWith(">")) {
      const quote: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith(">")) {
        quote.push(lines[i].trim().replace(/^>\s?/, ""));
        i++;
      }
      const degraded = quote.join("\n").includes("DEGRADED REPORT");
      blocks.push(
        <div key={key} className={`md-callout ${degraded ? "md-callout-warn" : ""}`}>
          {quote.map((q, k) => (
            <div key={k}>
              <Inline text={q.replace(/^###\s+/, "").replace(/^-\s+/, "• ")} spotlight={spot} />
            </div>
          ))}
        </div>,
      );
    } else if (s.includes("|") && i + 1 < lines.length && isSeparator(lines[i + 1])) {
      const header = splitCells(lines[i]);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {
        rows.push(splitCells(lines[i]));
        i++;
      }
      blocks.push(<Table key={key} header={header} rows={rows} spot={spot} filter={filterTables} />);
    } else if (/^[-*]\s+/.test(s)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*[-*]\s+/, "").trim());
        i++;
      }
      blocks.push(
        <ul key={key} className="md-list">
          {items.map((it, k) => (
            <li key={k}>
              <Inline text={it} spotlight={spot} />
            </li>
          ))}
        </ul>,
      );
    } else {
      blocks.push(
        <p key={key} className="md-p">
          <Inline text={s} spotlight={spot} />
        </p>,
      );
      i++;
    }
  }
  return <div className="md-body">{blocks}</div>;
}
