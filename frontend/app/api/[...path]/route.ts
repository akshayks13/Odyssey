import { NextRequest } from "next/server";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const MAX_BODY_BYTES = 24_000;
type Context = { params: Promise<{ path: string[] }> };

async function proxy(request: NextRequest, context: Context) {
  const { path } = await context.params;
  const backend = process.env.API_BASE_URL || process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000";
  const headers = new Headers();
  for (const name of ["accept", "content-type", "cookie", "last-event-id", "sec-fetch-site"]) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }

  let body: Uint8Array<ArrayBuffer> | undefined;
  if (request.body) {
    const reader = request.body.getReader();
    const buffer = new Uint8Array(MAX_BODY_BYTES);
    let size = 0;
    while (true) {
      const part = await reader.read();
      if (part.done) break;
      if (size + part.value.byteLength > MAX_BODY_BYTES) {
        await reader.cancel();
        return Response.json({ detail: "This request is too large." }, { status: 413 });
      }
      buffer.set(part.value, size);
      size += part.value.byteLength;
    }
    body = buffer.subarray(0, size);
  }

  try {
    const upstream = await fetch(
      `${backend.replace(/\/$/, "")}/api/${path.map(encodeURIComponent).join("/")}${request.nextUrl.search}`,
      { method: request.method, headers, body, cache: "no-store", signal: request.signal, redirect: "manual" },
    );
    const reply = new Headers({ "Cache-Control": "private, no-store, no-transform" });
    for (const name of ["content-type", "x-accel-buffering", "retry-after"]) {
      const value = upstream.headers.get(name);
      if (value) reply.set(name, value);
    }
    for (const cookie of upstream.headers.getSetCookie()) reply.append("Set-Cookie", cookie);
    return new Response(upstream.body, { status: upstream.status, headers: reply });
  } catch {
    return Response.json({ detail: "The planning server is unavailable. Please try again." }, { status: 502 });
  }
}

export { proxy as GET, proxy as POST, proxy as DELETE };
