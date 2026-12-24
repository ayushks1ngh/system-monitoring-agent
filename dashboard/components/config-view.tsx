"use client";

import { api } from "@/lib/api";
import { usePoll } from "@/hooks/use-poll";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";

export function ConfigView() {
  const { data: config, error } = usePoll(api.config, 0);

  if (error) return <Card><CardContent className="pt-6 text-destructive">{error}</CardContent></Card>;

  if (!config) return <Card><CardContent className="pt-6 text-muted-foreground">Loading config...</CardContent></Card>;

  const thresholdEntries = Object.entries(config.thresholds);

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="flex items-center justify-between text-base">
            Thresholds
            <Badge variant="outline">v{config.version}</Badge>
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-2">
          {thresholdEntries.map(([key, val]) => (
            <div key={key} className="flex justify-between text-sm">
              <span className="font-mono text-muted-foreground">{key}</span>
              <span>{val}</span>
            </div>
          ))}
        </CardContent>
      </Card>
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-base">Approved Actions</CardTitle>
        </CardHeader>
        <CardContent>
          <div className="flex flex-wrap gap-2">
            {config.approved_actions.map((a) => (
              <Badge key={a} variant="secondary">{a}</Badge>
            ))}
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
