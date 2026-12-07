import { NextRequest, NextResponse } from "next/server";

const BACKEND_URL = (process.env.BACKEND_API_URL || "http://127.0.0.1:8000").replace(/\/$/, "");

async function proxy(req: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  const { path } = await context.params;
  const qs = req.nextUrl.search || "";
  const target = `${BACKEND_URL}/${path.join("/")}${qs}`;

  const headers = new Headers();
  const ct = req.headers.get("content-type");
  if (ct) headers.set("content-type", ct);
  const secret = (process.env.API_SHARED_SECRET || "").trim();
  if (secret) {
    headers.set("Authorization", `Bearer ${secret}`);
  }

  const hasBody = !["GET", "HEAD"].includes(req.method);
  const body = hasBody ? await req.arrayBuffer() : undefined;

  try {
    const upstream = await fetch(target, {
      method: req.method,
      headers,
      body,
      cache: "no-store",
    });
    const respHeaders = new Headers();
    const uct = upstream.headers.get("content-type");
    if (uct) respHeaders.set("content-type", uct);
    const cd = upstream.headers.get("content-disposition");
    if (cd) respHeaders.set("content-disposition", cd);
    const data = await upstream.arrayBuffer();
    return new NextResponse(data, { status: upstream.status, headers: respHeaders });
  } catch (err) {
    return NextResponse.json(
      { error: "Backend API unreachable", detail: String(err) },
      { status: 502 }
    );
  }
}

export const GET = proxy;
export const POST = proxy;
export const PUT = proxy;
export const PATCH = proxy;
export const DELETE = proxy;
