#!/bin/bash
# Local dev: region plane on 8888 and the dashboard on 3000. For the full stack use docker compose.
set -e
cd "$(dirname "$0")/.."

[ -f .venv/bin/activate ] && source .venv/bin/activate
trap 'kill $(jobs -p) 2>/dev/null' EXIT
trap 'exit 0' INT TERM

if curl -s -m 2 http://localhost:8888/healthz >/dev/null; then
  echo "Port 8888 is already in use; stop that process first." >&2
  exit 1
fi

python3 backend/main.py region --headless --port 8888 &
BACKEND=$!
for _ in $(seq 30); do
  curl -sf -m 2 http://localhost:8888/healthz >/dev/null && break
  kill -0 $BACKEND 2>/dev/null || { echo "Backend failed to start" >&2; exit 1; }
  sleep 0.5
done

if [ -f .env ]; then
  SMA_USER_API_KEY="${SMA_USER_API_KEY:-$(sed -n 's/^SMA_USER_API_KEY=//p' .env | tail -1)}"
  export SMA_USER_API_KEY
fi
(cd dashboard && SMA_API_URL=http://localhost:8888 exec npx next dev --hostname 127.0.0.1 --port 3000) &

echo "API:       http://localhost:8888"
echo "Dashboard: http://localhost:3000"
echo "Ctrl+C to stop."
wait
