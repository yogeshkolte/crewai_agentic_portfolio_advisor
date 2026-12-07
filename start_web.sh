#!/usr/bin/env bash
# Start the local Portfolio Advisor web app + unified FastAPI backend.
#
# Access on this Mac:      http://localhost:3000
# Access on phone (Wi-Fi): http://<your-mac-lan-ip>:3000
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

echo "Starting Portfolio Advisor API on :8000 (SQLite: data/advisor.db)..."
ENVIRONMENT=local RUN_BACKEND=local uv run uvicorn api.server:app --host 127.0.0.1 --port 8000 &
API_PID=$!

cleanup() {
  echo "Stopping local Portfolio Advisor services..."
  kill "$API_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

echo "Starting Next.js mobile-first PWA on :3000..."
LAN_IP=$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || echo "localhost")
echo ""
echo "  Mac:   http://localhost:3000"
echo "  Phone: http://${LAN_IP}:3000  (same Wi-Fi)"
echo ""

cd "$ROOT/chat/web"
ENVIRONMENT=local AUTH_MODE=off BACKEND_API_URL=http://127.0.0.1:8000 STOCK_AGENT_URL=http://127.0.0.1:8000/chat \
  npx next dev --hostname 0.0.0.0 --port 3000
