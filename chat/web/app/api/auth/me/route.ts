import { NextRequest, NextResponse } from "next/server";
import { SESSION_COOKIE, authMode, verifySession } from "../../../../lib/auth";

export async function GET(req: NextRequest) {
  const mode = authMode();
  if (mode === "off") {
    return NextResponse.json({ auth_mode: "off", email: "local" });
  }
  const session = await verifySession(req.cookies.get(SESSION_COOKIE)?.value);
  if (!session) {
    return NextResponse.json({ auth_mode: "google", email: null }, { status: 401 });
  }
  return NextResponse.json({ auth_mode: "google", email: session.email, name: session.name });
}
