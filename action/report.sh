#!/usr/bin/env bash
# The Action's scenario report (action.yml): lnl scenario report on the given files, the
# summary into the job summary, the JSON as the step's output. A failed scenario is reported
# (output failed=true) and fails the action after the artifact is uploaded.
set -uo pipefail
out="$RUNNER_TEMP/lnl-report"
mkdir -p "$out"
set -f  # split on spaces and new lines first, with globbing off ...
patterns=($SCENARIOS)
set +f
shopt -s nullglob
files=()
for pattern in "${patterns[@]}"; do
  matches=($pattern)  # ... then expand each glob
  if [ ${#matches[@]} -eq 0 ]; then echo "::error::no scenario file matches $pattern"; exit 2; fi
  files+=("${matches[@]}")
done
args=(--json "$out/report.json" --markdown "$out/summary.md")
[ -n "${FORK:-}" ] && args+=(--fork "$FORK")
[ -n "${BASE_REPORT:-}" ] && args+=(--base "$BASE_REPORT" --base-label "${BASE_LABEL:-the base branch}")
lnl scenario report "${files[@]}" "${args[@]}"
status=$?
[ -f "$out/summary.md" ] && cat "$out/summary.md" >> "$GITHUB_STEP_SUMMARY"
[ -f "$out/report.json" ] && echo "report=$out/report.json" >> "$GITHUB_OUTPUT"
[ "$status" -eq 1 ] && echo "failed=true" >> "$GITHUB_OUTPUT"
[ "$status" -gt 1 ] && exit "$status"
exit 0
