import type { BootstrapPayload } from "../components/api";
import HomeClient from "../components/HomeClient";

// Always render per request: the data lives in the backend DB, never in a build-time snapshot.
export const dynamic = "force-dynamic";

const BACKEND_URL = (process.env.BACKEND_API_URL || "http://127.0.0.1:8000").replace(/\/$/, "");

// Fetch the startup data on the server so the first HTML already contains it. A slow or failed
// client bundle (e.g. the first load while `next dev` is still compiling) then can't leave the
// page stuck on "Loading portfolio data…". On failure the client falls back to fetching it itself.
async function loadBootstrap(): Promise<BootstrapPayload | null> {
  const headers = new Headers();
  const secret = (process.env.API_SHARED_SECRET || "").trim();
  if (secret) headers.set("Authorization", `Bearer ${secret}`);
  try {
    const res = await fetch(`${BACKEND_URL}/api/bootstrap`, {
      headers,
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    });
    return res.ok ? ((await res.json()) as BootstrapPayload) : null;
  } catch {
    return null;
  }
}

export default async function HomePage() {
  return <HomeClient initialData={await loadBootstrap()} />;
}
