"use client";

import React from "react";

const ISO_DATE = /^20\d{2}-\d{2}-\d{2}(?:[–—-](?:20\d{2}-)?\d{2}(?:-\d{2})?)?$/;

export function actionBadgeClass(raw: string): string {
  const low = raw.replace(/[*_`🔴🟠🟢⚪❌]/g, "").trim().toLowerCase();
  if (low.includes("exit") || low.includes("remove") || low.includes("undefined") || low.includes("breach") || low.includes("broken")) {
    return "badge badge-red";
  }
  if (low.includes("trim") || low.includes("sto") || low.includes("weakening") || low.includes("warn") || low.includes("rich")) {
    return "badge badge-orange";
  }
  if (low.includes("buy") || low.includes("add") || low.includes("bto") || low.includes("shortlist") || low.includes("defined") || low.includes("intact") || low === "ok" || low.includes("cheap")) {
    return "badge badge-green";
  }
  return "badge badge-gray";
}

export function convictionBadgeClass(conv: string): string {
  const c = conv.replace(/[*_`]/g, "").trim().toUpperCase().slice(0, 1);
  if (c === "H") return "badge badge-violet";
  if (c === "M") return "badge badge-blue";
  return "badge badge-gray";
}

export function renderInline(text: string, spotlight = ""): React.ReactNode {
  const spot = spotlight.trim().toUpperCase();
  // Tokenize code spans, bold, and emoji-action tags cleanly
  const tokens = text.split(/(`[^`]+`|\*\*[^*]+\*\*|🔴\s*\*\*[^*]+\*\*|🟠\s*\*\*[^*]+\*\*|🟢\s*\*\*[^*]+\*\*|❌\s*\*\*[^*]+\*\*|⚪\s*\*\*[^*]+\*\*)/g);
  return tokens.map((tok, i) => {
    if (!tok) return null;
    if (/^[🔴🟠🟢❌⚪]\s*\*\*(.+)\*\*$/.test(tok)) {
      const label = tok.replace(/^[🔴🟠🟢❌⚪]\s*\*\*|\*\*$/g, "").trim();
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
      if (ISO_DATE.test(inner)) {
        return (
          <code key={i} className="pill-date">
            {inner}
          </code>
        );
      }
      return (
        <code key={i} className="pill-ticker">
          {inner}
        </code>
      );
    }
    if (tok.startsWith("**") && tok.endsWith("**")) {
      const inner = tok.slice(2, -2);
      return <strong key={i}>{inner}</strong>;
    }
    if (spot && new RegExp(`\\b${spot.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\b`, "i").test(tok)) {
      const re = new RegExp(`(\\b${spot.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\b)`, "gi");
      return (
        <React.Fragment key={i}>
          {tok.split(re).map((p, j) =>
            p.toUpperCase() === spot ? (
              <mark key={j} className="spot-mark">
                {p}
              </mark>
            ) : (
              p
            )
          )}
        </React.Fragment>
      );
    }
    return tok;
  });
}

function splitCells(line: string): string[] {
  let s = line.trim();
  if (s.startsWith("|")) s = s.slice(1);
  if (s.endsWith("|")) s = s.slice(0, -1);
  return s.split("|").map((c) => c.trim());
}

function isSep(line: string): boolean {
  const s = line.trim();
  return s.includes("|") && s.includes("-") && /^\|?[\s:\-|—]+$/.test(s);
}

export function MarkdownView({
  markdown,
  spotlight = "",
  filterTables = false,
}: {
  markdown: string;
  spotlight?: string;
  filterTables?: boolean;
}) {
  const lines = (markdown || "").split(/\r?\n/);
  const blocks: React.ReactNode[] = [];
  const spot = spotlight.trim().toUpperCase();
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const s = line.trim();
    if (!s) {
      i++;
      continue;
    }
    if (s === "---") {
      blocks.push(<hr key={i} className="md-hr" />);
      i++;
      continue;
    }
    if (s.startsWith("# ")) {
      blocks.push(
        <h2 key={i} className="md-h1">
          {renderInline(s.slice(2), spotlight)}
        </h2>
      );
      i++;
      continue;
    }
    if (s.startsWith("## ")) {
      blocks.push(
        <h3 key={i} className="md-h2">
          {renderInline(s.slice(3), spotlight)}
        </h3>
      );
      i++;
      continue;
    }
    if (s.startsWith("### ")) {
      blocks.push(
        <h4 key={i} className="md-h3">
          {renderInline(s.slice(4), spotlight)}
        </h4>
      );
      i++;
      continue;
    }
    if (s.startsWith(">")) {
      const bq: string[] = [];
      const start = i;
      while (i < lines.length && lines[i].trim().startsWith(">")) {
        bq.push(lines[i].trim().replace(/^>\s?/, ""));
        i++;
      }
      const isDeg = bq.join("\n").includes("DEGRADED REPORT");
      blocks.push(
        <div key={start} className={`md-callout ${isDeg ? "md-callout-warn" : ""}`}>
          {bq.map((b, k) => (
            <div key={k}>{renderInline(b.replace(/^###\s+/, "").replace(/^-\s+/, "• "), spotlight)}</div>
          ))}
        </div>
      );
      continue;
    }
    if (s.includes("|") && i + 1 < lines.length && isSep(lines[i + 1])) {
      const start = i;
      const headers = splitCells(lines[i]);
      const headersLow = headers.map((h) => h.replace(/[*_`]/g, "").toLowerCase());
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {
        rows.push(splitCells(lines[i]));
        i++;
      }
      const filtered =
        filterTables && spot
          ? rows.filter((r) => r.some((c) => new RegExp(`\\b${spot}\\b`, "i").test(c)))
          : rows;

      blocks.push(
        <div key={start} className="table-scroll">
          <table className="md-table">
            <thead>
              <tr>
                {headers.map((h, hi) => (
                  <th key={hi}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {filtered.length === 0 ? (
                <tr>
                  <td colSpan={headers.length} className="muted">
                    No rows matching {spot}.
                  </td>
                </tr>
              ) : (
                filtered.map((r, ri) => (
                  <tr key={ri}>
                    {headers.map((_, ci) => {
                      const cell = r[ci] ?? "";
                      const h = headersLow[ci] ?? "";
                      const clean = cell.replace(/[*_`🔴🟠🟢⚪❌]/g, "").trim();
                      if ((h === "symbol" || h === "ticker") && clean && clean !== "N/A") {
                        return (
                          <td key={ci}>
                            {spot && clean.toUpperCase() === spot ? (
                              <mark className="spot-mark">{clean}</mark>
                            ) : (
                              <code className="pill-ticker">{clean}</code>
                            )}
                          </td>
                        );
                      }
                      if (h === "action" || h === "verdict" || h.includes("risk type") || h === "status") {
                        return (
                          <td key={ci}>
                            <span className={actionBadgeClass(clean)}>{clean.toUpperCase()}</span>
                          </td>
                        );
                      }
                      if (h.includes("conviction") && ["H", "M", "L"].includes(clean.toUpperCase().slice(0, 1))) {
                        return (
                          <td key={ci}>
                            <span className={convictionBadgeClass(clean)}>{clean.toUpperCase()}</span>
                          </td>
                        );
                      }
                      return <td key={ci}>{renderInline(cell, spotlight)}</td>;
                    })}
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      );
      continue;
    }
    if (/^[-*]\s+/.test(s)) {
      const start = i;
      const items: string[] = [];
      while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*[-*]\s+/, "").trim());
        i++;
      }
      blocks.push(
        <ul key={start} className="md-list">
          {items.map((it, k) => (
            <li key={k}>{renderInline(it, spotlight)}</li>
          ))}
        </ul>
      );
      continue;
    }
    blocks.push(
      <p key={i} className="md-p">
        {renderInline(s, spotlight)}
      </p>
    );
    i++;
  }
  return <div className="md-body">{blocks}</div>;
}
