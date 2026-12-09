"""after_drand_pulse (docs/evidence/pool_flake.md): submit just after a new drand pulse."""

from __future__ import annotations

import asyncio

from localnet_lite.drand_timing import after_drand_pulse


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
