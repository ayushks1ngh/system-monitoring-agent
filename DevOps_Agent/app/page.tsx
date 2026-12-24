import { HealthCard } from "@/components/health-card";
import { MetricsCard } from "@/components/metrics-card";
import { ClustersCard } from "@/components/clusters-card";
import { IncidentsCard } from "@/components/incidents-card";

export default function DashboardPage() {
  return (
    <div className="p-6 space-y-6">
      <h1 className="text-xl font-semibold">Dashboard</h1>
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
        <MetricsCard />
        <HealthCard />
        <ClustersCard />
        <IncidentsCard />
      </div>
    </div>
  );
}
