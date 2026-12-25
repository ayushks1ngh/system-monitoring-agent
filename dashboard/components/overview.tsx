"use client";

import Link from "next/link";
import { CircleCheck, OctagonAlert, TriangleAlert, Unplug } from "lucide-react";
import { api, type HealthData } from "@/lib/api";
import { plural } from "@/lib/format";
import { usePoll } from "@/hooks/use-poll";
import { cn } from "@/lib/utils";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { IncidentList } from "@/components/incident-list";
import { MetricsCard } from "@/components/metrics-card";
import { LoadError } from "@/components/page";
import { Status } from "@/components/status";

function summary(h: HealthData) {
  const open = h.active_incidents ?? 0;
  const critical = h.critical_incidents ?? 0;
  const down = (h.clusters_total ?? 0) - (h.clusters_healthy ?? 0);
  const clusters = down ? ` ${plural(down, "cluster")} not healthy.` : "";
  if (critical)
    return { icon: OctagonAlert, tone: "border-destructive/50 text-destructive", title: `${plural(critical, "critical incident")} open`, text: `${plural(open, "incident")} open in total.${clusters}` };
  if (open || down)
    return { icon: TriangleAlert, tone: "border-warning/50 text-warning", title: "Needs attention", text: `${plural(open, "incident")} open.${clusters}` };
  if (h.clusters_total === 0)
    return { icon: Unplug, tone: "text-muted-foreground", title: "No clusters connected", text: "Start a cluster agent with this region's URL to begin monitoring." };
  return { icon: CircleCheck, tone: "border-success/50 text-success", title: "All systems healthy", text: "No open incidents, and every cluster is reporting." };
}

function Stat({ label, value, href }: { label: string; value: string | number; href: string }) {
  return (
    <Link href={href} className="rounded-xl border bg-card p-4 outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring">
      <div className="text-sm text-muted-foreground">{label}</div>
      <div className="mt-1 text-2xl font-semibold tabular-nums">{value}</div>
    </Link>
  );
}

export function Overview() {
  const health = usePoll(api.health);
  const approvals = usePoll(api.approvals);
  const clusters = usePoll(api.clusters);
  const h = health.data;
  const banner = h && summary(h);
  const rows = Object.entries(clusters.data?.clusters ?? {});

  return (
    <>
      <LoadError error={health.error} retry={health.refresh} />
      {banner && (
        <section aria-label="Overall status" className={cn("flex items-start gap-3 rounded-xl border bg-card p-4", banner.tone)}>
          <banner.icon className="mt-0.5 size-5 shrink-0" aria-hidden />
          <div>
            <h2 className="font-semibold">{banner.title}</h2>
            <p className="text-sm text-muted-foreground">{banner.text}</p>
          </div>
        </section>
      )}
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Stat label="Open incidents" value={h?.active_incidents ?? "–"} href="/incidents" />
        <Stat label="Waiting for approval" value={approvals.data?.approvals.length ?? "–"} href="/approvals" />
        <Stat label="Healthy clusters" value={h?.clusters_total === undefined ? "–" : `${h.clusters_healthy} of ${h.clusters_total}`} href="#clusters" />
        <Stat label="AI assistant" value={h?.ai_enabled === undefined ? "–" : h.ai_enabled ? "On" : "Off"} href="/chat" />
      </div>
      <div className="grid items-start gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>
              <h2>Open incidents</h2>
            </CardTitle>
          </CardHeader>
          <CardContent>
            <IncidentList limit={5} />
          </CardContent>
        </Card>
        <div className="space-y-4">
          <MetricsCard />
          <Card id="clusters">
            <CardHeader>
              <CardTitle>
                <h2>Clusters</h2>
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-3 text-sm">
              {rows.length === 0 && (
                <p className="text-muted-foreground">{clusters.error || (clusters.data ? "No clusters connected yet." : "Loading…")}</p>
              )}
              {rows.map(([id, c]) => (
                <div key={id} className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="break-words">{id}</div>
                    <div className="text-xs text-muted-foreground">
                      Seen {c.last_seen_seconds_ago} s ago{c.pending_events > 0 && `, ${plural(c.pending_events, "event")} queued`}
                    </div>
                  </div>
                  <Status value={c.status} />
                </div>
              ))}
            </CardContent>
          </Card>
        </div>
      </div>
    </>
  );
}
