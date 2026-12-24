import { createHash, timingSafeEqual } from "node:crypto";
import { NextRequest, NextResponse } from "next/server";
import { basicCredentials } from "@/lib/basic-auth";

const digest = (s: string) => createHash("sha256").update(s).digest();

/** Every page and API call needs DASHBOARD_PASSWORD. Without one, only `next dev` runs open. */
export function proxy(req: NextRequest) {
  const expected = process.env.DASHBOARD_PASSWORD;
  if (!expected) {
    if (process.env.NODE_ENV === "development") return NextResponse.next();
    return new NextResponse("Set DASHBOARD_PASSWORD to use the dashboard", { status: 503 });
  }
  const given = basicCredentials(req.headers.get("authorization"));
  if (given && timingSafeEqual(digest(given.password), digest(expected))) return NextResponse.next();
  return new NextResponse("Login required", {
    status: 401,
    headers: { "WWW-Authenticate": 'Basic realm="System Monitoring Agent", charset="UTF-8"' },
  });
}

export const config = { matcher: ["/((?!healthz$).*)"] };
