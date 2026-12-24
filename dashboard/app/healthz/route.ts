// For container health checks; the only path that needs no login.
export const dynamic = "force-dynamic";

export const GET = () => Response.json({ status: "ok" });
