"use client";

import { api } from "@/lib/api";
import { usePoll } from "@/hooks/use-poll";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";

function statusColor(s: string) {
  if (s === "healthy") return "default" as const;
  if (s === "degraded") return "secondary" as const;
  return "destructive" as const;
}

export function HealthCard() {
  const { data, error } = usePoll(api.health);

  if (error) return <Card><CardContent className="pt-6 text-destructive">{error}</CardContent></Card>;
  if (!data) return <Card><CardContent className="pt-6 text-muted-foreground">Loading...</CardContent></Card>;

  const status = data.region_status || data.global_status || "unknown";

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center justify-between text-base">
          System Health
          <Badge variant={statusColor(status)}>{status.toUpperCase()}</Badge>
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-2 text-sm">
        <div className="flex justify-between"><span className="text-muted-foreground">Clusters</span><span>{data.clusters_total}</span></div>
        <div className="flex justify-between"><span className="text-muted-foreground">Healthy</span><span className="text-green-500">{data.clusters_healthy}</span></div>
        <div className="flex justify-between"><span className="text-muted-foreground">Incidents</span><span className={data.active_incidents > 0 ? "text-red-500" : ""}>{data.active_incidents}</span></div>
      </CardContent>
    </Card>
  );
}
