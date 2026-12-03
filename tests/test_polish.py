"""Pre-recording polish: readable validator lines, a plain real_setup line, gh network retries,
and a failed `lnl up --real` never leaving a codespace running."""

from __future__ import annotations

import subprocess

import pytest

from localnet_lite import real, real_setup

from . import test_real
from .test_real import FakeGh, free

forwarder = test_real.forwarder  # the same fixture: no gh process, no network

# -- 1. the validator prints one readable line per round --------------------------------------


@pytest.fixture
def validator():
    pytest.importorskip("bittensor")
    from examples.reference_subnet import validator as v

    return v


def test_one_readable_line_per_round(validator) -> None:
    d = validator.describe_round
    line = d({"scores": {1: 0.9980983000132255}, "set_weights": True}, "utf-8")
    assert line == "validator scored miner uid 1: 0.998 · weights set ✓"
    two = d({"scores": {2: 0.5, 1: 0.25}, "set_weights": False}, "utf-8")
    assert two == "validator scored miners uid 1: 0.250, uid 2: 0.500 · weights NOT set ✗"
    assert d({"scores": {}, "set_weights": None}, "utf-8") == (
        "validator found no miner to score · weights not set"
    )
    assert "{" not in line and "'" not in line  # no dict or repr


def test_plain_marks_where_the_console_cant_show_them(validator) -> None:
    line = validator.describe_round({"scores": {1: 0.998}, "set_weights": True}, "cp1252")
    assert line == "validator scored miner uid 1: 0.998 - weights set (ok)"
    line.encode("cp1252")


def test_run_lite_counts_the_new_line(validator) -> None:
    out = "\n".join(
        validator.describe_round(r, "utf-8")
        for r in (
            {"scores": {1: 0.9}, "set_weights": True},
            {"scores": {1: 0.9}, "set_weights": False},
            {"scores": {}, "set_weights": None},
            {"scores": {1: 0.8}, "set_weights": True},
        )
    )
    assert out.count("weights set") == 2  # what run_lite.py counts as rounds with weights


# -- 2. real_setup says what it did in plain words; the root call goes to the log -------------


def test_real_setup_line_is_plain_and_the_detail_is_logged(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("LNL_HOME", str(tmp_path))
    done = {"what": "root (//Alice): AdminFreezeWindow 10 -> 0", "ok": True}
    line = real_setup.describe(done)
    assert line.startswith("Real mode ready: subnet owners can change settings at any block")
    assert "AdminFreezeWindow" not in line and "//Alice" not in line
    log = real_setup._log(done)
    assert "root (//Alice): AdminFreezeWindow 10 -> 0" in log.read_text(encoding="utf-8")
    already = real_setup.describe({"what": "AdminFreezeWindow is already 0", "ok": True})
    assert "already" in already and "AdminFreezeWindow" not in already
    failed = real_setup.describe({"what": "root ...", "ok": False, "error": "BadOrigin"})
    assert failed.endswith("(BadOrigin). Run: lnl up --real")


# -- 3a. gh retries GitHub network errors twice, then says to check the connection ------------

TLS = "error connecting to api.github.com: net/http: TLS handshake timeout"


def scripted(*results):
    """A fake subprocess.run returning (returncode, stderr) in turn; records each call."""
    calls: list[list[str]] = []
    it = iter(results)

    def run(cmd, **_kw):
        calls.append(cmd)
        r = next(it)
        if r == "timeout":
            raise subprocess.TimeoutExpired(cmd, 1)
        code, err = r
        return subprocess.CompletedProcess(cmd, code, "[]" if code == 0 else "", err)

    return run, calls


@pytest.fixture
def gh_exe(monkeypatch):
    monkeypatch.setattr(real.shutil, "which", lambda _n: "gh")


def test_a_transient_tls_timeout_is_retried(gh_exe) -> None:
    run, calls = scripted((1, TLS), (1, TLS), (0, ""))
    waits: list[float] = []
    gh = real.make_gh(run=run, sleep=waits.append)
    assert gh(["codespace", "list", "--repo", "o/r"]) == "[]"
    assert len(calls) == 3 and waits == list(real.NETWORK_BACKOFF)


def test_still_failing_says_check_your_internet_connection(gh_exe) -> None:
    run, calls = scripted((1, TLS), "timeout", (1, TLS))
    gh = real.make_gh(run=run, sleep=lambda _s: None)
    with pytest.raises(real.RealModeError) as e:
        gh(["codespace", "list", "--repo", "o/r"])
    assert len(calls) == 3
    assert "couldn't reach GitHub (3 tries)" in str(e.value)
    assert str(e.value).endswith("check your internet connection")


def test_create_and_delete_are_never_repeated(gh_exe) -> None:
    for verb in ("create", "delete"):
        run, calls = scripted((1, TLS))
        gh = real.make_gh(run=run, sleep=lambda _s: None)
        with pytest.raises(real.RealModeError, match="check your internet connection"):
            gh(["codespace", verb, "--repo", "o/r"])
        assert len(calls) == 1


def test_other_errors_fail_at_once(gh_exe) -> None:
    run, calls = scripted((1, "HTTP 404: Not Found"))
    gh = real.make_gh(run=run, sleep=lambda _s: None)
    with pytest.raises(real.RealModeError, match="404"):
        gh(["codespace", "list"])
    assert len(calls) == 1


# -- 3b. after a resume or create was requested, a failure stops the codespace again ----------


class FlakyAfterStart(FakeGh):
    """The resume request goes through, then GitHub can't be reached for a while."""

    def __init__(self, *a, fail_after_start: int = 99, **kw) -> None:
        super().__init__(*a, **kw)
        self.started = False
        self.fail_left = fail_after_start

    def __call__(self, args):
        if self.started and args[:2] == ["codespace", "list"] and self.fail_left:
            self.fail_left -= 1
            self.calls.append(args)
            raise real.RealModeError(f"`gh codespace list` couldn't reach GitHub: {TLS}")
        out = super().__call__(args)
        if args[:3] == ["api", "-X", "POST"]:
            self.started = True
        return out


STOPPED = [{"name": "lnl-real-x", "displayName": "lnl-real", "state": "Shutdown",
            "machineName": "basicLinux32gb"}]  # fmt: skip


def test_failure_after_resume_stops_the_codespace_and_says_so(tmp_path, forwarder) -> None:
    gh = FlakyAfterStart(codespaces=[dict(c) for c in STOPPED], fail_after_start=1)
    said: list[str] = []
    with pytest.raises(real.RealModeError) as e:
        real.up(tmp_path, gh=gh, exe="gh", port_free=free, say=said.append)
    assert gh.did("codespace", "stop")  # stopped again
    assert gh.codespaces[0]["state"] == "Shutdown"
    assert "Stopped codespace lnl-real-x again, so it isn't left running." in str(e.value)
    assert "TLS handshake timeout" in str(e.value)
    assert real.read_state(tmp_path) is None
    assert any(s.startswith("resuming codespace") for s in said)


def test_when_even_the_stop_fails_it_says_how_to_stop_it(tmp_path, forwarder) -> None:
    gh = FlakyAfterStart(codespaces=[dict(c) for c in STOPPED])

    def no_stop(args):
        if args[:2] == ["codespace", "stop"]:
            raise real.RealModeError("`gh codespace stop` couldn't reach GitHub")
        return FlakyAfterStart.__call__(gh, args)

    with pytest.raises(real.RealModeError) as e:
        real.up(tmp_path, gh=no_stop, exe="gh", port_free=free)
    assert "Couldn't stop codespace lnl-real-x" in str(e.value)
    assert "lnl down --real" in str(e.value)


def test_a_codespace_that_was_already_running_is_left_alone(tmp_path, forwarder) -> None:
    running = [dict(STOPPED[0], state="Available")]
    gh = FakeGh(codespaces=running)

    def flaky(args):
        if args[:2] == ["codespace", "list"] and gh.did("codespace", "list"):
            raise real.RealModeError("`gh codespace list` couldn't reach GitHub")
        return gh(args)

    with pytest.raises(real.RealModeError) as e:
        real.up(tmp_path, gh=flaky, exe="gh", port_free=free)
    assert not gh.did("codespace", "stop")  # we didn't start it, so we don't stop it
    assert "Stopped codespace" not in str(e.value)


def test_ctrl_c_after_resume_still_stops_it(tmp_path, forwarder, monkeypatch) -> None:
    gh = FakeGh(codespaces=[dict(c) for c in STOPPED])

    def interrupted(*_a, **_k):
        raise KeyboardInterrupt

    monkeypatch.setattr(real, "wait_available", interrupted)
    with pytest.raises(KeyboardInterrupt):
        real.up(tmp_path, gh=gh, exe="gh", port_free=free)
    assert gh.did("codespace", "stop")
