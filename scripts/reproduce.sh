#!/usr/bin/env bash
# Rebuild every number from nothing: data, models, benchmark, real places, results document.
# About eleven minutes on 2 CPUs.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 scripts/simulate.py --split all        # data/train, data/test, data/demo  (seed 7, deterministic)
python3 scripts/fetch_public_data.py || echo "public dataset not downloaded: section 10 will be skipped"
python3 scripts/train.py                       # models/pair_*.json and models/training_report.json
python3 scripts/benchmark.py                   # results/metrics.json
python3 scripts/real_places.py                 # results/real_places.json, from the snapshot in data/open/
python3 scripts/report.py                      # docs/RESULTS.md
