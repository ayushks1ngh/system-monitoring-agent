import { ApprovalsCard } from "@/components/approvals-card";
import { Page } from "@/components/page";

export default function ApprovalsPage() {
  return (
    <Page title="Approvals" description="Changes the assistant has asked to make. Nothing runs until you approve it.">
      <ApprovalsCard />
    </Page>
  );
}
