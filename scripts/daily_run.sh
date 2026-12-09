#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

mkdir -p var
LOG="var/daily.log"

{
  echo "=== Venture Atlas daily run started: $(date '+%Y-%m-%d %H:%M:%S') ==="
  python3 radar.py collect --pages 2 || echo "[warn] collect had partial source failure"
  python3 radar.py screen --limit 200 --batch-size 10 --workers 4
  python3 radar.py enrich --limit 25 --workers 4
  python3 radar.py digest --period all
  python3 radar.py export --out pilot/radar.html
  python3 radar.py stats
  echo "=== Venture Atlas daily run finished: $(date '+%Y-%m-%d %H:%M:%S') ==="
} >> "$LOG" 2>&1
