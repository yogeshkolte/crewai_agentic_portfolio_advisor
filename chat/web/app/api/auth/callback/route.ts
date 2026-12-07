import { NextRequest, NextResponse } from "next/server";
import { SESSION_COOKIE, isEmailAllowed, signSession } from "../../../../lib/auth";

export async function GET(req: NextRequest) {
  const code = req.nextUrl.searchParams.get("code");
  const state = req.nextUrl.searchParams.get("state");
  const expectedState = req.cookies.get("oauth_state")?.value;

  if (!code || !state || !expectedState || state !== expectedState) {
    return NextResponse.redirect(new URL("/signin?error=invalid_state", req.url));
  }

  const origin = process.env.APP_URL || req.nextUrl.origin;
  const redirectUri = `${origin.replace(/\/$/, "")}/api/auth/callback`;

  const tokenRes = await fetch("https://oauth2.googleapis.com/token", {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      code,
      client_id: process.env.GOOGLE_CLIENT_ID!,
      client_secret: process.env.GOOGLE_CLIENT_SECRET!,
      redirect_uri: redirectUri,
      grant_type: "authorization_code",
    }),
  });
  if (!tokenRes.ok) {
    return NextResponse.redirect(new URL("/signin?error=token_exchange", req.url));
  }
  const tokenJson = (await tokenRes.json()) as { access_token?: string };
  if (!tokenJson.access_token) {
    return NextResponse.redirect(new URL("/signin?error=no_token", req.url));
  }

  const userRes = await fetch("https://www.googleapis.com/oauth2/v3/userinfo", {
    headers: { Authorization: `Bearer ${tokenJson.access_token}` },
  });
  if (!userRes.ok) {
    return NextResponse.redirect(new URL("/signin?error=userinfo", req.url));
  }
  const user = (await userRes.json()) as { email?: string; email_verified?: boolean; name?: string };

  if (!user.email || !user.email_verified || !isEmailAllowed(user.email)) {
    const denied = NextResponse.redirect(new URL("/signin?error=not_authorized", req.url));
    denied.cookies.delete("oauth_state");
    return denied;
  }

  const sessionToken = await signSession(user.email, user.name);
  const res = NextResponse.redirect(new URL("/", origin));
  res.cookies.delete("oauth_state");
  res.cookies.set(SESSION_COOKIE, sessionToken, {
    httpOnly: true,
    sameSite: "lax",
    secure: origin.startsWith("https://"),
    path: "/",
    maxAge: 60 * 60 * 24 * 7,
  });
  return res;
}
