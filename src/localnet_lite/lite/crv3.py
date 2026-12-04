"""Commit-reveal weights (CRV3, drand timelock) for Lite: the runtime's rules, our code.

Ported from the subtensor source the official localnet image was built from (24e1fc7b,
DECISIONS D18):
- subnets/weights.rs `internal_commit_timelocked_weights` (the commit's checks, in order);
- coinbase/reveal_commits.rs `reveal_crv3_commits_for_subnet` (each block, before the
  epoch: commits made `reveal_period` epochs ago are decrypted with the drand pulse of
  their round and applied through the normal set-weights path; a commit whose pulse
  hasn't arrived waits and is retried every block of its reveal epoch).

The only thing Lite can't do by itself is what the chain's drand pallet does: fetch the
beacon's signature for a round from the drand network (quicknet), so a reveal needs the
internet, on Lite as on the official localnet. Decryption uses bittensor-core (the SDK's
own native part), loaded only when a commit is revealed: lnl-state stays stdlib-only
otherwise. Everything here except DrandBackend is stdlib and deterministic.
"""

from __future__ import annotations

import hashlib
import struct
import time
from collections.abc import Callable

QUICKNET_GENESIS = 1_692_803_367  # drand quicknet, as the SDK and the drand pallet use
QUICKNET_PERIOD = 3
COMMIT_REVEAL_VERSION = 4  # DefaultCommitRevealWeightsVersion
MAX_COMMITS_PER_HOTKEY = 10  # DEFAULT_MAX_TIMELOCKED_COMMITS_PER_HOTKEY
YUMA_COMMIT_SIZE_BYTES = 5000
DEFAULT_REVEAL_PERIOD = 1  # DefaultRevealPeriodEpochs
MIN_REVEAL_PERIOD, MAX_REVEAL_PERIOD = 1, 100  # MIN/MAX_COMMIT_REVEAL_PEROIDS
KEEP_PULSES = 1024


def current_round(now: float | None = None) -> int:
    """The latest published quicknet round, from the clock (no network)."""
    t = time.time() if now is None else now
    return max(1, int((t - QUICKNET_GENESIS) // QUICKNET_PERIOD) + 1)


def blake2_256(data: bytes) -> str:
    return "0x" + hashlib.blake2b(data, digest_size=32).hexdigest()


# -- SCALE, just what the payloads need ---------------------------------------------------


class _Reader:
    def __init__(self, data: bytes) -> None:
        self.data, self.pos = data, 0

    def take(self, n: int) -> bytes:
        if self.pos + n > len(self.data):
            raise ValueError("not enough data")
        out = self.data[self.pos : self.pos + n]
        self.pos += n
        return out

    def compact(self) -> int:
        b0 = self.take(1)[0]
        mode = b0 & 3
        if mode == 0:
            return b0 >> 2
        if mode == 1:
            return (b0 | self.take(1)[0] << 8) >> 2
        if mode == 2:
            return int.from_bytes(bytes([b0]) + self.take(3), "little") >> 2
        n = (b0 >> 2) + 4
        return int.from_bytes(self.take(n), "little")

    def vec_u8(self) -> bytes:
        return self.take(self.compact())

    def vec_u16(self) -> list[int]:
        n = self.compact()
        return [struct.unpack("<H", self.take(2))[0] for _ in range(n)]

    def u64(self) -> int:
        return struct.unpack("<Q", self.take(8))[0]


def compact(n: int) -> bytes:
    if n < 1 << 6:
        return bytes([n << 2])
    if n < 1 << 14:
        return struct.pack("<H", (n << 2) | 1)
    if n < 1 << 30:
        return struct.pack("<I", (n << 2) | 2)
    raw = n.to_bytes((n.bit_length() + 7) // 8, "little")
    return bytes([((len(raw) - 4) << 2) | 3]) + raw


def _legacy(data: bytes) -> tuple[list[int], list[int], int]:
    r = _Reader(data)
    return r.vec_u16(), r.vec_u16(), r.u64()


def decode_payload(data: bytes, who: bytes) -> tuple[list[int], list[int], int] | None:
    """reveal_commits.rs: WeightsTlockPayload {hotkey: Vec<u8>, uids, values, version_key}
    whose hotkey must be the committer, else the legacy {uids, values, version_key}. None
    when the runtime would skip the commit."""
    try:
        r = _Reader(data)
        hotkey, uids, values, key = r.vec_u8(), r.vec_u16(), r.vec_u16(), r.u64()
    except ValueError:
        try:
            return _legacy(data)
        except ValueError:
            return None
    if len(hotkey) >= 32:  # AccountId32::decode reads 32 bytes
        return (uids, values, key) if hotkey[:32] == who else None  # hotkey mismatch: skip
    try:
        return _legacy(data)
    except ValueError:
        return None


# -- SS58 -> the 32-byte account id the payload carries ------------------------------------

_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def account_id(ss58: str) -> bytes:
    n = 0
    for ch in ss58:
        n = n * 58 + _B58.index(ch)
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
    raw = b"\x00" * (len(ss58) - len(ss58.lstrip("1"))) + raw
    prefix_len = 1 if raw[0] < 64 else 2
    return raw[prefix_len : prefix_len + 32]


# -- drand: the part the chain's drand pallet does -----------------------------------------


class DrandBackend:
    """Fetch a quicknet round's signature, and decrypt a stored commit with it.

    Uses bittensor-core, imported on first use. `fetch` returns None (and Lite retries
    later, as the chain does) when the round isn't published yet or there is no network."""

    last_error: str | None = None  # why the last fetch failed; None after a success

    def fetch(self, round_number: int) -> str | None:
        if round_number > current_round():
            return None
        try:
            import bittensor_core

            sig = str(bittensor_core.get_signature_for_round(int(round_number)))
        except Exception as e:  # no network, drand down: try again later, and say why
            self.last_error = f"{type(e).__name__}: {e}".strip()[:160]
            return None
        self.last_error = None
        return sig

    def decrypt(self, commit: bytes, round_number: int, signature: str) -> bytes | None:
        try:
            import bittensor_core

            # The chain stores the bare TLE ciphertext; bittensor-core wants it wrapped as
            # its UserData {encrypted_data: Vec<u8>, reveal_round: u64}.
            wrapped = compact(len(commit)) + commit + struct.pack("<Q", int(round_number))
            return bytes(bittensor_core.decrypt_with_signature(wrapped, signature))
        except Exception:  # malformed ciphertext or wrong signature: the runtime skips it
            return None


Fetch = Callable[[int], "str | None"]
