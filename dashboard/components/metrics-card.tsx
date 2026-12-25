"use client";

import { api } from "@/lib/api";
import { usePoll } from "@/hooks/use-poll";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";

function Meter({ label, percent, detail }: { label: string; percent: number; detail?: string }) {
  return (
    <div className="space-y-1.5">
      <div className="flex flex-wrap justify-between gap-x-3">
        <span>{label}</span>
        <span className="tabular-nums">
          {detail && <span className="mr-2 text-xs text-muted-foreground">{detail}</span>}
          {percent.toFixed(0)}%
        </span>
      </div>
      <Progress value={percent} aria-label={label} className="h-1.5" />
    </div>
  );
}

const gb = (used: number, total: number) => `${used.toFixed(1)} of ${total.toFixed(1)} GB`;

export function MetricsCard() {
  const { data, error } = usePoll(api.systemMetrics, 5000);
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          <h2>Region server</h2>
        </CardTitle>
        <p className="text-xs break-words text-muted-foreground">{data?.node ?? "The machine running the region plane"}</p>
      </CardHeader>
      <CardContent className="space-y-4 text-sm">
        {!data && <p className="text-muted-foreground">{error || "Loading…"}</p>}
        {data && (
          <>
            <Meter label="CPU" percent={data.cpu_percent} />
            <Meter label="Memory" percent={data.memory.percent} detail={gb(data.memory.used_gb, data.memory.total_gb)} />
            <Meter label="Disk" percent={data.disk.percent} detail={gb(data.disk.used_gb, data.disk.total_gb)} />
            <div className="flex flex-wrap justify-between gap-x-3">
              <span>Load (1, 5, 15 min)</span>
              <span className="tabular-nums">{(["1m", "5m", "15m"] as const).map((k) => data.load_avg[k].toFixed(2)).join(" / ")}</span>
            </div>
          </>
        )}
      </CardContent>
    </Card>
  );
}
