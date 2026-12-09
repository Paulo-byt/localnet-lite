#!/usr/bin/env bash
# The Action on a pull request (action.yml): the base branch's report, from the latest
# successful push run of this same workflow, for the incentive diff. No base report: no
# diff, and a notice says why (the action still runs).
set -uo pipefail
wf="${GITHUB_WORKFLOW_REF#*/.github/workflows/}"  # owner/repo/.github/workflows/x.yml@ref
wf="${wf%%@*}"
dir="$RUNNER_TEMP/lnl-base"
mkdir -p "$dir"
id="$(gh run list --repo "$GITHUB_REPOSITORY" --workflow "$wf" --branch "$BASE" --event push \
      --status success --limit 1 --json databaseId -q '.[0].databaseId' 2>/dev/null)"
if [ -z "$id" ]; then
  echo "::notice::no successful push run of $wf on $BASE yet, so no incentive diff"
  exit 0
fi
if gh run download "$id" --repo "$GITHUB_REPOSITORY" -n "$NAME" -D "$dir" && [ -f "$dir/report.json" ]; then
  echo "base report: run $id on $BASE"
  echo "path=$dir/report.json" >> "$GITHUB_OUTPUT"
else
  echo "::notice::run $id on $BASE has no artifact $NAME, so no incentive diff"
fi
exit 0
