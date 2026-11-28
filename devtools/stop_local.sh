#!/usr/bin/env bash
# Stop a local stack started with `make run` and report whether ports 8000/8080 are free.
set -uo pipefail

pkill -f "uvicorn --factory mcp_gateway.main:create_app" 2>/dev/null
pkill -f "devtools/mock_issuer.py" 2>/dev/null

for _ in 1 2 3 4 5 6 7 8 9 10; do
  lsof -nP -iTCP:8000 -iTCP:8080 -sTCP:LISTEN >/dev/null 2>&1 || break
  sleep 0.3
done

for port in 8000 8080; do
  if lsof -nP -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
    echo "port $port is still in use by a process not started with 'make run':"
    lsof -nP -iTCP:"$port" -sTCP:LISTEN
  else
    echo "port $port is free"
  fi
done
