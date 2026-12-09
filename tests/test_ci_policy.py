"""The CI policy (docs/CI.md): which matrix a run uses, and telling a real failure from a job
GitHub never ran (no macOS runner)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


plan, cap = load("ci_plan"), load("ci_capacity")

# GitHub's record of a real no-runner cancellation (job 147800563068, run 48157444697)
NO_RUNNER = {"status": "completed", "conclusion": "cancelled", "runner_id": 0,
             "runner_name": "", "steps": [],
             "name": "install (macos-latest, uv, 3.13)"}  # fmt: skip
RAN_AND_FAILED = {"status": "completed", "conclusion": "failure", "runner_id": 7,
                  "runner_name": "GitHub Actions 7", "name": "test (macos-latest, 3.13)",
                  "steps": [{"name": "Set up job", "conclusion": "success"},
                            {"name": "Run uv run pytest", "conclusion": "failure"}]}  # fmt: skip


def test_push_is_small_on_macos_and_full_is_whole() -> None:
    import json

    push = plan.plan(["test"], "push", "")
    assert push["set"] == "push"
    assert all(i["os"] != "macos-latest" for i in json.loads(push["test"])["include"])
    # macOS runs on every push too, in its own workflow (set=macos)
    mac = plan.plan(["test", "fresh-user-docs"], "push", "", "macos")
    assert json.loads(mac["test"])["include"] == [{"os": "macos-latest", "python": "3.13"}]
    assert json.loads(mac["fresh-user-docs"])["include"] == [{"os": "macos-latest"}]
    import pytest

    with pytest.raises(SystemExit, match="unknown matrix set"):
        plan.plan(["test"], "push", "", "weekly")
    for event, full in (("schedule", ""), ("workflow_dispatch", "true"), ("workflow_call", "true")):
        assert plan.plan(["test"], event, full)["set"] == "full"
    assert plan.plan(["test"], "pull_request", "")["set"] == "push"


def test_classify() -> None:
    assert cap.classify(NO_RUNNER) == cap.NO_RUNNER
    assert cap.classify(RAN_AND_FAILED) == cap.FAILED
    assert cap.classify({**RAN_AND_FAILED, "conclusion": "success"}) == cap.PASSED
    assert cap.classify({**RAN_AND_FAILED, "conclusion": "cancelled"}) == cap.FAILED  # it ran
    assert cap.classify({**NO_RUNNER, "status": "in_progress"}) == cap.OPEN


def test_gate_fails_on_real_failures_only() -> None:
    gate_job = {"name": "gate", "status": "in_progress", "conclusion": None}
    ok = {"name": "test (ubuntu-latest, 3.13)", "status": "completed", "conclusion": "success"}
    status, lines = cap.gate([ok, NO_RUNNER, gate_job], "gate")
    assert status == 0 and "no real failures" in lines[0]
    assert any("no runner" in line for line in lines)
    status, lines = cap.gate([ok, NO_RUNNER, RAN_AND_FAILED, gate_job], "gate")
    assert status == 1 and "FAILED: test (macos-latest, 3.13)" in "\n".join(lines)


def test_rerun_only_jobs_that_never_ran_and_never_a_real_failure() -> None:
    ok = {"name": "test (ubuntu-latest, 3.13)", "status": "completed", "conclusion": "success"}
    gate_ok = {**ok, "name": "gate"}
    words, names = cap.rerun_decision([ok, NO_RUNNER, gate_ok])
    assert names == [NO_RUNNER["name"]] and "re-running" in words
    # a real failure stays red: nothing is re-run, not even the job that got no runner
    words, names = cap.rerun_decision([ok, NO_RUNNER, RAN_AND_FAILED])
    assert names == [] and "really failed" in words and RAN_AND_FAILED["name"] in words
    assert cap.rerun_decision([ok, gate_ok]) == ("no job lacked a runner; nothing to re-run", [])
