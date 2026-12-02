#!/usr/bin/env bash
# Wait up to 20 s for both services to answer /health.
for _ in $(seq 1 20); do
  if curl -sf localhost:8000/health >/dev/null && curl -sf localhost:8100/health >/dev/null; then
    echo "core-backend and mock-enterprise are up"
    exit 0
  fi
  sleep 1
done
echo "Services did not become healthy; see .run/core.log and .run/mock.log"
exit 1
