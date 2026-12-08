// Server-only session checks. proxy.ts guards every route, but Server Actions are plain POST
// endpoints, so each one verifies the session again (Next.js data-security guidance).
import "server-only";
import { cache } from "react";
import { cookies } from "next/headers";
import { SESSION_COOKIE, authMode, verifySession } from "./auth";

export type Viewer = { authMode: "off" | "google"; email: string | null };

export const getViewer = cache(async (): Promise<Viewer | null> => {
  const mode = authMode();
  if (mode === "off") return { authMode: mode, email: null };
  const session = await verifySession((await cookies()).get(SESSION_COOKIE)?.value);
  return session ? { authMode: mode, email: session.email } : null;
});

export async function requireViewer(): Promise<Viewer> {
  const viewer = await getViewer();
  if (!viewer) throw new Error("Unauthorized");
  return viewer;
}
