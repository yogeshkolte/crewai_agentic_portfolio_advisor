import { NextRequest, NextResponse } from "next/server";
import { SESSION_COOKIE, authConfigError, authMode, verifySession } from "./lib/auth";

const PUBLIC_PATHS = ["/signin", "/api/auth/", "/manifest.json", "/icon.svg", "/_next/", "/favicon.ico"];

export async function middleware(req: NextRequest) {
  const { pathname } = req.nextUrl;
  if (PUBLIC_PATHS.some((p) => pathname.startsWith(p))) {
    return NextResponse.next();
  }

  if (authMode() === "off") {
    return NextResponse.next();
  }

  // Fail closed if production auth config is incomplete.
  const cfgErr = authConfigError();
  if (cfgErr) {
    return NextResponse.json({ error: "Auth misconfigured", detail: cfgErr }, { status: 503 });
  }

  const token = req.cookies.get(SESSION_COOKIE)?.value;
  const session = await verifySession(token);
  if (!session) {
    if (pathname.startsWith("/api/")) {
      return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
    }
    const url = req.nextUrl.clone();
    url.pathname = "/signin";
    return NextResponse.redirect(url);
  }

  return NextResponse.next();
}

export const config = {
  matcher: ["/((?!_next/static|_next/image).*)"],
};
