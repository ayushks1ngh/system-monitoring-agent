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

## Run the full stack

Cluster agent → region plane → global plane, plus the web dashboard:

```bash
cp .env.example .env      # set SMA_USER_API_KEY, SMA_CLUSTER_API_KEY and DASHBOARD_PASSWORD (openssl rand -hex 32)
docker compose up --build
```

| Service | URL |
|---|---|
| Dashboard | http://localhost:3000 |
| Region API | http://localhost:8080 |
| Global API | http://localhost:9090 |

The dashboard asks for a login: any user name (it goes in the audit log) with `DASHBOARD_PASSWORD`.

Everything except chat and AI triage works without model credentials. For those, set `MODEL_PROVIDER`
(`bedrock`, `openai` or `anthropic`), `MODEL_ID` and that provider's credentials in `.env`. If the model
is unreachable, the region plane keeps retrying and turns AI on when it answers. `./start.sh` runs just the
region plane and dashboard from source (run `npm ci` in `DevOps_Agent/` first).

## Deploy to Kubernetes

The charts use images from `ghcr.io/ayushks1ngh`, published by `.github/workflows/release.yml`
when a `v*` tag is pushed (`v1.0.0` matches the charts' default). Make the packages public or add a
pull secret to the namespace.

```bash
kubectl create namespace sma
kubectl -n sma create secret generic sma-auth \
  --from-literal=user-api-key="$(openssl rand -hex 32)" \
  --from-literal=cluster-api-key="$(openssl rand -hex 32)" \
  --from-literal=dashboard-password="$(openssl rand -hex 32)"

helm install region-plane  helm/region-plane  -n sma
helm install cluster-agent helm/cluster-agent -n sma --set clusterId=prod
helm install dashboard     helm/dashboard     -n sma
helm install global-plane  helm/global-plane  -n sma \
  --set regions.local=http://region-plane.sma.svc:8080
```

- Region and global planes run as a single replica: their live state is in one process. The region
  plane keeps incidents, audit log and pushed config on a volume.
- The agent is read-only in Kubernetes unless you list namespaces in `remediation.namespaces`.
- The dashboard has one shared password, sent as HTTP Basic auth. Put a TLS ingress in front before
  exposing it, and use TLS for any region reached across networks.
- For AI features, put the model settings in a secret and name it in `extraEnvFromSecret`.

## Test

```bash
python -m evals.test_agent && python -m evals.test_integration && \
  python -m evals.test_distributed && python -m evals.test_model   # needs no model credentials
./scripts/smoke.sh        # builds and checks the whole compose stack, then removes it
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
- Risky actions (scale, rollback) wait for a human: dashboard "Approvals" page, `/approve ID` in the
  CLI, or Slack buttons (set `SLACK_SIGNING_SECRET` and point Slack interactivity at `/slack/actions` on the region plane). The agent cannot approve its own requests
- Without API keys the servers listen on 127.0.0.1 only
- On low disk space the cluster agent deletes files in `/tmp` (or `SMA_TMP_DIR`) untouched for 24 hours.
  Remove `clear_tmp_files` from `config/approved_actions.yaml` to turn that off
- All actions are rate-limited to prevent storms
- Secrets are redacted from all outputs
- New incidents alert Slack (`SLACK_WEBHOOK_URL` or bot token) or any webhook (`SMA_WEBHOOK_URL`), with or without a model
- The model can request risky actions but not run them, and its raw output is never logged
- Every action is logged to `audit.log` (in `SMA_DATA_DIR` if set)

## Known limits

- Log search, Prometheus, CloudWatch and X-Ray are queried on demand by the agents, not watched continuously.
- Region and global planes cannot run more than one replica.
- API access uses shared keys, so user names in the audit log are as claimed by the caller.
