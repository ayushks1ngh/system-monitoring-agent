# System Monitoring Agent

[![CI](https://github.com/ayushks1ngh/system-monitoring-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/ayushks1ngh/system-monitoring-agent/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)

An AI agent that detects infrastructure problems, investigates the cause, and proposes fixes that a human approves. It monitors hosts, Docker containers and Kubernetes clusters, and is built on the [Strands Agents SDK](https://strandsagents.com/).

![Overview page showing one critical incident, a pending approval and two healthy clusters](docs/images/dashboard.png)

## Features

- **Detection:** fixed thresholds, statistical outliers and trend forecasts for CPU, memory, disk and load, plus crash loops, image pull errors, OOM kills and unhealthy containers.
- **AI investigation:** new incidents are triaged automatically, and you can ask questions in chat. The agent can query logs, Kubernetes, Docker, Prometheus, CloudWatch and X-Ray.
- **Controlled remediation:** scaling, rollbacks and resource limit changes wait for human approval. Destructive operations are blocked.
- **Multi-cluster:** cluster agents report to a region plane, and a global plane combines regions.
- **Dashboard:** open incidents with their full event history, approvals, chat and a searchable audit log, on desktop or phone.
- **Alerts:** Slack or any webhook, with or without an AI model.
- **Works without a model:** only chat and AI investigation need model credentials.

## Architecture

```mermaid
flowchart LR
    A1[Cluster agent] -->|events, heartbeats| R[Region plane]
    A2[Cluster agent] -->|events, heartbeats| R
    G[Global plane] <-->|status, config| R
    D[Web dashboard] --> R
    R --> M[AI model]
    R --> N[Slack / webhook]
```

| Component | Role | Source |
|---|---|---|
| Cluster agent | Runs on each node, collects metrics, detects anomalies | `backend/cluster/` |
| Region plane | Correlates events into incidents, runs AI triage, holds approvals and the audit log | `backend/region/` |
| Global plane | Combines regions and pushes configuration to them | `backend/global_plane/` |
| Dashboard | Next.js interface for incidents, chat, approvals and audit | `dashboard/` |

The HTTP API is described in [`docs/openapi.yaml`](docs/openapi.yaml), and design decisions in [`docs/decisions.md`](docs/decisions.md).

## Quick start

Requires Docker with Compose.

```bash
git clone https://github.com/ayushks1ngh/system-monitoring-agent.git
cd system-monitoring-agent
cp .env.example .env
```

Set `SMA_USER_API_KEY`, `SMA_CLUSTER_API_KEY` and `DASHBOARD_PASSWORD` in `.env`, generating each with `openssl rand -hex 32`. Then start the stack:

```bash
docker compose up --build
```

Compose starts the dashboard on port 3000, the region API on 8080 and the global API on 9090. They are reachable only from the machine running them.

Open the dashboard and log in with any user name and your `DASHBOARD_PASSWORD`. The user name is recorded in the audit log.

### Enable AI features

Set `MODEL_PROVIDER`, `MODEL_ID` and the provider's credentials in `.env`:

| Provider | Credentials |
|---|---|
| `bedrock` | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_REGION` |
| `openai` | `OPENAI_API_KEY` |
| `anthropic` | `ANTHROPIC_API_KEY` |

If the model is unreachable, the region plane keeps retrying and enables AI features once it responds.

## Command line

The agent also runs on a single machine without Docker. Requires Python 3.11+.

```bash
cd backend
pip install -r requirements.txt
python main.py health
```

| Command | Description |
|---|---|
| `python main.py health` | Print a one-time health summary |
| `python main.py incidents` | Check for anomalies now |
| `python main.py monitor [--slack]` | Monitor continuously, optionally alerting Slack |
| `python main.py chat` | Chat with the agent (needs a model) |
| `python main.py cluster --id NAME --region URL` | Run a cluster agent |
| `python main.py region --id NAME --port 8080 [--headless]` | Run a region plane |
| `python main.py global --regions '{"NAME":"URL"}' [--headless]` | Run a global plane |

`--headless` runs the API without the interactive prompt.

## Kubernetes

The Helm charts use images published to `ghcr.io/ayushks1ngh` when a `v*` tag is pushed. The charts default to version `1.1.0`. If the packages are private, add a pull secret to the namespace.

```bash
kubectl create namespace sma
kubectl -n sma create secret generic sma-auth \
  --from-literal=user-api-key="$(openssl rand -hex 32)" \
  --from-literal=cluster-api-key="$(openssl rand -hex 32)" \
  --from-literal=dashboard-password="$(openssl rand -hex 32)"

helm install region-plane  deploy/helm/region-plane  -n sma
helm install cluster-agent deploy/helm/cluster-agent -n sma --set clusterId=prod
helm install dashboard     deploy/helm/dashboard     -n sma
helm install global-plane  deploy/helm/global-plane  -n sma \
  --set regions.local=http://region-plane.sma.svc:8080
```

- **Remediation** is off by default. List the namespaces the agent may change in `remediation.namespaces` on the region plane.
- **AI features** need the model settings in a secret, named in `extraEnvFromSecret`.
- **TLS** is not included. Put a TLS ingress in front of the dashboard, and use TLS between regions on different networks.

## Configuration

Secrets and connections are environment variables, listed in [`.env.example`](.env.example). Behaviour is set in `backend/config/`:

| File | Controls |
|---|---|
| `thresholds.yaml` | Warning and critical levels |
| `approved_actions.yaml` | Which actions are automatic, need approval or are blocked |
| `collectors.yaml` | Kubernetes and Docker collection |
| `services.yaml` | Service dependencies used for correlation |
| `notifications.yaml` | Slack and webhook settings |
| `model.yaml` | Default AI model |
| `rbac.yaml`, `teams.yaml` | User roles and team access |

## Safety

![Approvals page with a pending rollback](docs/images/approvals.png)

| Action | Default |
|---|---|
| Restart a pod, clear old temporary files, flush a cache | Automatic, rate-limited |
| Scale, roll back, change resource limits | Needs human approval |
| Delete namespaces or volumes, change network policies, run arbitrary commands | Always blocked |

- Approve requests in the dashboard, which asks for confirmation, with `/approve ID` on the command line, or with Slack buttons. The agent cannot approve its own requests.
- Slack buttons need `SLACK_SIGNING_SECRET`, with Slack interactivity pointed at `/slack/actions` on the region plane.
- Actions are recorded in an audit log, and known secret formats are redacted from agent output.
- Without API keys, the servers listen only on `127.0.0.1`.

> [!NOTE]
> When disk space is low, the cluster agent deletes files in `/tmp` (or `SMA_TMP_DIR`) that have been untouched for 24 hours. To turn this off, remove `clear_tmp_files` from `backend/config/approved_actions.yaml`.

## Development

```
backend/     Python agent, region plane and global plane
  config/    Thresholds, approvals and other settings
  skills/    Runbooks the agent follows
  tests/     Backend tests
dashboard/   Next.js web dashboard
deploy/      Helm charts and an optional Compose override
docs/        API reference, decisions and original design documents
scripts/     Development and test scripts
```

Run the region plane and dashboard from source:

```bash
pip install -r backend/requirements.txt
(cd dashboard && npm ci)
./scripts/dev.sh
```

Run the tests, which need no model credentials:

```bash
(cd backend && for t in agent integration distributed model; do python -m tests.test_$t || break; done)
./scripts/smoke.sh   # builds and checks the full Compose stack, then removes it
(cd dashboard && npx playwright install chromium)
./scripts/e2e.sh     # browser tests with a stand-in AI model
```

## Limitations

- Region and global planes each run as a single replica.
- Logs, Prometheus, CloudWatch and X-Ray are queried during investigations, not watched continuously.
- The dashboard has one shared password and the API uses shared keys, so user names in the audit log are not verified.

## License

[MIT](LICENSE)
