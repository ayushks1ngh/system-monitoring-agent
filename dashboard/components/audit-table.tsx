"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { humanize } from "@/lib/format";
import { usePoll } from "@/hooks/use-poll";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { LoadError } from "@/components/page";
import { Status } from "@/components/status";

const loadAudit = () => api.audit(500);

export function AuditTable() {
  const { data, error, refresh } = usePoll(loadAudit, 15000);
  const [filter, setFilter] = useState("");
  const words = filter.toLowerCase().split(/\s+/).filter(Boolean);
  const rows = [...(data?.entries ?? [])].reverse().filter((e) => {
    const text = `${e.action} ${humanize(e.action)} ${e.target} ${e.initiated_by} ${e.result} ${e.details}`.toLowerCase();
    return words.every((w) => text.includes(w));
  });

  return (
    <div className="space-y-4">
      <LoadError error={error} retry={refresh} />
      <label className="block max-w-sm space-y-1 text-sm">
        <span>Search</span>
        <Input type="search" value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Action, target, person or result" />
      </label>
      <div className="rounded-xl border bg-card">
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
            {rows.length === 0 && (
              <TableRow>
                <TableCell colSpan={5} className="whitespace-normal text-muted-foreground">
                  {!data ? "Loading…" : filter ? "No entries match your search." : "No actions recorded yet."}
                </TableCell>
              </TableRow>
            )}
            {rows.map((e, i) => (
              <TableRow key={`${e.timestamp}-${i}`} className="align-top">
                <TableCell className="tabular-nums">{new Date(e.timestamp * 1000).toLocaleString()}</TableCell>
                <TableCell>{humanize(e.action)}</TableCell>
                <TableCell className="min-w-48 break-words whitespace-normal">
                  {e.target}
                  {e.details && <div className="text-xs text-muted-foreground">{e.details}</div>}
                </TableCell>
                <TableCell>{e.initiated_by}</TableCell>
                <TableCell>
                  <Status value={e.result} />
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </div>
  );
}
