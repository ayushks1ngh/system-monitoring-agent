import { ConfigView } from "@/components/config-view";

export default function ConfigPage() {
  return (
    <div className="p-6 space-y-6">
      <h1 className="text-xl font-semibold">Configuration</h1>
      <ConfigView />
    </div>
  );
}
