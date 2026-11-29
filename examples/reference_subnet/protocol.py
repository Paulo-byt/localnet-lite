"""Reference subnet protocol: validators send a list to sort; miners return it sorted.

Deliberately trivial work so the reference workload exercises the *chain* and the
v11 networking model (plain HTTP + btauth/1 signed requests), not a model.

Wire: POST /sort, JSON body {"values": [int, ...]}, response {"sorted": [int, ...]}.
Every request carries btauth/1 headers (bittensor.http_auth.sign); the miner verifies
them and only serves hotkeys registered on the subnet.
"""

from __future__ import annotations

import json
import random

PATH = "/sort"
CHALLENGE_LEN = 32
TIMEOUT_S = 2.0


def make_challenge(rng: random.Random) -> list[int]:
    return [rng.randint(-1000, 1000) for _ in range(CHALLENGE_LEN)]


def encode(obj: dict) -> bytes:
    return json.dumps(obj, separators=(",", ":")).encode()


def solve(values: list[int]) -> list[int]:
    return sorted(values)


def score(challenge: list[int], answer: list[int] | None, latency_s: float) -> float:
    """1.0 for a correct, instant answer, decaying linearly to 0.1 at TIMEOUT_S; 0 if wrong."""
    if answer != sorted(challenge):
        return 0.0
    return max(0.1, 1.0 - latency_s / TIMEOUT_S)
