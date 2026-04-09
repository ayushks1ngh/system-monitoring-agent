#!/bin/bash
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"

# Kill any previous instances
pkill -f "main.py region" 2>/dev/null || true
sleep 1

echo "=== Starting System Monitoring Agent ==="

# Start backend on 8888
echo "[1/2] Starting backend on port 8888..."
cd "$DIR"
source .venv/bin/activate 2>/dev/null || true
python3 main.py region --headless --port 8888 &
BACKEND_PID=$!
sleep 2

# Verify backend
if curl -s http://localhost:8888/healthz | grep -q ok; then
  echo "  ✅ Backend running"
else
  echo "  ❌ Backend failed to start"
  kill $BACKEND_PID 2>/dev/null
  exit 1
fi

# Start frontend
echo "[2/2] Starting frontend on port 3000..."
cd "$DIR/DevOps_Agent"
NEXT_PUBLIC_API_URL=http://localhost:8888 npx next dev --port 3000 &
FRONTEND_PID=$!
sleep 3

echo ""
echo "========================================="
echo "  Backend:  http://localhost:8888"
echo "  Frontend: http://localhost:3000"
echo "  Health:   http://localhost:8888/healthz"
echo "========================================="
echo "Press Ctrl+C to stop."

trap "kill $BACKEND_PID $FRONTEND_PID 2>/dev/null; echo 'Stopped.'; exit 0" INT TERM
wait
