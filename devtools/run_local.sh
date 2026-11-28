#!/usr/bin/env bash
# Run the mock issuer and the gateway on the host without Docker.  Ctrl-C stops both.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f .env ] || cp .env.example .env
set -a; source .env; set +a

for port in 8080 8000; do
  if lsof -nP -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
    echo "Port $port is already in use:" >&2
    lsof -nP -iTCP:"$port" -sTCP:LISTEN >&2
    echo "Run 'make stop' (or stop the process above) and try again." >&2
    exit 1
  fi
done

uv run python devtools/mock_issuer.py &
ISSUER_PID=$!
trap 'kill $ISSUER_PID 2>/dev/null || true' EXIT INT TERM

for _ in $(seq 1 50); do
  curl -sf http://localhost:8080/healthz >/dev/null && break
  sleep 0.2
done
curl -sf http://localhost:8080/healthz >/dev/null || { echo "mock issuer failed to start" >&2; exit 1; }
echo "mock issuer:  http://localhost:8080"
echo "gateway:      http://localhost:8000   (MCP endpoint: http://localhost:8000/mcp)"
echo "get a token:  make token USER=alice ROLES=Weather.Reader"
uv run uvicorn --factory mcp_gateway.main:create_app --host 127.0.0.1 --port 8000 ${RELOAD:+--reload --reload-dir src --reload-dir config} --no-access-log
