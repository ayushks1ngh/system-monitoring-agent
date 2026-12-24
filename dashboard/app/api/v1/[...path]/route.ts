import { NextRequest, NextResponse } from "next/server";
import { basicCredentials } from "@/lib/basic-auth";

// Server-side proxy to the region (or global) plane. The API key stays on the server.
export const dynamic = "force-dynamic";

async function proxy(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  if (req.method !== "GET") {
    // Block cross-site requests: this proxy adds credentials that can approve actions.
    const origin = req.headers.get("origin");
    const sameOrigin = origin !== null && URL.canParse(origin) && new URL(origin).host === req.headers.get("host");
    if (!sameOrigin || !req.headers.get("content-type")?.startsWith("application/json")) {
      return NextResponse.json({ error: "Cross-origin request refused" }, { status: 403 });
    }
  }

  const { path } = await ctx.params;
  const base = process.env.SMA_API_URL || "http://localhost:8888";
  const url = new URL(`/api/v1/${path.map(encodeURIComponent).join("/")}${req.nextUrl.search}`, base);
  if (!url.pathname.startsWith("/api/v1/")) {
    return NextResponse.json({ error: "Not found" }, { status: 404 });
  }

  // The login name goes to the audit log. The password is shared, so the name is as claimed.
  const user = basicCredentials(req.headers.get("authorization"))?.user.replace(/[^\w.@-]/g, "").slice(0, 64);
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    "X-User": user ? `dashboard:${user}` : "dashboard",
  };
  if (process.env.SMA_USER_API_KEY) headers["X-API-Key"] = process.env.SMA_USER_API_KEY;

  try {
    const res = await fetch(url, {
      method: req.method,
      headers,
      body: req.method === "GET" ? undefined : await req.text(),
      cache: "no-store",
    });
    return new NextResponse(await res.text(), {
      status: res.status,
      headers: { "Content-Type": "application/json" },
    });
  } catch {
    return NextResponse.json({ error: "Monitoring API is unreachable" }, { status: 502 });
  }
}

export { proxy as GET, proxy as POST };
