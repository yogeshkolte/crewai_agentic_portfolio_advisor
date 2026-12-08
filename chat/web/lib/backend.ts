// Server-only access to the FastAPI backend (api/server.py). Pages read through these helpers and
// Server Actions write through them; the browser never calls the backend for data, and the shared
// secret never leaves the server.
import "server-only";
import { cache } from "react";
import { connection } from "next/server";
import type { Bootstrap, RunSummary } from "./types";

const BACKEND_URL = (process.env.BACKEND_API_URL || "http://127.0.0.1:8000").replace(/\/$/, "");
const TIMEOUT_MS = 15_000;

export class BackendError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "BackendError";
  }
}

function errorMessage(body: unknown, status: number): string {
  const b = body as { detail?: unknown; error?: unknown } | null;
  const detail = b?.detail as { errors?: unknown } | string | undefined;
  if (detail && typeof detail === "object" && Array.isArray(detail.errors)) return detail.errors.join("; ");
  if (typeof detail === "string") return detail;
  if (detail) return JSON.stringify(detail);
  if (typeof b?.error === "string") return b.error;
  return `Backend returned HTTP ${status}`;
}

export async function backendFetch<T>(path: string, init: { method?: string; body?: unknown } = {}): Promise<T> {
  // Data lives in the backend DB and changes outside Next.js: always render per request.
  await connection();
  const headers = new Headers({ Accept: "application/json" });
  const secret = (process.env.API_SHARED_SECRET || "").trim();
  if (secret) headers.set("Authorization", `Bearer ${secret}`);
  if (init.body !== undefined) headers.set("Content-Type", "application/json");

  let res: Response;
  try {
    res = await fetch(`${BACKEND_URL}${path}`, {
      method: init.method ?? "GET",
      headers,
      body: init.body === undefined ? undefined : JSON.stringify(init.body),
      cache: "no-store",
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
  } catch (err) {
    const why = err instanceof Error && err.name === "TimeoutError" ? "timed out" : "is unreachable";
    throw new BackendError(`Portfolio Advisor API (${BACKEND_URL}) ${why}. Is ./start_web.sh running?`, 503);
  }
  const body: unknown = await res.json().catch(() => null);
  if (!res.ok) throw new BackendError(errorMessage(body, res.status), res.status);
  return body as T;
}

// One backend round trip per request, shared by the layout and the page.
export const getBootstrap = cache(() => backendFetch<Bootstrap>("/api/bootstrap"));

export const getRun = cache(async (runId: string) => {
  const res = await backendFetch<{ run: RunSummary }>(`/api/runs/${encodeURIComponent(runId)}`);
  return res.run;
});
