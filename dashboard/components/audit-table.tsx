"use client";

import { api } from "@/lib/api";
import { usePoll } from "@/hooks/use-poll";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Badge } from "@/components/ui/badge";
import { ScrollArea } from "@/components/ui/scroll-area";

const loadAudit = () => api.audit(100);

export function AuditTable() {
  const { data, error } = usePoll(loadAudit, 0);
  const entries = data?.entries ?? [];

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-base">Audit Log</CardTitle>
      </CardHeader>
      <CardContent>
        <ScrollArea className="h-[500px]">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Time</TableHead>
                <TableHead>Action</TableHead>
                <TableHead>Target</TableHead>
                <TableHead>By</TableHead>
                <TableHead>Result</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {entries.length === 0 ? (
                <TableRow><TableCell colSpan={5} className="text-muted-foreground">{error || (data ? "No audit entries" : "Loading...")}</TableCell></TableRow>
              ) : (
                entries.map((e, i) => (
                  <TableRow key={i}>
                    <TableCell className="text-xs">{new Date(e.timestamp * 1000).toLocaleString()}</TableCell>
                    <TableCell className="font-mono text-xs">{e.action}</TableCell>
                    <TableCell className="text-xs max-w-[200px] truncate">{e.target}</TableCell>
                    <TableCell className="text-xs">{e.initiated_by}</TableCell>
                    <TableCell>
                      <Badge variant={e.result === "success" ? "default" : e.result === "blocked" ? "destructive" : "secondary"} className="text-xs">
                        {e.result}
                      </Badge>
                    </TableCell>
                  </TableRow>
                ))
              )}
            </TableBody>
          </Table>
        </ScrollArea>
      </CardContent>
    </Card>
  );
}
