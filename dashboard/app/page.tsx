import { Overview } from "@/components/overview";
import { Page } from "@/components/page";

export default function OverviewPage() {
  return (
    <Page title="Overview" description="The current state of everything being monitored.">
      <Overview />
    </Page>
  );
}
