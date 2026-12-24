import { AuditTable } from "@/components/audit-table";

export default function AuditPage() {
  return (
    <div className="p-6 space-y-6">
      <h1 className="text-xl font-semibold">Audit Log</h1>
      <AuditTable />
    </div>
  );
}
