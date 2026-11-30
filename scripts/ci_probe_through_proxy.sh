#!/usr/bin/env bash
# CI only: run tools/registration_probe.py through tools/delay_proxy.py.
# Usage: ci_probe_through_proxy.sh <one-way delay ms> <label> <out.json> [probe args...]
set -uo pipefail
delay=$1; label=$2; out=$3; shift 3
uv run python tools/delay_proxy.py --listen 19944 --target 127.0.0.1:9944 --delay-ms "$delay" > proxy.log 2>&1 &
proxy=$!
sleep 2
uv run python tools/registration_probe.py --endpoint ws://127.0.0.1:19944 --label "$label" --out "$out" "$@" || true
kill "$proxy" 2>/dev/null; wait "$proxy" 2>/dev/null || true
