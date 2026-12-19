import { NextRequest, NextResponse } from "next/server";

const cookie = "docpilot_session";
const api = (process.env.API_BASE_URL || "http://127.0.0.1:8001").replace(/\/$/, "");
type Context = { params: Promise<{ path: string[] }> };

async function gateway(request: NextRequest, context: Context) {
  const { path } = await context.params;
  const route = path.join("/");
  const method = request.method;
  const baseHeaders = { "Cache-Control": "private, no-store" };
  if (
    request.headers.get("X-DocPilot") !== "web" ||
    (request.headers.has("sec-fetch-site") && request.headers.get("sec-fetch-site") !== "same-origin")
  )
    return new Response(null, { status: 403 });
  if (
    !path.every((p) => /^[a-z0-9-]+$/.test(p)) ||
    !["auth", "overview", "knowledge-bases", "notebook"].includes(path[0])
  )
    return new Response(null, { status: 404 });
  const options = {
    httpOnly: true,
    secure: process.env.DOCPILOT_HTTPS === "1" || request.nextUrl.protocol === "https:",
    sameSite: "strict" as const,
    path: "/gateway",
  };
  if (route === "auth/logout" && method === "POST") {
    const response = new NextResponse(null, { status: 204, headers: baseHeaders });
    response.cookies.set(cookie, "", { ...options, maxAge: 0 });
    return response;
  }
  const headers = new Headers();
  const token = request.cookies.get(cookie)?.value;
  const login = route === "auth/login";
  if (!login && route !== "auth/register") {
    if (!token) return new Response(null, { status: 401, headers: baseHeaders });
    headers.set("Authorization", "Bearer " + token);
  }
  if (Number(request.headers.get("content-length")) > 11 * 1024 * 1024)
    return new Response(null, { status: 413 });
  if (route.endsWith("/messages/stream"))
    headers.set("X-DocPilot-Model", request.headers.get("X-DocPilot-Model") || "local");
  const content = request.headers.get("content-type");
  if (content) headers.set("Content-Type", content);
  try {
    const upstream = await fetch(api + "/api/v1/" + route + request.nextUrl.search, {
      method,
      headers,
      body: request.body,
      duplex: "half",
      cache: "no-store",
      redirect: "error",
      signal: request.signal,
    } as RequestInit);
    // Keep bearer tokens out of browser JavaScript. Never forward validation input (including passwords).
    if (login && upstream.ok) {
      const { access_token } = await upstream.json();
      if (typeof access_token !== "string") throw Error();
      const response = new NextResponse(null, { status: 204, headers: baseHeaders });
      response.cookies.set(cookie, access_token, options);
      return response;
    }
    if (route === "auth/me" && upstream.ok) {
      const profile = await upstream.json();
      return NextResponse.json(
        { ...profile, generation: upstream.headers.get("X-DocPilot-Model") || "local" },
        { headers: baseHeaders },
      );
    }
    if (!upstream.ok && path[0] === "auth")
      return new Response(null, { status: upstream.status, headers: baseHeaders });
    return new Response(upstream.body, {
      status: upstream.status,
      headers: {
        ...baseHeaders,
        "Content-Type": upstream.headers.get("content-type") || "application/json",
        "X-Accel-Buffering": "no",
      },
    });
  } catch {
    return new Response(null, { status: 502, headers: baseHeaders });
  }
}
export { gateway as GET, gateway as POST, gateway as PATCH, gateway as DELETE };
