"""Upstream watch (docs/CI.md): what it resolves, the issue it keeps, and what it never does.
The network and `gh` are mocked: nothing here reaches PyPI, GHCR, mainnet or GitHub."""

from __future__ import annotations

import gzip
import importlib.util
import json
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


up = _load("upstream", ROOT / "tools" / "upstream.py")
WORKFLOW = ROOT / ".github" / "workflows" / "upstream-watch.yml"

FAILED_SUITE = {"name": "suite (windows-latest)", "status": "completed",
                "conclusion": "failure", "runner_id": 3, "runner_name": "GitHub Actions 3",
                "steps": [{"name": "Set up job", "conclusion": "success"},
                          {"name": "The full test suite on the newest SDK",
                           "conclusion": "failure"}]}  # fmt: skip
FAILED_PARITY = {**FAILED_SUITE, "name": "parity / parity (basic)",
                 "steps": [{"name": "lnl parity basic", "conclusion": "failure"}]}  # fmt: skip
NO_RUNNER = {"name": "trace", "status": "completed", "conclusion": "cancelled",
             "runner_id": 0, "runner_name": "", "steps": []}  # fmt: skip
PASSED = {"name": "mainnet / capture", "status": "completed", "conclusion": "success",
          "steps": [{"name": "Capture and replay", "conclusion": "success"}]}  # fmt: skip


def test_newest_runtime_tag_ignores_build_and_sha_tags() -> None:
    tags = ["devnet", "v509", "build-51-1-amd64", "sha-2b776f21", "v602", "v601", "v60"]
    assert up.newest_tag(tags) == "v602"
    with pytest.raises(SystemExit):
        up.newest_tag(["devnet", "sha-abc"])


def test_pypi_latest_reports_a_windows_wheel(monkeypatch) -> None:
    release = {"info": {"version": "0.1.24"},
               "releases": {"0.1.24": [{"filename": "c-0.1.24-cp310-abi3-manylinux2014_x86_64.whl"},
                                       {"filename": "c-0.1.24.tar.gz"}]}}  # fmt: skip
    monkeypatch.setattr(up, "fetch", lambda url, **kw: (release, {}))
    assert up.pypi_latest("bittensor-core") == ("0.1.24", False)
    release["releases"]["0.1.24"].append({"filename": "c-0.1.24-cp310-abi3-win_amd64.whl"})
    assert up.pypi_latest("bittensor-core") == ("0.1.24", True)


def test_localnet_image_is_the_newest_tag_by_digest(monkeypatch) -> None:
    def fake(url, **kw):
        if "token" in url:
            return {"token": "t"}, {}
        if "tags/list" in url:
            return {"tags": ["v601", "v602", "devnet"]}, {}
        assert url.endswith("/manifests/v602") and "Bearer t" in kw["headers"]["Authorization"]
        return {}, {"Docker-Content-Digest": "sha256:" + "d" * 64}

    monkeypatch.setattr(up, "fetch", fake)
    assert up.localnet_image() == ("v602", "sha256:" + "d" * 64)


def test_mainnet_spec_is_one_read_only_call(monkeypatch) -> None:
    calls = []

    def fake(url, **kw):
        calls.append(json.loads(kw["data"])["method"])
        return {"result": {"specVersion": 602}}, {}

    monkeypatch.setattr(up, "fetch", fake)
    assert up.mainnet_spec() == 602
    assert calls == ["state_getRuntimeVersion"]


def test_replay_sample_takes_one_subnet_per_epoch_branch(tmp_path) -> None:
    def fx(netuid, consensus="Yuma", y3=False, la=False, cr=False, mechs=1):
        p = {"consensus": consensus, "yuma3": y3, "liquid_alpha": la, "commit_reveal": cr,
             "mechanisms": mechs}  # fmt: skip
        body = json.dumps({"netuid": netuid, "params": p}).encode()
        (tmp_path / f"sn{netuid}.json.gz").write_bytes(gzip.compress(body))

    fx(9), fx(10), fx(1, cr=True), fx(3, cr=True), fx(2, y3=True, la=True, cr=True)
    fx(24, consensus="Null"), fx(42, consensus="Null"), fx(68, cr=True, mechs=2)
    assert up.replay_sample(tmp_path) == [1, 2, 9, 24, 68]


def test_the_sample_comes_from_the_newest_capture(tmp_path) -> None:
    assert up.newest_capture(tmp_path) == tmp_path / "mainnet"
    for name in ("mainnet", "mainnet-2026-12-25", "mainnet-2026-12-05", "mainnet-notes"):
        (tmp_path / name).mkdir()
    assert up.newest_capture(tmp_path) == tmp_path / "mainnet-2026-12-25"
    assert up.newest_capture().name == "mainnet-2026-12-25"


def test_the_committed_capture_gives_a_small_sample() -> None:
    sample = up.replay_sample()
    assert 5 <= len(sample) <= 20


def test_pins_come_from_the_sdk_extra(tmp_path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "x"\n[project.optional-dependencies]\n'
        'sdk = ["bittensor==1.2.3", "bittensor-core==0.0.9"]\n',
        encoding="utf-8",
    )
    assert up.pins(tmp_path / "pyproject.toml") == {
        "pinned_bittensor": "1.2.3",
        "pinned_core": "0.0.9",
    }
    real = up.pins()
    assert real["pinned_bittensor"] and real["pinned_core"]


def test_failures_skip_jobs_that_never_ran_and_the_report_itself() -> None:
    report_job = {**FAILED_SUITE, "name": "report"}
    found = up.failures([FAILED_SUITE, NO_RUNNER, PASSED, report_job])
    assert found == [("suite (windows-latest)", ["The full test suite on the newest SDK"])]


def test_the_title_names_what_broke() -> None:
    both = up.failures([FAILED_PARITY, FAILED_SUITE])
    assert up.what_broke(both) == "test suite, parity"
    odd = [("something-new", [])]
    assert up.what_broke(odd) == "other"
    assert up.what_broke([("mainnet / capture", []), ("core-wheel", [])]) == (
        "Windows wheel build, mainnet replay"
    )


class FakeGh:
    def __init__(self, open_issues):
        self.open_issues, self.calls = open_issues, []

    def __call__(self, *args, check=True):
        self.calls.append(args)
        if args[:2] == ("issue", "list"):
            return json.dumps(self.open_issues)
        return ""


VERSIONS = {"bittensor": "11.3.17", "pinned_bittensor": "11.3.7", "core": "0.1.24",
            "pinned_core": "0.1.14", "core_windows_wheel": "false", "image_tag": "v602",
            "image": "ghcr.io/x@sha256:d", "mainnet_spec": "602"}  # fmt: skip
URL = "https://github.com/o/r/actions/runs/1"


def test_a_failure_opens_one_issue_with_versions_and_the_run(monkeypatch) -> None:
    fake = FakeGh([{"number": 5, "title": "Some other issue"}])
    monkeypatch.setattr(up, "gh", fake)
    msg = up.report("o/r", [FAILED_SUITE, PASSED], VERSIONS, URL)
    assert msg == "failed; opened: Upstream watch: test suite"
    create = fake.calls[-1]
    assert create[:2] == ("issue", "create")
    title = create[create.index("--title") + 1]
    text = create[create.index("--body") + 1]
    assert title == "Upstream watch: test suite"
    for needle in ("11.3.17", "pinned 11.3.7", "0.1.24", "v602", "spec 602", URL,
                   "suite (windows-latest)", "The full test suite on the newest SDK"):  # fmt: skip
        assert needle in text, needle


def test_a_failure_updates_the_open_issue_instead(monkeypatch) -> None:
    fake = FakeGh([{"number": 7, "title": "Upstream watch: test suite"}])
    monkeypatch.setattr(up, "gh", fake)
    msg = up.report("o/r", [FAILED_SUITE, FAILED_PARITY], VERSIONS, URL)
    assert msg == "failed; commented on #7: Upstream watch: test suite, parity"
    kinds = [c[:2] for c in fake.calls]
    assert ("issue", "create") not in kinds
    assert ("issue", "comment") in kinds and ("issue", "edit") in kinds


def test_a_pass_comments_on_the_open_issue_but_never_closes_it(monkeypatch) -> None:
    fake = FakeGh([{"number": 7, "title": "Upstream watch: parity"}])
    monkeypatch.setattr(up, "gh", fake)
    assert up.report("o/r", [PASSED, NO_RUNNER], VERSIONS, URL) == "passed; commented on #7"
    assert all("close" not in c for c in fake.calls)
    quiet = FakeGh([])
    monkeypatch.setattr(up, "gh", quiet)
    assert up.report("o/r", [PASSED], VERSIONS, URL) == "passed; no issue open"
    assert [c[:2] for c in quiet.calls] == [("issue", "list")]


def test_the_workflow_never_changes_the_pin_or_publishes() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    for forbidden in ("git push", "git commit", "uv lock", "gh release", "pypi-publish",
                      "attest-build-provenance", "id-token", "contents: write"):  # fmt: skip
        assert forbidden not in text, forbidden
    doc = yaml.safe_load(text)
    on = doc[True]
    assert set(on) == {"schedule", "workflow_dispatch"}
    jobs = doc["jobs"]
    assert set(jobs) == {"resolve", "core-wheel", "suite", "parity", "mainnet", "trace", "report"}
    assert jobs["suite"]["strategy"]["matrix"]["os"] == ["ubuntu-latest", "windows-latest"]
    assert "macos" not in text
    assert jobs["parity"]["uses"] == "./.github/workflows/real-mode.yml"
    assert jobs["mainnet"]["with"]["strict"] is True
    assert jobs["report"]["if"] == "always()"
    assert set(jobs["report"]["needs"]) == set(jobs) - {"report"}


def test_the_weekly_drift_job_is_folded_in() -> None:
    assert not (ROOT / ".github" / "workflows" / "sdk-drift.yml").exists()
    assert "examples.reference_subnet.drift_check" in WORKFLOW.read_text(encoding="utf-8")


def test_capture_strict_fails_unless_every_subnet_replays_exactly(capsys) -> None:
    cap = _load("mainnet_capture", ROOT / "tools" / "mainnet_capture.py")
    good = {"attempted": 2, "subnets": [{"exact": True}, {"exact": True}], "failed": []}
    differs = {"attempted": 2, "subnets": [{"exact": True}, {"exact": False}], "failed": []}
    missing = {"attempted": 2, "subnets": [{"exact": True}], "failed": [{"netuid": 3}]}
    assert cap.verdict(good, True) == 0
    assert cap.verdict(differs, True) == 1 and cap.verdict(differs, False) == 0
    assert cap.verdict(missing, True) == 1 and cap.verdict(missing, False) == 0
