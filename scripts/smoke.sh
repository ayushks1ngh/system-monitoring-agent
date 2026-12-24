#!/bin/bash
# Builds the compose stack under a throwaway project name, checks it end to end, removes it.
set -euo pipefail
cd "$(dirname "$0")/.."

work=$(mktemp -d)
export COMPOSE_PROJECT_NAME="sma-smoke-$$"
export REGION_HOST_PORT=${REGION_HOST_PORT:-18080} GLOBAL_HOST_PORT=${GLOBAL_HOST_PORT:-19090} DASHBOARD_HOST_PORT=${DASHBOARD_HOST_PORT:-13000}
export SMA_USER_API_KEY=smoke-user SMA_CLUSTER_API_KEY=smoke-cluster DASHBOARD_PASSWORD=smoke-pass CLUSTER_ID=smoke
# Point env_file at an empty file so a real .env is never read
touch "$work/empty.env"
sed "s|env_file: .env|env_file: $work/empty.env|" docker-compose.yml > "$work/compose.yml"
compose() { docker compose --env-file "$work/empty.env" --project-directory . -f "$work/compose.yml" "$@"; }

finish() {
  code=$?
  [ $code -eq 0 ] || compose logs --tail 40 || true
  compose down -v --timeout 5 >/dev/null 2>&1 || true
  rm -rf "$work"
  exit $code
}
trap finish EXIT

[ -n "${SKIP_BUILD:-}" ] || compose build
compose up -d --no-build --wait --wait-timeout 90

region=http://127.0.0.1:$REGION_HOST_PORT dash=http://127.0.0.1:$DASHBOARD_HOST_PORT global=http://127.0.0.1:$GLOBAL_HOST_PORT
key="X-API-Key: $SMA_USER_API_KEY"
status() { curl -s -m 10 -o /dev/null -w '%{http_code}' "$@"; }
check() { [ "$2" = "$3" ] && echo "ok: $1" || { echo "FAIL: $1 (got $2, want $3)"; exit 1; }; }

check "region rejects missing key" "$(status "$region/api/v1/health")" 401
check "region accepts key" "$(status -H "$key" "$region/api/v1/health")" 200
check "global accepts key" "$(status -H "$key" "$global/api/v1/health")" 200
login="Authorization: Basic $(printf 'ana:%s' "$DASHBOARD_PASSWORD" | base64)"
check "dashboard needs login" "$(status "$dash/")" 401
check "dashboard API needs login" "$(status "$dash/api/v1/health")" 401
check "dashboard refuses wrong password" "$(status -u ana:wrong "$dash/")" 401
check "dashboard page" "$(status -H "$login" "$dash/")" 200
check "dashboard refuses cross-site POST" "$(status -X POST -H "$login" -H 'Origin: https://evil.example' -H 'Content-Type: application/json' -d '{}' "$dash/api/v1/chat")" 403

wait_for() { # name, url, text, header
  for _ in $(seq 45); do
    curl -s -m 5 -H "$4" "$2" | grep -q "$3" && { echo "ok: $1"; return; }
    sleep 1
  done
  echo "FAIL: $1"; exit 1
}
wait_for "cluster agent visible through dashboard" "$dash/api/v1/clusters" '"smoke"' "$login"
wait_for "global plane connected to region" "$global/api/v1/regions" '"connected": true' "$key"
echo "Smoke test passed"
