"""The Commitments pallet on Lite (Phase 8 B; pallets/commitments at subtensor 24e1fc7b).

What subnets use it for: a miner or validator publishes a short record (an endpoint, a
model id, a hash) on a subnet, in the clear or timelock-encrypted to a drand round that the
chain later reveals. Two kinds, both ported:

- **legacy** `set_commitment(netuid, info)`, signed by the hotkey: `CommitmentOf`,
  `RevealedCommitments`, `LastCommitment`;
- **channel** `set_commitment_to(netuid, mecid, channel, hotkey, info, max_burn)`, signed by
  the hotkey's coldkey: `ChannelCommitmentOf`, `ChannelRevealedCommitments`, one record per
  (mechanism, hotkey, channel).

The checks run in the pallet's order with its error names. The runtime's configuration:
at most 3 fields, a 3100-byte space allowance per account per epoch (each commitment counts
at least 100), and no deposit (both deposits are 0 on this runtime). A timelocked field is
revealed by the first block that has its drand pulse, as `on_initialize` does: its plaintext
goes to the revealed list (the last 10 are kept), and the field leaves the record.

Not ported: commitment burns (`CommitBurnConfig`; off unless a subnet owner turns them on),
which Lite refuses with a pointer to Real mode; and the coldkey-swap and purge migrations.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

MAX_FIELDS = 3  # runtime MaxCommitFieldsInner
MAX_SPACE = 3100  # DefaultMaxSpace
MIN_USED_SPACE = 100
MAX_REVEALS = 10
GLOBAL_MAX_SUBNET_COUNT = 4096  # storage index = mecid * 4096 + netuid
HASH_VARIANTS = ("BlakeTwo256", "Sha256", "Keccak256", "ShaThree256")


class CommitError(Exception):
    """A pallet error, by its pallet name (the chain raises the same name)."""

    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.name = name


def _hex(v: Any) -> str:
    if isinstance(v, (bytes, bytearray, memoryview)):
        return "0x" + bytes(v).hex()
    if isinstance(v, str):
        return v if v.startswith("0x") else "0x" + v.encode().hex()
    if isinstance(v, (list, tuple)):
        return "0x" + bytes(int(b) for b in v).hex()
    raise CommitError("TooManyFieldsInCommitmentInfo")  # not a byte string: malformed


def _bytes_of(h: str) -> bytes:
    return bytes.fromhex(h.removeprefix("0x"))


def normalize_field(entry: Any) -> Any:
    """One `Data` field as the SDK decodes it from the chain: "None" / "ResetBondsFlag", or
    {"RawN": "0x.."}, {"BigRaw": "0x.."}, {"Sha256": "0x.."}, {"TimelockEncrypted":
    {"encrypted": "0x..", "reveal_round": n}}."""
    if isinstance(entry, str):
        if entry in ("None", "ResetBondsFlag"):
            return entry
        raise CommitError("TooManyFieldsInCommitmentInfo")
    if not isinstance(entry, dict) or len(entry) != 1:
        raise CommitError("TooManyFieldsInCommitmentInfo")
    ((variant, value),) = entry.items()
    if variant in ("None", "ResetBondsFlag"):
        return variant
    if variant in ("TimelockEncrypted", "TimelockRevealFailed"):
        return {variant: {"encrypted": _hex(value["encrypted"]),
                          "reveal_round": int(value["reveal_round"])}}  # fmt: skip
    data = _hex(value)
    n = len(_bytes_of(data))
    if variant == "Raw" or (variant.startswith("Raw") and variant != "Raw"):
        if n > 128:
            raise CommitError("TooManyFieldsInCommitmentInfo")
        return {f"Raw{n}": data}
    if variant == "BigRaw":
        if n > 512:
            raise CommitError("TooManyFieldsInCommitmentInfo")
        return {"BigRaw": data}
    if variant in HASH_VARIANTS and n == 32:
        return {variant: data}
    raise CommitError("TooManyFieldsInCommitmentInfo")


def len_for_rate_limit(entry: Any) -> int:
    """types.rs Data::len_for_rate_limit."""
    if isinstance(entry, str):
        return 0
    ((variant, value),) = entry.items()
    if variant in ("TimelockEncrypted", "TimelockRevealFailed"):
        return len(_bytes_of(value["encrypted"]))
    return len(_bytes_of(value))


def _variant(entry: Any) -> str:
    return entry if isinstance(entry, str) else next(iter(entry))


@dataclass
class Commitments:
    # legacy: (netuid, hotkey) -> {"info": {"fields": [...]}, "block": n, "deposit": 0}
    of: dict[tuple[int, str], dict] = field(default_factory=dict)
    revealed: dict[tuple[int, str], list[tuple[str, int]]] = field(default_factory=dict)
    last: dict[tuple[int, str], int] = field(default_factory=dict)
    used: dict[tuple, tuple[int, int]] = field(default_factory=dict)  # key -> (epoch, used)
    timelocked: set[tuple] = field(default_factory=set)  # legacy (netuid, who) and channel keys
    bonds_reset: dict[tuple[int, str], int] = field(default_factory=dict)  # LastBondsReset
    # channel: (storage index, hotkey, channel) -> registration, revealed list
    channel_of: dict[tuple[int, str, int], dict] = field(default_factory=dict)
    channel_revealed: dict[tuple[int, str, int], list[tuple[str, int]]] = field(
        default_factory=dict
    )
    channel_last: dict[tuple[int, str, int], int] = field(default_factory=dict)

    # -- shared field checks (set_commitment and put_channel_commitment) -----------------
    @staticmethod
    def _fields(info: Any, *, channel: bool) -> list:
        fields = [normalize_field(f) for f in list((info or {}).get("fields") or [])]
        if len(fields) > MAX_FIELDS:
            raise CommitError("TooManyFieldsInCommitmentInfo")
        if any(_variant(f) == "TimelockRevealFailed" for f in fields):
            raise CommitError("TimelockRevealFailedNotAllowed")
        if channel and any(_variant(f) == "ResetBondsFlag" for f in fields):
            raise CommitError("AccountNotAllowedCommit")
        return fields

    def _use_space(self, key: tuple, epoch: int, fields: list) -> None:
        required = max(sum(len_for_rate_limit(f) for f in fields), MIN_USED_SPACE)
        last_epoch, used = self.used.get(key, (epoch, 0))
        if last_epoch != epoch:
            used = 0
        if used + required > MAX_SPACE:
            raise CommitError("SpaceLimitExceeded")
        self.used[key] = (epoch, used + required)

    def has_reset_bonds_flag(self, info: Any) -> bool:
        """lib.rs has_reset_bonds_flag: this commitment carries a ResetBondsFlag field."""
        return any(_variant(f) == "ResetBondsFlag" for f in self._fields(info, channel=False))

    def set_commitment(self, netuid: int, who: str, info: Any, block: int, epoch: int) -> list:
        """lib.rs set_commitment, after CanCommit (the caller checked registration)."""
        fields = self._fields(info, channel=False)
        key = (netuid, who)
        self._use_space(key, epoch, fields)
        if any(_variant(f) == "ResetBondsFlag" for f in fields):
            self.bonds_reset[key] = block
        self.of[key] = {"info": {"fields": fields}, "block": block, "deposit": 0}
        self.last[key] = block
        return self._index(key, fields, netuid, who)

    def set_commitment_to(
        self, netuid: int, mecid: int, channel: int, hotkey: str, info: Any, block: int, epoch: int
    ) -> list:
        """lib.rs set_commitment_to with no burn configured, then put_channel_commitment."""
        fields = self._fields(info, channel=True)
        key = (mecid * GLOBAL_MAX_SUBNET_COUNT + netuid, hotkey, int(channel))
        self._use_space(("channel", *key), epoch, fields)
        self.channel_of[key] = {"info": {"fields": fields}, "block": block, "deposit": 0}
        self.channel_last[key] = block
        burned = {"netuid": netuid, "mecid": mecid, "channel": channel, "hotkey": hotkey,
                  "tao": 0, "alpha_recycled": 0, "new_price": 0, "seq": 0}  # fmt: skip
        return [
            *self._index(("channel", *key), fields, netuid, hotkey),
            ("CommitmentBurned", burned),
        ]

    def _index(self, key: tuple, fields: list, netuid: int, who: str) -> list:
        timelock = next((f for f in fields if _variant(f) == "TimelockEncrypted"), None)
        if timelock is not None:
            self.timelocked.add(key)
            rnd = timelock["TimelockEncrypted"]["reveal_round"]
            return [("TimelockCommitment", {"netuid": netuid, "who": who, "reveal_round": rnd})]
        self.timelocked.discard(key)
        return [("Commitment", {"netuid": netuid, "who": who})]

    # -- the per-block reveal (on_initialize) -------------------------------------------
    def rounds_needed(self) -> set[int]:
        return {
            f["TimelockEncrypted"]["reveal_round"]
            for key in self.timelocked
            for f in self._record(key)["info"]["fields"]
            if _variant(f) == "TimelockEncrypted"
        }

    def _record(self, key: tuple) -> dict:
        rec = self.channel_of.get(key[1:]) if key[0] == "channel" else self.of.get(key)
        return rec or {"info": {"fields": []}}

    def reveal(self, block: int, pulses: dict[int, str], decrypt) -> list:
        """reveal_timelocked_commitments (and the channel twin): every field whose round has
        a pulse is decrypted; a failure leaves a TimelockRevealFailed field behind."""
        events: list = []
        for key in sorted(self.timelocked, key=str):
            channel = key[0] == "channel"
            store = self.channel_of if channel else self.of
            rkey = key[1:] if channel else key
            rec = store.get(rkey)
            if rec is None:
                self.timelocked.discard(key)
                continue
            remain, plain, pending, mutated = [], [], False, False
            for f in rec["info"]["fields"]:
                if _variant(f) != "TimelockEncrypted":
                    remain.append(f)
                    continue
                v = f["TimelockEncrypted"]
                sig = pulses.get(v["reveal_round"])
                if sig is None:
                    remain.append(f)
                    pending = True
                    continue
                mutated = True
                out = decrypt(_bytes_of(v["encrypted"]), v["reveal_round"], sig)
                if out:
                    plain.append(out)
                else:
                    remain.append({"TimelockRevealFailed": dict(v)})
            if not mutated:
                if not pending:
                    self.timelocked.discard(key)
                continue
            if plain:
                into = self.channel_revealed if channel else self.revealed
                history = into.setdefault(rkey, [])
                history.extend(("0x" + p.hex(), block) for p in plain)
                del history[: max(0, len(history) - MAX_REVEALS)]
                who = rkey[1]
                events += [("CommitmentRevealed", {"netuid": rkey[0] % GLOBAL_MAX_SUBNET_COUNT,
                                                   "who": who})] * len(plain)  # fmt: skip
            if remain:
                rec["info"]["fields"] = remain
                if not pending:
                    self.timelocked.discard(key)
            else:
                del store[rkey]
                self.timelocked.discard(key)
        return events

    # -- reads --------------------------------------------------------------------------
    def read(self, item: str, p: list) -> Any:
        if item == "CommitmentOf":
            return self.of.get((int(p[0]), p[1]))
        if item == "RevealedCommitments":
            return [list(e) for e in self.revealed.get((int(p[0]), p[1]), [])] or None
        if item == "LastCommitment":
            return self.last.get((int(p[0]), p[1]))
        if item == "LastBondsReset":
            return self.bonds_reset.get((int(p[0]), p[1]))
        if item == "MaxSpace":
            return MAX_SPACE
        if item == "UsedSpaceOf":
            e, u = self.used.get((int(p[0]), p[1]), (0, 0))
            return {"last_epoch": e, "used_space": u} if (int(p[0]), p[1]) in self.used else None
        if item in ("ChannelCommitmentOf", "ChannelRevealedCommitments", "ChannelLastCommitment"):
            key = (int(p[0]), p[1], int(p[2]))
            if item == "ChannelCommitmentOf":
                return self.channel_of.get(key)
            if item == "ChannelLastCommitment":
                return self.channel_last.get(key)
            return [list(e) for e in self.channel_revealed.get(key, [])] or None
        if item == "CommitBurnConfig":
            return None  # no burns on Lite (see the module docstring)
        if item == "TimelockedIndex":
            return sorted([list(k) for k in self.timelocked if k[0] != "channel"], key=str)
        return None

    def read_map(self, item: str, p: list) -> list | None:
        netuid = int(p[0]) if p else None
        if item == "CommitmentOf":
            return [[who, rec] for (n, who), rec in sorted(self.of.items()) if n == netuid]
        if item == "RevealedCommitments":
            return [
                [who, [list(e) for e in hist]]
                for (n, who), hist in sorted(self.revealed.items())
                if n == netuid
            ]
        return None
