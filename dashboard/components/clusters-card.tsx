"use client";

import { api } from "@/lib/api";
import { usePoll } from "@/hooks/use-poll";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";

export function ClustersCard() {
  const { data, error } = usePoll(api.clusters);

  const entries = Object.entries(data?.clusters ?? {});

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-base">Clusters</CardTitle>
      </CardHeader>
      <CardContent>
        {entries.length === 0 ? (
          <p className="text-sm text-muted-foreground">{error || (data ? "No clusters connected" : "Loading...")}</p>
        ) : (
          <div className="flex flex-wrap gap-2">
            {entries.map(([id, c]) => (
              <Badge
                key={id}
                variant={c.status === "healthy" ? "default" : c.status === "degraded" ? "secondary" : "destructive"}
              >
                {id}: {c.status}
              </Badge>
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
