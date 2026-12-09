#!/usr/bin/env bash
# From an installed package only (no repository checkout): fork the sample shipped in the
# package, explain mainnet's epoch, warp a tempo, explain Lite's epoch (Phase 8D 0.9).
# Run in an activated venv, in an empty folder. Versions before 0.3.0 have no --sample:
# then it says so and does nothing.
set -euo pipefail
if ! lnl fork load --help | grep -q -- "--sample"; then
  echo "this version has no lnl fork load --sample: fork/warp/why check skipped"; exit 0
fi
export COLUMNS=200
lnl fork load --sample --commit-reveal off | tee fork.txt
grep -q "replays exactly" fork.txt
lnl why 21 --netuid 64 | tee why1.txt
grep -q "the replay matches what mainnet stored" why1.txt
lnl warp 361 | tee warp.txt
grep -q "Warped 361 blocks" warp.txt
lnl why 1 --netuid 64 | tee why2.txt
grep -q "Lite's own epoch" why2.txt
grep -q "As a validator: active" why2.txt
lnl down
echo "lnl fork load --sample, why, warp, why: OK"
