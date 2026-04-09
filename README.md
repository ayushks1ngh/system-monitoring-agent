# System Monitoring Agent

AI-native system monitoring agent built on [Strands Agents SDK](https://strandsagents.com/). Predicts, investigates, correlates, and remediates infrastructure issues — conversationally.

## Quick Start

```bash
# Install dependencies
pip install -r requirements.txt

# Interactive chat mode
python main.py chat

# One-shot health check
python main.py health

# Show recent anomalies
python main.py incidents

# Continuous background monitoring
python main.py monitor
```

## Prerequisites

- Python 3.11+
- AWS credentials configured (for Bedrock LLM) or set your preferred Strands model provider
- Optional: Docker running (for container monitoring)
- Optional: kubeconfig configured (for Kubernetes monitoring)

## Configuration

Edit files in `config/`:

- `thresholds.yaml` — alert thresholds for CPU, memory, disk, load
- `approved_actions.yaml` — what the agent can auto-execute vs needs approval
- `collectors.yaml` — enable/disable collectors (system, k8s, docker, logs)
- `services.yaml` — service dependency graph for correlation

## Architecture

```
main.py                      Entry point + CLI
├── agents/
│   ├── prompts.py           System prompts for all agents
│   ├── triage.py            Alert classification + routing
│   ├── diagnostics.py       Root cause analysis
│   └── remediation.py       Auto-healing with safety checks
├── tools/
│   ├── system.py            CPU, memory, disk, network (psutil)
│   ├── docker_tools.py      Container health + stats
│   ├── kubernetes_tools.py  Pod status, events, deployments
│   ├── logs.py              Log search (journald, files, k8s)
│   ├── notifications.py     Slack, webhook notifications
│   └── slack_bot.py         Slack interactive actions (approve/investigate)
├── plugins/
│   ├── safety.py            Destructive command blocking + rate limiting
│   ├── secrets_scanner.py   Redact secrets from outputs
│   └── audit.py             Action audit logging
├── skills/
│   ├── runbook_k8s_pod_crash/  Pod crash loop runbook
│   ├── runbook_high_cpu/       High CPU runbook
│   └── runbook_disk_full/      Disk pressure runbook
├── detector.py              Anomaly detection (threshold + z-score)
├── models.py                Shared data models
├── config_loader.py         YAML config loader
└── config/                  Thresholds, approved actions, collectors, notifications
```

## Commands

| Command | Description |
|---|---|
| `python main.py chat` | Interactive conversation — ask about health, investigate issues, execute fixes |
| `python main.py health` | Quick one-shot health summary |
| `python main.py incidents` | List recent anomaly detections |
| `python main.py monitor` | Continuous monitoring with real-time alerts |
| `python main.py monitor --slack` | Continuous monitoring + Slack notifications |
| `python main.py cluster --id NAME --region URL` | Run as cluster edge agent streaming to region plane |
| `python main.py region --id NAME --port 8080` | Run region plane with interactive chat |
| `python main.py region --headless` | Run region plane API only (no CLI) |

### Multi-Region (Phase 4)

| Command | Description |
|---|---|
| `python main.py global --regions '{"us-east-1":"http://h1:8080"}'` | Run global plane with chat |
| `python main.py global --headless --regions '...'` | Run global plane API only |

## Example Chat

```
> What's the health of this system?

CPU: 42% (healthy)
Memory: 71% (healthy)
Disk: 54% (healthy)
Load: 1.2 / 1.5 / 1.3 (healthy)
No active anomalies.

> Check if any Docker containers are unhealthy

Found 3 running containers:
- nginx: healthy, CPU 2%, Memory 45MB
- postgres: healthy, CPU 8%, Memory 256MB
- redis: healthy, CPU 1%, Memory 32MB

> Search logs for any errors in the last hour

Found 2 matches in /var/log/syslog:
- "Connection refused to upstream service on port 8080"
- "Retry limit exceeded for health check"
```

## Safety

- Destructive commands are blocked (kubectl delete namespace, DROP TABLE, etc.)
- Risky actions require human approval (scale, rollback)
- All actions are rate-limited to prevent storms
- Secrets are redacted from all outputs
- Every action is logged to `audit.log`

## Roadmap

- **Phase 1** (current): Single cluster MVP — CLI, monitoring, investigation, remediation
- **Phase 2**: Slack integration, runbook execution, notifications
- **Phase 3**: Multi-cluster with edge agents + region plane
- **Phase 4**: Multi-region + global plane + web dashboard
- **Phase 5**: RBAC, multi-tenancy, Helm chart, production hardening
# DevOps-
