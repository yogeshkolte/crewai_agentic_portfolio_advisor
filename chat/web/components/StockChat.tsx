"use client";

// Live stock chat (CopilotKit → /api/copilotkit → Python agent). Only the /chat route loads it.
import { useEffect, useState } from "react";
import {
  CopilotChat,
  CopilotKitProvider,
  UseAgentUpdate,
  useAgent,
  useConfigureSuggestions,
  useDefaultRenderTool,
} from "@copilotkit/react-core/v2";
import "@copilotkit/react-core/v2/styles.css";

const AGENT = "stock_chat";
const TOOL_LABEL: Record<string, string> = { get_quote: "price", get_news: "news" };

type ToolCall = { id: string; function: { name: string; arguments: string } };
type ChatMessage = { role: string; content?: unknown; toolCalls?: ToolCall[]; toolCallId?: string };

function symbolOf(args: unknown): string {
  if (typeof args === "string") {
    try {
      args = JSON.parse(args);
    } catch {
      return "";
    }
  }
  const s = (args as { symbol?: unknown } | null)?.symbol;
  return typeof s === "string" ? s.toUpperCase() : "";
}

function describe(calls: ToolCall[]): string {
  const bySymbol = new Map<string, string[]>();
  for (const c of calls) {
    const sym = symbolOf(c.function.arguments) || "the stock";
    const what = TOOL_LABEL[c.function.name] ?? c.function.name;
    bySymbol.set(sym, [...(bySymbol.get(sym) ?? []), what]);
  }
  return [...bySymbol].map(([sym, what]) => `${sym} ${what.join(" and ")}`).join(", ");
}

function phase(messages: ChatMessage[]): string {
  const lastUser = messages.map((m) => m.role).lastIndexOf("user");
  const turn = messages.slice(lastUser + 1);
  const answered = new Set(turn.filter((m) => m.role === "tool").map((m) => m.toolCallId));
  const pending = turn.flatMap((m) => m.toolCalls ?? []).filter((c) => !answered.has(c.id));
  if (pending.length) return `Getting ${describe(pending)}…`;
  const last = turn[turn.length - 1];
  if (last?.role === "assistant" && typeof last.content === "string" && last.content.trim()) return "Writing the answer…";
  if (answered.size) return "Reading the results…";
  return "Thinking…";
}

function StatusLine() {
  const { agent } = useAgent({
    agentId: AGENT,
    updates: [UseAgentUpdate.OnMessagesChanged, UseAgentUpdate.OnRunStatusChanged],
  });
  const [started] = useState(() => Date.now());
  const [now, setNow] = useState(started);
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);
  const secs = Math.floor((now - started) / 1000);
  return (
    <div className="status" role="status" aria-live="polite">
      <span className="spinner-sm" aria-hidden="true" />
      <span>{phase(agent.messages as unknown as ChatMessage[])}</span>
      {secs > 0 && <span className="muted">{secs}s</span>}
    </div>
  );
}

function summarize(name: string, result: string | undefined): { ok: boolean; text: string } {
  let r: Record<string, any>;
  try {
    r = JSON.parse(result ?? "");
  } catch {
    return { ok: true, text: "done" };
  }
  if (r.error) return { ok: false, text: String(r.error) };
  if (name === "get_quote") {
    if (r.price == null) return { ok: false, text: "no price available" };
    const sign = (n: number) => (n > 0 ? "+" : "");
    const change = r.change != null ? `, ${sign(r.change)}${r.change.toFixed(2)} (${sign(r.change_pct)}${r.change_pct}%)` : "";
    return { ok: true, text: `${Number(r.price).toFixed(2)} ${r.currency ?? ""}${change}` };
  }
  if (name === "get_news") {
    const n = Array.isArray(r.articles) ? r.articles.length : 0;
    return n ? { ok: true, text: `${n} article(s) today` } : { ok: true, text: "using recent articles" };
  }
  return { ok: true, text: "done" };
}

function ToolRow(props: { name: string; parameters: unknown; status: string; result: string | undefined }) {
  const sym = symbolOf(props.parameters);
  const what = `${sym ? sym + " " : ""}${TOOL_LABEL[props.name] ?? props.name}`;
  if (props.status !== "complete") {
    return (
      <div className="tool-row">
        <span className="spinner-sm" aria-hidden="true" />
        <span>Getting {what}…</span>
      </div>
    );
  }
  const { ok, text } = summarize(props.name, props.result);
  return (
    <div className={`tool-row ${ok ? "" : "tool-row-error"}`}>
      <span>{ok ? "✓" : "!"}</span>
      <strong>{what}</strong>
      <span className="muted">{text}</span>
    </div>
  );
}

function StockChatInner({ heldSymbols }: { heldSymbols: string[] }) {
  const top = heldSymbols.slice(0, 3);
  useConfigureSuggestions({
    available: "before-first-message",
    consumerAgentId: AGENT,
    suggestions: [
      { title: `${top[0] || "AAPL"} today`, message: `How is ${top[0] || "AAPL"} doing today?` },
      { title: `${top[1] || "NVDA"} price`, message: `What's ${top[1] || "NVDA"} trading at right now?` },
      { title: `${top[2] || "MSFT"} news`, message: `Any news about ${top[2] || "MSFT"} today?` },
    ],
  });
  useDefaultRenderTool({ render: (p) => <ToolRow {...p} /> });

  return (
    <CopilotChat
      agentId={AGENT}
      className="chat-box"
      messageView={{ cursor: StatusLine }}
      labels={{ chatInputPlaceholder: "Ask about any ticker, e.g. GOOGL price and news" }}
    />
  );
}

export function StockChat({ heldSymbols }: { heldSymbols: string[] }) {
  return (
    <div className="chat-wrap">
      <CopilotKitProvider runtimeUrl="/api/copilotkit">
        <StockChatInner heldSymbols={heldSymbols} />
      </CopilotKitProvider>
    </div>
  );
}
