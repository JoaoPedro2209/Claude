#!/usr/bin/env bash
# Roda o catálogo cpiman (transporte manual) no emulador, contra os simuladores do laboratório do CPI.
# Precisa de: Python 3 (pip install jq), Node.js 18+.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p .build
python3 ../gen_manual.py >/dev/null
python3 -I ../../../cpi-iflows/lab/services/lab_services.py > .build/services.log 2>&1 &
SVC=$!
trap 'kill $SVC 2>/dev/null || true' EXIT
for i in $(seq 1 50); do
  curl -s -o /dev/null --noproxy '*' -X POST -d '{}' http://127.0.0.1:18090/_lab/state && break
  sleep 0.2
done
NO_PROXY='*' python3 scenarios.py "${1:-}"
