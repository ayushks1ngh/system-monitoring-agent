"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { usePoll } from "@/hooks/use-poll";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export function ApprovalsCard() {
  const { data, error, refresh } = usePoll(api.approvals, 5000);
  const [busy, setBusy] = useState("");
  const [message, setMessage] = useState("");

  async function decide(id: string, verb: "approve" | "reject") {
    setBusy(id);
    try {
      const res = await api.decide(id, verb);
      setMessage(res.result || res.error || "Done");
    } catch (e: unknown) {
      setMessage(e instanceof Error ? e.message : "Request failed");
    }
    setBusy("");
    refresh();
  }

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-base">Pending approvals</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        {message && <p role="status">{message}</p>}
        {error && <p className="text-destructive">{error}</p>}
        {!error && !data && <p className="text-muted-foreground">Loading...</p>}
        {data?.approvals.length === 0 && <p className="text-muted-foreground">Nothing is waiting for approval</p>}
        {data?.approvals.map((a) => (
          <div key={a.id} className="flex items-center justify-between gap-4 rounded-md border p-3">
            <div>
              <div className="font-mono">{a.action}</div>
              <div className="text-muted-foreground">
                {a.target} · {a.details}
              </div>
            </div>
            <div className="flex gap-2">
              <Button size="sm" disabled={busy === a.id} onClick={() => decide(a.id, "approve")}>
                Approve
              </Button>
              <Button size="sm" variant="outline" disabled={busy === a.id} onClick={() => decide(a.id, "reject")}>
                Reject
              </Button>
            </div>
          </div>
        ))}
      </CardContent>
    </Card>
  );
}
