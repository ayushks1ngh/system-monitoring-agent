import { ConfigView } from "@/components/config-view";
import { Page } from "@/components/page";

export default function ConfigPage() {
  return (
    <Page title="Configuration" description="Settings this region is using now. Change them in backend/config or from the global plane.">
      <ConfigView />
    </Page>
  );
}
