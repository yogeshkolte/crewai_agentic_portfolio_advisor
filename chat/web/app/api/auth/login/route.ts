import { NextRequest, NextResponse } from "next/server";
import { authConfigError } from "../../../../lib/auth";

export async function GET(req: NextRequest) {
  const err = authConfigError();
  if (err) {
    return NextResponse.json({ error: err }, { status: 503 });
  }
  const state = crypto.randomUUID();
  const origin = process.env.APP_URL || req.nextUrl.origin;
  const redirectUri = `${origin.replace(/\/$/, "")}/api/auth/callback`;

  const params = new URLSearchParams({
    client_id: process.env.GOOGLE_CLIENT_ID!,
    redirect_uri: redirectUri,
    response_type: "code",
    scope: "openid email profile",
    state,
    prompt: "select_account",
  });

  const res = NextResponse.redirect(`https://accounts.google.com/o/oauth2/v2/auth?${params.toString()}`);
  res.cookies.set("oauth_state", state, {
    httpOnly: true,
    sameSite: "lax",
    secure: origin.startsWith("https://"),
    path: "/",
    maxAge: 600,
  });
  return res;
}
