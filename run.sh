#!/usr/bin/env bash
# Start the whole demo. The same as "python run.py"; options are passed on:
#   ./run.sh                     then open http://localhost:8000
#   ./run.sh --port 9000         another port
#   ./run.sh --host 0.0.0.0      reachable from other machines
set -euo pipefail
cd "$(dirname "$0")"
PY="$(command -v python3 || command -v python)"
exec "$PY" run.py "$@"
