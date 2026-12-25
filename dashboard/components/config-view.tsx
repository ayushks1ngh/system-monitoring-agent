"use client";

import { api } from "@/lib/api";
import { humanize } from "@/lib/format";
import { usePoll } from "@/hooks/use-poll";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { LoadError } from "@/components/page";

const NAMES: Record<string, string> = {
  cpu_percent: "CPU",
  memory_percent: "Memory",
  disk_percent: "Disk",
  load_per_core: "Load per CPU core",
  pod_restart_count: "Pod restarts in an hour",
};

export function ConfigView() {
  const { data, error, refresh } = usePoll(api.config, 0);
  const thresholds = data?.thresholds ?? {};
  const metrics = [...new Set(Object.keys(thresholds).map((k) => k.slice(0, k.lastIndexOf("."))))];
  const level = (metric: string, name: string) => {
    const v = thresholds[`${metric}.${name}`];
    return v === undefined ? "–" : metric.endsWith("_percent") ? `${v}%` : v;
  };

  if (!data) return error ? <LoadError error={error} retry={refresh} /> : <p className="text-sm text-muted-foreground">Loading configuration…</p>;
  return (
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <Card>
        <CardHeader>
          <CardTitle>
            <h2>Alert thresholds</h2>
          </CardTitle>
          <p className="text-sm text-muted-foreground">An incident opens when a value reaches a level. Version {data.version}.</p>
        </CardHeader>
        <CardContent>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Metric</TableHead>
                <TableHead className="text-right">Warning</TableHead>
                <TableHead className="text-right">Critical</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {metrics.map((m) => (
                <TableRow key={m}>
                  <TableCell className="whitespace-normal">{NAMES[m] ?? humanize(m)}</TableCell>
                  <TableCell className="text-right tabular-nums">{level(m, "warning")}</TableCell>
                  <TableCell className="text-right tabular-nums">{level(m, "critical")}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>
            <h2>Automatic actions</h2>
          </CardTitle>
          <p className="text-sm text-muted-foreground">These run without asking. Every other change waits for approval.</p>
        </CardHeader>
        <CardContent>
          {data.approved_actions.length === 0 ? (
            <p className="text-sm text-muted-foreground">None. Every change waits for approval.</p>
          ) : (
            <ul className="list-disc space-y-1 pl-5 text-sm">
              {data.approved_actions.map((a) => (
                <li key={a}>{humanize(a)}</li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
