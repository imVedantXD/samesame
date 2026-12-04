#!/usr/bin/env bash
# Start the whole demo: offline build, Go ranker (if Go is installed), API + web UI.
#   ./run.sh              then open http://localhost:8000
#   PORT=9000 ./run.sh    another port
set -euo pipefail
cd "$(dirname "$0")"
PORT="${PORT:-8000}"
RANKER_PORT="${RANKER_PORT:-8090}"

python3 -m samesame.cli build

RANKER_PID=""
if command -v go >/dev/null 2>&1; then
  mkdir -p bin
  (cd ranker && go build -o ../bin/samesame-ranker .)
  ./bin/samesame-ranker -snapshot data/catalog.json -addr "127.0.0.1:${RANKER_PORT}" &
  RANKER_PID=$!
else
  echo "Go is not installed: the Python ranker will answer (same rules, slower)."
fi
trap '[ -n "$RANKER_PID" ] && kill "$RANKER_PID" 2>/dev/null || true' EXIT INT TERM

SAMESAME_RANKER_URL="http://127.0.0.1:${RANKER_PORT}" python3 -m uvicorn samesame.api:app --host 0.0.0.0 --port "$PORT"
