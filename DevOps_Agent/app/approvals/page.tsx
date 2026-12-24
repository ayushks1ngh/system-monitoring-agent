import { ApprovalsCard } from "@/components/approvals-card";

export default function ApprovalsPage() {
  return (
    <div className="p-6 space-y-6">
      <h1 className="text-xl font-semibold">Approvals</h1>
      <ApprovalsCard />
    </div>
  );
}
