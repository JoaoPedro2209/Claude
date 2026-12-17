#!/usr/bin/env bash
# Roda a Etapa B do Automation Pilot no emulador, contra os simuladores do laboratório do CPI.
# Precisa de: Python 3 (pip install pyjwt cryptography jq), Node.js 18+ e openssl.
set -euo pipefail
cd "$(dirname "$0")"
B=.build; mkdir -p "$B/keys"
if [ ! -f "$B/keys/trp_snow_jwt.pem" ]; then
  for n in trp_snow_jwt outra; do
    openssl req -x509 -newkey rsa:2048 -nodes -keyout "$B/keys/$n.pem" -out "$B/keys/$n.crt" -days 30 -subj "/CN=$n" 2>/dev/null
  done
fi
python3 ../gen_catalog.py >/dev/null
python3 -I ../../../cpi-iflows/lab/services/lab_services.py > "$B/services.log" 2>&1 &
SVC=$!
trap 'kill $SVC 2>/dev/null || true' EXIT
for i in $(seq 1 50); do
  curl -s -o /dev/null --noproxy '*' -X POST -d '{}' http://127.0.0.1:18090/_lab/state && break
  sleep 0.2
done
NO_PROXY='*' python3 scenarios.py "${1:-}"
