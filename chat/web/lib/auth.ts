/**
 * Single-owner fail-closed authentication helper ("Locked Down to You Only").
 *
 * Uses Web Crypto API (HMAC-SHA256) so it works identically in Next.js Edge Middleware
 * and Node.js Route Handlers with zero third-party auth dependencies.
 *
 * Env vars:
 *   ENVIRONMENT=local|production
 *   AUTH_MODE=off|google          (production FAILS CLOSED unless AUTH_MODE=google)
 *   ALLOWED_EMAILS=you@gmail.com  (exact allowlist; comma-separated)
 *   AUTH_SECRET=<32+ random chars>
 *   GOOGLE_CLIENT_ID=...
 *   GOOGLE_CLIENT_SECRET=...
 */

export const SESSION_COOKIE = "advisor_session";
const SESSION_TTL_SEC = 60 * 60 * 24 * 7; // 7 days

export type SessionPayload = {
  email: string;
  name?: string;
  exp: number;
};

export function isProduction(): boolean {
  return (process.env.ENVIRONMENT || "").toLowerCase() === "production";
}

export function authMode(): "off" | "google" {
  const mode = (process.env.AUTH_MODE || (isProduction() ? "google" : "off")).toLowerCase();
  if (isProduction()) return "google";
  return mode === "google" ? "google" : "off";
}

export function allowedEmails(): string[] {
  return (process.env.ALLOWED_EMAILS || "")
    .split(",")
    .map((e) => e.trim().toLowerCase())
    .filter(Boolean);
}

export function isEmailAllowed(email: string): boolean {
  const allow = allowedEmails();
  if (allow.length === 0) return false;
  return allow.includes(email.trim().toLowerCase());
}

export function authConfigError(): string | null {
  if (authMode() === "off") return null;
  const secret = process.env.AUTH_SECRET || "";
  if (secret.length < 32) return "AUTH_SECRET must be at least 32 characters in Google auth mode.";
  if (allowedEmails().length === 0) return "ALLOWED_EMAILS must specify at least one authorized email.";
  if (!process.env.GOOGLE_CLIENT_ID || !process.env.GOOGLE_CLIENT_SECRET) {
    return "GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET are required.";
  }
  return null;
}

function toBase64Url(bytes: Uint8Array): string {
  let bin = "";
  for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function fromBase64Url(b64: string): Uint8Array {
  const padded = b64.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((b64.length + 3) % 4);
  const bin = atob(padded);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

async function importHmacKey(secret: string): Promise<CryptoKey> {
  return crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign", "verify"]
  );
}

export async function signSession(email: string, name?: string): Promise<string> {
  const secret = process.env.AUTH_SECRET || "";
  const payload: SessionPayload = {
    email: email.trim().toLowerCase(),
    name,
    exp: Math.floor(Date.now() / 1000) + SESSION_TTL_SEC,
  };
  const body = toBase64Url(new TextEncoder().encode(JSON.stringify(payload)));
  const key = await importHmacKey(secret);
  const sig = new Uint8Array(await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(body)));
  return `${body}.${toBase64Url(sig)}`;
}

export async function verifySession(token: string | undefined): Promise<SessionPayload | null> {
  if (!token) return null;
  const secret = process.env.AUTH_SECRET || "";
  if (secret.length < 32) return null;
  const parts = token.split(".");
  if (parts.length !== 2) return null;
  try {
    const key = await importHmacKey(secret);
    const sigBytes = fromBase64Url(parts[1]);
    const sigBuf = new Uint8Array(sigBytes).buffer;
    const ok = await crypto.subtle.verify("HMAC", key, sigBuf, new TextEncoder().encode(parts[0]));
    if (!ok) return null;
    const payload = JSON.parse(new TextDecoder().decode(fromBase64Url(parts[0]))) as SessionPayload;
    if (!payload.email || !payload.exp || payload.exp < Math.floor(Date.now() / 1000)) return null;
    if (!isEmailAllowed(payload.email)) return null;
    return payload;
  } catch {
    return null;
  }
}
