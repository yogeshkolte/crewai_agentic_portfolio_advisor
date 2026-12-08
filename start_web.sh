#!/usr/bin/env bash
# Start the local Portfolio Advisor web app + unified FastAPI backend.
#
# Access on this Mac:      http://localhost:3000
# Access on phone (Wi-Fi): http://<your-mac-lan-ip>:3000
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

echo "Starting Portfolio Advisor API on :8000 (SQLite: data/advisor.db)..."
ENVIRONMENT=local RUN_BACKEND=local uv run --no-sync uvicorn api.server:app --host 127.0.0.1 --port 8000 &
API_PID=$!

cleanup() {
  echo "Stopping local Portfolio Advisor services..."
  kill "$API_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

# Wait for FastAPI to accept requests before starting Next.js so initial page load has data immediately.
for _ in $(seq 1 40); do
  if ! kill -0 "$API_PID" 2>/dev/null; then
    echo "ERROR: Portfolio Advisor API exited unexpectedly. Check the error above." >&2
    exit 1
  fi
  if curl -fsS http://127.0.0.1:8000/healthz >/dev/null 2>&1; then
    break
  fi
  sleep 0.5
done

# Clear stale production build output (.next/BUILD_ID) before starting next dev so client JS chunks never 404.
if [ -f "$ROOT/chat/web/.next/BUILD_ID" ]; then
  echo "Clearing stale production .next cache before starting dev server..."
  rm -rf "$ROOT/chat/web/.next"
fi

echo "Starting Next.js mobile-first PWA on :3000..."
LAN_IP=$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || echo "localhost")

cd "$ROOT/chat/web"
ENVIRONMENT=local AUTH_MODE=off BACKEND_API_URL=http://127.0.0.1:8000 STOCK_AGENT_URL=http://127.0.0.1:8000/chat \
  npx next dev --hostname 0.0.0.0 --port 3000 &
WEB_PID=$!
cleanup() {
  echo "Stopping local Portfolio Advisor services..."
  kill "$WEB_PID" "$API_PID" 2>/dev/null || true
}

# next dev compiles each route on its first request; a browser opened mid-compile can miss the page's
# JS and sit on "Loading portfolio data…". Compile the page and the routes it calls before showing the URL.
echo "Compiling pages (first start can take ~30s)..."
for _ in $(seq 1 120); do
  curl -fsS -o /dev/null --max-time 120 http://127.0.0.1:3000/ 2>/dev/null && break
  kill -0 "$WEB_PID" 2>/dev/null || { echo "ERROR: Next.js dev server exited unexpectedly." >&2; exit 1; }
  sleep 0.5
done
curl -fsS -o /dev/null --max-time 60 http://127.0.0.1:3000/api/backend/api/bootstrap 2>/dev/null || true
curl -fsS -o /dev/null --max-time 60 http://127.0.0.1:3000/api/auth/me 2>/dev/null || true

echo ""
echo "  Mac:   http://localhost:3000"
echo "  Phone: http://${LAN_IP}:3000  (same Wi-Fi)"
echo ""
wait "$WEB_PID"
