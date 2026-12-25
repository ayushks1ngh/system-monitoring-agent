import { IncidentList } from "@/components/incident-list";
import { Page } from "@/components/page";

export default function IncidentsPage() {
  return (
    <Page title="Incidents" description="Open problems, most severe first. They close by themselves after an hour of quiet.">
      <IncidentList />
    </Page>
  );
}
