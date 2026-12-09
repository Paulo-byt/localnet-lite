#!/usr/bin/env bash
# From an installed package only (no repository checkout): fork the sample shipped in the
# package, explain mainnet's epoch, warp a tempo, explain Lite's epoch (Phase 8D 0.9).
# Run in an activated venv, in an empty folder. Versions before 0.3.0 have no --sample:
# then it says so and does nothing.
set -euo pipefail
export COLUMNS=200 NO_COLOR=1
# Typer forces terminal output on GitHub Actions, and NO_COLOR keeps bold, so escape codes
# can split a word ("--sample"): read every output without them (GNU and BSD sed alike)
ESC="$(printf '\033')"
plain() { sed "s/${ESC}\[[0-9;]*m//g"; }
# the whole help first: `lnl ... | grep -q` under pipefail fails when grep closes the pipe early
help="$(lnl fork load --help | plain)"
ships="$(python -c "from importlib.resources import files as f; print(f('localnet_lite').joinpath('defaults/forks/sample-sn64.json.gz').is_file())")"
if ! grep -q -- "--sample" <<<"$help"; then
  if [ "$ships" = True ]; then
    echo "the package ships the sample fork but lnl fork load has no --sample; its help:"
    lnl fork load --help | cat -v
    exit 1
  fi
  echo "this version has no lnl fork load --sample: fork/warp/why check skipped"; exit 0
fi
lnl fork load --sample --commit-reveal off | plain | tee fork.txt
grep -q "replays exactly" fork.txt
lnl why 21 --netuid 64 | plain | tee why1.txt
grep -q "the replay matches what mainnet stored" why1.txt
lnl warp 361 | plain | tee warp.txt
grep -q "Warped 361 blocks" warp.txt
lnl why 1 --netuid 64 | plain | tee why2.txt
grep -q "Lite's own epoch" why2.txt
grep -q "As a validator: active" why2.txt
lnl down
echo "lnl fork load --sample, why, warp, why: OK"
