# Architecture decisions

**2026-12-24.** This records what is built. Where it differs from `architecture.md`, `ard.md`, `prd.md` in `design/` or
the design docs, this file wins.

```
 node agents (DaemonSet)          region plane (1 per region)            global plane
 psutil + pods on this node  -->  correlate, store, alert, AI triage <-- polls every 30s, correlates
 thresholds, z-score, trend HTTP  approvals, remediation            HTTP across regions, pushes config
 SQLite queue when offline        SQLite on a volume                     in memory
                                        ^
                                        | server-side proxy holds the API key
                                   dashboard (Next.js)
```

| Decision | Instead of | Why | Revisit when |
|---|---|---|---|
| HTTP + JSON between tiers | gRPC, NATS JetStream | Agents send small batches every 10s and already queue offline; brokers and codegen add operations work without a benefit at this size. `design/sma.proto` is unused. | Events arrive faster than one region process can take them |
| SQLite, one replica per plane | PostgreSQL, 2+ replicas | Live state is in one process, so two replicas would disagree. A restart reloads incidents and agents queue meanwhile. | A region restart (seconds) is an unacceptable gap |
| No LLM on the detection path | LLM classifies every event | Detect, correlate, store and alert keep working when the model is slow, down or not configured. | - |
| Approval queue outside the agent | Strands `interrupt()` | Approvals can come from dashboard, CLI or Slack, and the model has no tool to approve itself. Pending ones expire after 1 hour or on restart. | - |
| Agents watch only their own node | One central watcher | API load stays flat as clusters grow; one failed node does not blind the rest. | - |
| Kubernetes write access off by default | Cluster-wide delete/patch | `remediation.namespaces` grants it one namespace at a time. | - |
| Two shared API keys and one dashboard password | Per-user login | Enough for one team. | Several teams share a deployment: add OIDC, then enforce `rbac.yaml` and `teams.yaml` from it |

## Not met from the PRD

- "No single point of failure": each region and global plane is one replica (see above).
- Per-user RBAC and tenancy over the API: the modules exist but callers are not individually authenticated.
- Continuous log watching: logs are searched on demand.
