"""after_drand_pulse (docs/evidence/pool_flake.md): submit just after a new drand pulse."""

from __future__ import annotations

import asyncio

from localnet_lite.drand_timing import after_drand_pulse, commit_moment


class FakeChain:
    """LastStoredRound moves to the next round at `pulse_at` seconds on a fake clock."""

    def __init__(self, pulse_at: float | None) -> None:
        self.t, self.pulse_at, self.reads = 0.0, pulse_at, 0

    async def query(self, item) -> int:
        assert item == "LastStoredRound"
        self.reads += 1
        return 1001 if self.pulse_at is not None and self.t >= self.pulse_at else 1000

    async def sleep(self, s: float) -> None:
        self.t += s

    def clock(self) -> float:
        return self.t


def run(chain: FakeChain) -> bool:
    return asyncio.run(
        after_drand_pulse(chain, "LastStoredRound", sleep=chain.sleep, clock=chain.clock)
    )


def test_returns_just_after_the_round_moves() -> None:
    c = FakeChain(pulse_at=1.25)
    assert run(c) is True
    assert 1.25 <= c.t < 1.25 + 0.1 + 1e-9  # within one poll of the pulse


def test_gives_up_after_two_periods_and_lets_the_caller_submit() -> None:
    c = FakeChain(pulse_at=None)
    assert run(c) is False
    assert 6.0 <= c.t < 6.2


class FakeEpochs:
    """0.25 s blocks, a pulse every 3 s, tempo 10 (epochs at blocks 0, 10, 20, ...)."""

    def __init__(self, start: float) -> None:
        self.t = start

    async def block(self) -> int:
        return int(self.t / 0.25)

    async def query(self, item, params=None) -> int:
        head = int(self.t / 0.25)
        return {
            "round": int(self.t // 3),
            "last_epoch": head - head % 10,
            "tempo": 10,
        }[item]

    async def sleep(self, s: float) -> None:
        self.t += s

    def clock(self) -> float:
        return self.t


ITEMS = {"round": "round", "last_epoch": "last_epoch", "tempo": "tempo"}


def moment(chain: FakeEpochs) -> bool:
    return asyncio.run(commit_moment(chain, 2, ITEMS, sleep=chain.sleep, clock=chain.clock))


def test_commit_moment_is_just_after_a_pulse_and_not_just_before_an_epoch() -> None:
    from localnet_lite.drand_timing import TOO_CLOSE_TO_EPOCH

    seen = set()
    for start in [i * 0.05 for i in range(200)]:  # many starting times, every epoch place
        c = FakeEpochs(start)
        assert moment(c) == int(c.t / 0.25)
        head = int(c.t / 0.25)
        left = 10 - head % 10
        assert not TOO_CLOSE_TO_EPOCH[0] <= left <= TOO_CLOSE_TO_EPOCH[1]
        assert c.t % 3 < 0.1 + 1e-9  # within one poll of the pulse
        seen.add(left)
    assert len(seen) >= 2  # it does not always pick the same place


def test_commit_moment_gives_up_after_its_tries() -> None:
    class AlwaysTooClose(FakeEpochs):
        async def query(self, item, params=None) -> int:
            if item == "last_epoch":
                return int(self.t / 0.25) - 8  # always 2 blocks before the epoch
            return await super().query(item, params)

    c = AlwaysTooClose(0.0)
    found = asyncio.run(commit_moment(c, 2, ITEMS, tries=2, sleep=c.sleep, clock=c.clock))
    assert found is None and 6.0 <= c.t < 6.2  # two pulses waited for, then submit anyway
