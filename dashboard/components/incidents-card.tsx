"use client";

import { api } from "@/lib/api";
import { usePoll } from "@/hooks/use-poll";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { ScrollArea } from "@/components/ui/scroll-area";

export function IncidentsCard() {
  const { data, error } = usePoll(api.incidents);
  const incidents = data?.incidents || data?.global_incidents || [];

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-base">Active Incidents</CardTitle>
      </CardHeader>
      <CardContent>
        <ScrollArea className="h-[300px]">
          {incidents.length === 0 ? (
            <p className="text-sm text-muted-foreground">{error || (data ? "No active incidents" : "Loading...")}</p>
          ) : (
            <div className="space-y-3">
              {incidents.map((inc, i) => (
                <div key={inc.id ?? i} className="flex items-start gap-2 text-sm">
                  <Badge
                    variant={inc.severity === "critical" ? "destructive" : inc.severity === "warning" ? "secondary" : "default"}
                    className="mt-0.5 shrink-0"
                  >
                    {inc.severity}
                  </Badge>
                  <div>
                    <span>{inc.summary}</span>
                    {inc.analysis && (
                      <details className="mt-1 text-muted-foreground">
                        <summary className="cursor-pointer">AI analysis</summary>
                        <p className="whitespace-pre-wrap">{inc.analysis}</p>
                      </details>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </ScrollArea>
      </CardContent>
    </Card>
  );
}
