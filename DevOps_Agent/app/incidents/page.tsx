import { IncidentsCard } from "@/components/incidents-card";

export default function IncidentsPage() {
  return (
    <div className="p-6 space-y-6">
      <h1 className="text-xl font-semibold">Incidents</h1>
      <IncidentsCard />
    </div>
  );
}
