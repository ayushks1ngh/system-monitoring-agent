async function fetchAPI<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...init?.headers },
  });
  const body = await res.json().catch(() => null);
  if (!res.ok) throw new Error(body?.error || `API ${res.status}: ${res.statusText}`);
  return body;
}

// --- Types ---

export type ClusterInfo = {
  status: string;
  pending_events: number;
  last_seen_seconds_ago: number;
};

export type HealthData = {
  region_status?: string;
  global_status?: string;
  clusters_total?: number;
  clusters_healthy?: number;
  active_incidents?: number;
  critical_incidents?: number;
  ai_enabled?: boolean;
};

export type IncidentEvent = {
  severity: string;
  summary: string;
  timestamp: number;
  cluster: string;
  node: string;
  pod: string;
};

export type Incident = {
  id?: string;
  summary: string;
  severity: string;
  related_count?: number;
  probable_root?: string;
  analysis?: string;
  service?: string;
  namespace?: string;
  timestamp?: number;
  last_seen?: number;
  clusters?: string[];
  regions?: string[];
  events?: IncidentEvent[];
};

export type SystemMetrics = {
  node: string;
  cpu_percent: number;
  memory: { percent: number; used_gb: number; total_gb: number; available_gb: number };
  disk: { percent: number; used_gb: number; total_gb: number; free_gb: number };
  network: { bytes_sent_mb: number; bytes_recv_mb: number };
  load_avg: { "1m": number; "5m": number; "15m": number };
};

export type AuditEntry = {
  timestamp: number;
  action: string;
  target: string;
  initiated_by: string;
  result: string;
  details: string;
};

export type ConfigData = {
  version: number;
  thresholds: Record<string, number>;
  approved_actions: string[];
};

export type Approval = { id: string; action: string; target: string; details: string; created_at: number };

// --- API (proxied by app/api/v1/[...path]/route.ts) ---

export const api = {
  health: () => fetchAPI<HealthData>("/api/v1/health"),
  clusters: () => fetchAPI<{ clusters: Record<string, ClusterInfo> }>("/api/v1/clusters"),
  incidents: () => fetchAPI<{ incidents?: Incident[]; global_incidents?: Incident[] }>("/api/v1/incidents"),
  systemMetrics: () => fetchAPI<SystemMetrics>("/api/v1/system/metrics"),
  audit: (limit = 50) => fetchAPI<{ entries: AuditEntry[] }>(`/api/v1/audit?limit=${limit}`),
  config: () => fetchAPI<ConfigData>("/api/v1/config"),
  approvals: () => fetchAPI<{ approvals: Approval[] }>("/api/v1/approvals"),
  closeIncident: (id: string) =>
    fetchAPI<{ result?: string }>(`/api/v1/incidents/${encodeURIComponent(id)}/close`, { method: "POST", body: "{}" }),
  decide: (id: string, verb: "approve" | "reject") =>
    fetchAPI<{ result?: string; error?: string }>(`/api/v1/approvals/${encodeURIComponent(id)}/${verb}`, {
      method: "POST",
      body: "{}",
    }),
  chat: (query: string) =>
    fetchAPI<{ response?: string; error?: string }>("/api/v1/chat", {
      method: "POST",
      body: JSON.stringify({ query }),
    }),
};
