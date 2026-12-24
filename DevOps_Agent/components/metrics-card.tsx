"use client";

import { api } from "@/lib/api";
import { usePoll } from "@/hooks/use-poll";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";

function color(pct: number) {
  if (pct >= 90) return "text-red-500";
  if (pct >= 75) return "text-yellow-500";
  return "text-green-500";
}

function Bar({ label, pct, detail }: { label: string; pct: number; detail: string }) {
  return (
    <div className="space-y-1">
      <div className="flex justify-between text-sm">
        <span className="text-muted-foreground">{label}</span>
        <span className={color(pct)}>{pct.toFixed(1)}% <span className="text-xs text-muted-foreground">{detail}</span></span>
      </div>
      <Progress value={pct} className="h-2" />
    </div>
  );
}

export function MetricsCard() {
  const { data, error } = usePoll(api.systemMetrics, 5000);

  if (error) return <Card><CardContent className="pt-6 text-destructive">{error}</CardContent></Card>;

  if (!data) return <Card><CardContent className="pt-6 text-muted-foreground">Loading metrics...</CardContent></Card>;

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-base">Node: {data.node}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <Bar label="CPU" pct={data.cpu_percent} detail="" />
        <Bar label="Memory" pct={data.memory.percent} detail={`${data.memory.used_gb}/${data.memory.total_gb} GB`} />
        <Bar label="Disk" pct={data.disk.percent} detail={`${data.disk.used_gb}/${data.disk.total_gb} GB`} />
        <div className="flex justify-between text-sm">
          <span className="text-muted-foreground">Load Avg</span>
          <span>{data.load_avg["1m"].toFixed(2)} / {data.load_avg["5m"].toFixed(2)} / {data.load_avg["15m"].toFixed(2)}</span>
        </div>
      </CardContent>
    </Card>
  );
}
