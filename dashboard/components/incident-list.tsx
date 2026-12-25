"use client";

import { useState } from "react";
import Link from "next/link";
import { ChevronRight } from "lucide-react";
import { api, type Incident } from "@/lib/api";
import { ago, plural } from "@/lib/format";
import { usePoll } from "@/hooks/use-poll";
import { Button } from "@/components/ui/button";
import { Markdown } from "@/components/markdown";
import { LoadError } from "@/components/page";
import { Status } from "@/components/status";

const RANK: Record<string, number> = { critical: 0, warning: 1 };
const order = (a: Incident, b: Incident) =>
  (RANK[a.severity] ?? 2) - (RANK[b.severity] ?? 2) || (b.timestamp ?? 0) - (a.timestamp ?? 0);

function Details({ incident, onClose }: { incident: Incident; onClose: (id: string) => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const { id, analysis, events = [], probable_root: root } = incident;
  return (
    <div className="space-y-4 border-t p-3 text-sm">
      {root && events.length > 1 && (
        <p>
          <span className="font-medium">Probable cause:</span> {root}
        </p>
      )}
      {analysis && (
        <section className="space-y-1">
          <h3 className="font-medium">AI analysis</h3>
          <Markdown>{analysis}</Markdown>
        </section>
      )}
      {events.length > 0 && (
        <section className="space-y-2">
          <h3 className="font-medium">{plural(events.length, "event")}</h3>
          <ul className="space-y-2">
            {events.map((e, i) => (
              <li key={i} className="flex flex-col gap-x-3 sm:flex-row sm:items-start">
                <Status value={e.severity} className="w-24" />
                <div className="min-w-0">
                  <div className="break-words">{e.summary}</div>
                  <div className="text-xs break-words text-muted-foreground">
                    {[e.cluster, e.pod || e.node, new Date(e.timestamp * 1000).toLocaleString()].filter(Boolean).join(" · ")}
                  </div>
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Button asChild size="sm" variant="outline">
          <Link href={`/chat?ask=${encodeURIComponent(`Investigate this incident: ${incident.summary}`)}`}>Ask the assistant</Link>
        </Button>
        {id && events.length > 0 && (
          <>
            <Button
              size="sm"
              variant="outline"
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                await onClose(id);
                setBusy(false);
              }}
            >
              {busy ? "Closing…" : "Close incident"}
            </Button>
            <span className="text-xs text-muted-foreground">A new incident opens if the problem continues.</span>
          </>
        )}
      </div>
    </div>
  );
}

export function IncidentList({ limit }: { limit?: number }) {
  const { data, error, refresh } = usePoll(api.incidents);
  const [message, setMessage] = useState("");
  const all = [...(data?.incidents ?? data?.global_incidents ?? [])].sort(order);
  const shown = limit ? all.slice(0, limit) : all;

  async function close(id: string) {
    try {
      setMessage((await api.closeIncident(id)).result ?? "Incident closed.");
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "Could not close the incident. Try again.");
    }
    await refresh();
  }

  return (
    <div className="space-y-3">
      <p role="status" className="text-sm empty:hidden">{message}</p>
      <LoadError error={error} retry={refresh} />
      {!data && !error && <p className="text-sm text-muted-foreground">Loading incidents…</p>}
      {data && all.length === 0 && (
        <p className="text-sm text-muted-foreground">No open incidents. New problems appear here as soon as they are detected.</p>
      )}
      {shown.map((inc, i) => (
        <details key={inc.id ?? i} className="group rounded-lg border">
          <summary className="flex cursor-pointer list-none items-start gap-2 rounded-lg p-3 text-sm outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring [&::-webkit-details-marker]:hidden">
            <ChevronRight className="mt-0.5 size-4 shrink-0 text-muted-foreground group-open:rotate-90" aria-hidden />
            <div className="flex min-w-0 flex-1 flex-col gap-1 sm:flex-row sm:items-start sm:gap-3">
              <Status value={inc.severity} className="w-24" />
              <div className="min-w-0">
                <div className="break-words">{inc.summary}</div>
                <div className="text-xs break-words text-muted-foreground">
                  {[
                    (inc.clusters ?? inc.regions)?.join(", "),
                    inc.timestamp && `Started ${ago(inc.timestamp)}`,
                    inc.last_seen && `last seen ${ago(inc.last_seen)}`,
                    inc.analysis && "AI analysis ready",
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </div>
              </div>
            </div>
          </summary>
          <Details incident={inc} onClose={close} />
        </details>
      ))}
      {all.length > shown.length && (
        <Link href="/incidents" className="inline-block text-sm font-medium text-primary underline underline-offset-4">
          View all {all.length} incidents
        </Link>
      )}
    </div>
  );
}
