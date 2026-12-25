#!/bin/bash
# Browser tests: runs the region plane and dashboard with a stand-in AI model, then removes them.
# First time: (cd dashboard && npm ci && npx playwright install chromium)
set -euo pipefail
cd "$(dirname "$0")/.."

work=$(mktemp -d)
export COMPOSE_PROJECT_NAME="sma-e2e-$$"
export REGION_HOST_PORT=${REGION_HOST_PORT:-18081} DASHBOARD_HOST_PORT=${DASHBOARD_HOST_PORT:-13001}
export SMA_USER_API_KEY=e2e-user SMA_CLUSTER_API_KEY=e2e-cluster DASHBOARD_PASSWORD=e2e-pass
cat > "$work/model.env" <<ENV
MODEL_PROVIDER=openai
MODEL_ID=fake
OPENAI_API_KEY=x
OPENAI_BASE_URL=http://model:8000/v1
SMA_MODEL_RETRY_SECONDS=1
ENV
# Point env_file away from .env so real credentials are never read
sed "s|env_file: .env|env_file: $work/model.env|" docker-compose.yml > "$work/compose.yml"
compose="docker compose --env-file $work/model.env --project-directory $PWD -f $work/compose.yml -f $PWD/dashboard/e2e/compose.yml"

finish() {
  code=$?
  [ $code -eq 0 ] || $compose logs --tail 40 || true
  $compose down -v --timeout 5 >/dev/null 2>&1 || true
  rm -rf "$work"
  exit $code
}
trap finish EXIT

[ -n "${SKIP_BUILD:-}" ] || $compose build region dashboard
$compose up -d --no-build --wait --wait-timeout 90 region dashboard

export REGION_URL=http://127.0.0.1:$REGION_HOST_PORT DASHBOARD_URL=http://127.0.0.1:$DASHBOARD_HOST_PORT
export START_MODEL="$compose up -d --no-build model"
cd dashboard && npx playwright test "$@"
