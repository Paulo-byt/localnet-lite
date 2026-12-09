"""Tell a real CI failure from a job GitHub never ran (docs/CI.md).

    python scripts/ci_capacity.py gate            # in a run's last job: fail on real failures
    python scripts/ci_capacity.py rerun RUN_ID    # from workflow_run: re-run no-runner jobs once

GitHub-hosted macOS runners are scarce: a job can wait, then be cancelled before any step
runs ("The job was not acquired by Runner ... even after multiple attempts"). Such a job has
no runner (runner_id 0, empty runner_name) and no steps. A job that ran and failed always
has steps. So:

- `gate` lists this run attempt's jobs and fails if any job really failed; jobs that never
  got a runner are reported as warnings, not failures (the badges then show real failures
  only);
- `rerun` re-runs, once (only on a run's first attempt), the jobs that never got a runner,
  and only when no job really failed: a real failure is never retried.

Uses the `gh` CLI with GITHUB_TOKEN (preinstalled on GitHub-hosted runners).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

PASSED, FAILED, NO_RUNNER, SKIPPED, OPEN = "passed", "failed", "no runner", "skipped", "open"


def classify(job: dict) -> str:
    conclusion = job.get("conclusion")
    if job.get("status") != "completed":
        return OPEN
    if conclusion == "success":
        return PASSED
    if conclusion in ("skipped", "neutral"):
        return SKIPPED
    never_ran = not job.get("steps") and not job.get("runner_name") and not job.get("runner_id")
    if conclusion in ("cancelled", "failure") and never_ran:
        return NO_RUNNER
    return FAILED


def jobs(repo: str, run_id: str, attempt: str | None = None) -> list[dict]:
    path = f"repos/{repo}/actions/runs/{run_id}"
    path += f"/attempts/{attempt}/jobs" if attempt else "/jobs"
    out = subprocess.run(
        ["gh", "api", "--paginate", path, "--jq", ".jobs[]"],
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    return [json.loads(line) for line in out.stdout.splitlines() if line.strip()]


def gate(found: list[dict], me: str) -> tuple[int, list[str]]:
    """(exit status, lines for the job summary) for this run's jobs, the gate excepted."""
    lines, failed = [], 0
    for job in found:
        if job["name"] == me:
            continue
        kind = classify(job)
        if kind == FAILED:
            failed += 1
            lines.append(f"- FAILED: {job['name']}")
        elif kind == NO_RUNNER:
            lines.append(f"- no runner (GitHub capacity; not a test failure): {job['name']}")
            print(f"::warning::{job['name']}: GitHub had no runner for it; it never ran")
        elif kind == OPEN:
            lines.append(f"- still running: {job['name']}")
    verdict = "real failures: " + str(failed) if failed else "no real failures"
    return (1 if failed else 0), [f"**CI gate: {verdict}**", *lines]


def rerun_decision(found: list[dict]) -> tuple[str, list[str]]:
    """Which jobs to re-run: the ones that never got a runner, and only when no job really
    failed (a real failure is never retried: it must stay red)."""
    missing = [j["name"] for j in found if classify(j) == NO_RUNNER]
    failed = [j["name"] for j in found if classify(j) == FAILED]
    if not missing:
        return "no job lacked a runner; nothing to re-run", []
    if failed:
        return "a job really failed (" + ", ".join(failed) + "); not re-running anything", []
    return "re-running (no runner): " + ", ".join(missing), missing


def main(argv: list[str]) -> int:
    repo = os.environ["GITHUB_REPOSITORY"]
    if argv[:1] == ["gate"]:
        status, lines = gate(
            jobs(repo, os.environ["GITHUB_RUN_ID"], os.environ.get("GITHUB_RUN_ATTEMPT")),
            os.environ.get("GATE_JOB", "gate"),
        )
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            with open(summary, "a", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
        print("\n".join(lines))
        return status
    if argv[:1] == ["rerun"] and len(argv) == 2:
        run = json.loads(
            subprocess.run(
                ["gh", "api", f"repos/{repo}/actions/runs/{argv[1]}"],
                capture_output=True, text=True, check=True,
            ).stdout
        )  # fmt: skip
        if int(run.get("run_attempt") or 1) > 1:
            print("already re-run once; not again")
            return 0
        decision, names = rerun_decision(jobs(repo, argv[1]))
        print(decision)
        if names:
            # with no real failure, the run's failed/cancelled jobs are exactly these
            subprocess.run(["gh", "run", "rerun", argv[1], "--failed", "-R", repo], check=True)
        return 0
    print(__doc__.split("\n\n")[1], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
