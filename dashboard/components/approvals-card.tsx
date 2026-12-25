"use client";

import { useState } from "react";
import { api, type Approval } from "@/lib/api";
import { ago, humanize } from "@/lib/format";
import { usePoll } from "@/hooks/use-poll";
import { Button } from "@/components/ui/button";
import { LoadError } from "@/components/page";

export function ApprovalsCard() {
  const { data, error, refresh } = usePoll(api.approvals, 5000);
  const [confirming, setConfirming] = useState("");
  const [busy, setBusy] = useState("");
  const [message, setMessage] = useState("");

  async function decide(a: Approval, verb: "approve" | "reject") {
    setBusy(a.id);
    try {
      const res = await api.decide(a.id, verb);
      setMessage(res.result || res.error || "Done");
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "Request failed. Try again.");
    }
    setBusy("");
    setConfirming("");
    await refresh();
  }

  return (
    <div className="space-y-3 text-sm">
      <p role="status" className="rounded-lg border bg-card p-3 break-words empty:hidden">{message}</p>
      <LoadError error={error} retry={refresh} />
      {!error && !data && <p className="text-muted-foreground">Loading approvals…</p>}
      {data?.approvals.length === 0 && (
        <p className="rounded-lg border bg-card p-4 text-muted-foreground">
          Nothing is waiting for approval. When the assistant wants to scale, roll back or change limits, the request appears here.
        </p>
      )}
      {data?.approvals.map((a) => (
        <section key={a.id} aria-label={`${humanize(a.action)} ${a.target}`} className="space-y-3 rounded-xl border bg-card p-4">
          <div>
            <h2 className="font-medium">{humanize(a.action)}</h2>
            <p className="break-words">
              <span className="font-mono">{a.target}</span> {a.details}
            </p>
            <p className="text-xs text-muted-foreground">Requested {ago(a.created_at)}. Expires 1 hour after the request.</p>
          </div>
          {confirming === a.id ? (
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium">This changes {a.target} immediately.</span>
              <Button autoFocus disabled={busy === a.id} onClick={() => decide(a, "approve")}>
                {busy === a.id ? "Running…" : `Yes, ${humanize(a.action).toLowerCase()}`}
              </Button>
              <Button variant="outline" disabled={busy === a.id} onClick={() => setConfirming("")}>
                Cancel
              </Button>
            </div>
          ) : (
            <div className="flex gap-2">
              <Button disabled={busy === a.id} onClick={() => setConfirming(a.id)}>
                Approve
              </Button>
              <Button variant="outline" disabled={busy === a.id} onClick={() => decide(a, "reject")}>
                Reject
              </Button>
            </div>
          )}
        </section>
      ))}
    </div>
  );
}
