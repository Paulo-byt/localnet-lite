"""Real mode's weight commits (commit-reveal on): rejected before inclusion means nothing
landed, so the runner retries at the next good moment and records it as a recovered flake;
any other error is a real one and isn't retried (docs/evidence/pool_flake.md, D25)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

pytest.importorskip("bittensor")

import bittensor as bt

from localnet_lite import runner as runner_mod
from localnet_lite.runner import Runner, StepResult
from localnet_lite.scenario import SetWeights, load

ROOT = Path(__file__).resolve().parents[1]
S = bt.storage.SubtensorModule


class FakeReal:
    """Answers the reads the weights step makes; `results` are what execute returns."""

    def __init__(self, results: list, commit_reveal: bool = True) -> None:
        self.results, self.cr, self.executed = list(results), commit_reveal, 0

    async def query(self, item, params=None, block=None):
        if item == S.CommitRevealWeightsEnabled:
            return self.cr
        if item == S.WeightsSetRateLimit:
            return 0
        if item == S.LastUpdate:
            return [0, 0]
        raise AssertionError(item)

    async def block(self) -> int:
        return 500

    async def execute(self, intent, wallet):
        self.executed += 1
        r = self.results.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def result(ok: bool, name: str | None = None, message: str = "") -> bt.ExtrinsicResult:
    err = None if ok else bt.ChainError(message or name or "", name)
    return bt.ExtrinsicResult(
        success=ok, message="Success" if ok else message, block_hash="0x01",
        extrinsic_id="501-1", fee=None, events=[], error=err,
    )  # fmt: skip


def run_step(client: FakeReal, monkeypatch) -> StepResult:
    moments = []

    async def moment(c, netuid):
        moments.append(netuid)
        return 0

    monkeypatch.setattr(runner_mod, "commit_moment", moment)
    r = Runner(client, load(ROOT / "scenarios" / "commit_reveal.yaml"), "real", "fake")
    r.result.netuid = 2

    async def uid(role):
        return {"owner": 0, "miner": 1}[role]

    r._uid = uid
    res = StepResult(6, "set_weights", "owner", "x", None, True)
    step = SetWeights(action="set_weights", as_="owner", weights={"miner": 1.0})
    asyncio.run(r._set_weights(res, step, r.wallets["owner"], "owner"))
    res.moments = moments
    return res


def test_a_commit_rejected_before_inclusion_is_retried(monkeypatch) -> None:
    c = FakeReal([result(False, "InvalidRevealRound", "older than the stored round"),
                  result(True)])  # fmt: skip
    res = run_step(c, monkeypatch)
    assert res.success and res.attempts == 2 and c.executed == 2
    assert res.retry_errors and "InvalidRevealRound" in res.retry_errors[0]
    assert len(res.moments) == 2  # a fresh moment before each try


def test_the_pool_flake_raised_is_retried_too(monkeypatch) -> None:
    flake = bt.ChainError("The pool marked the extrinsic invalid after submission", None)
    res = run_step(FakeReal([flake, result(True)]), monkeypatch)
    assert res.success and res.attempts == 2


def test_a_real_error_is_not_retried_and_retries_are_bounded(monkeypatch) -> None:
    c = FakeReal([result(False, "NeuronNoValidatorPermit", "no permit")])
    res = run_step(c, monkeypatch)
    assert not res.success and res.attempts == 1 and c.executed == 1
    always = [result(False, "InvalidRevealRound", "behind")] * 5
    c = FakeReal(always)
    res = run_step(c, monkeypatch)
    assert not res.success and c.executed == runner_mod.WEIGHT_COMMIT_ATTEMPTS


def test_without_commit_reveal_nothing_waits_or_retries(monkeypatch) -> None:
    c = FakeReal([result(False, "InvalidRevealRound", "x")], commit_reveal=False)
    res = run_step(c, monkeypatch)
    assert not res.success and c.executed == 1 and res.moments == []
