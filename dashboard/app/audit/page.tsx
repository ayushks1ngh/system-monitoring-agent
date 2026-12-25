import { AuditTable } from "@/components/audit-table";
import { Page } from "@/components/page";

export default function AuditPage() {
  return (
    <Page title="Audit log" description="The latest 500 requests, decisions and actions, newest first.">
      <AuditTable />
    </Page>
  );
}
