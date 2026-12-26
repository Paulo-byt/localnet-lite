"""The Lite chain's state and rules (docs/LITE_CHAIN_SPEC.md §3, §5-7).

Pure Python, synchronous and deterministic; no bittensor import. lnl-state (server.py) runs
one `Chain` on a single event loop, so every op is atomic.

Fidelity: each transaction's checks follow the official pallet's order and use its exact
error names (pallets/subtensor and admin-utils, read at the captured runtime, spec 602, the
official localnet v602 image); the function each check mirrors is named in its docstring.
Values default from the capture of the official localnet (defaults.py). The epoch is Yuma,
ported from the runtime (yuma.py, D12, D24); the coinbase and pools are ported too (D21).
"""

from __future__ import annotations

import contextlib
import hashlib
import ipaddress
import math
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from . import crv3, fixed, mechanisms, pool, prices, yuma
from .commitments import GLOBAL_MAX_SUBNET_COUNT, CommitError, Commitments
from .defaults import GENESIS_POOLS, GENESIS_SUBNET_PARAMS, Defaults
from .mlkem import encapsulation_key

U16_MAX = 65535
EXTRINSIC_INDEX = 2  # real blocks carry two inherents (timestamp, ...) before extrinsics
# Bounded so memory stays flat however long Lite runs (readiness A5): timestamps of the
# last RECENT_BLOCKS blocks, and the last RECENT_RESULTS transaction results (find_extrinsic
# looks a result up right after submitting it).
RECENT_BLOCKS = 4096
RECENT_RESULTS = 4096
# The epoch's activity window is factor x tempo / 1000 blocks (utils/misc.rs
# get_activity_cutoff_blocks); the stored ActivityCutoff (5000) is legacy and ignored.
# 13889 is the runtime default (subtensor docs, hyperparameters/activity-cutoff-factor);
# the capture recorded its bounds (1000..50000). Found by `lnl parity` (D10).
ACTIVITY_CUTOFF_FACTOR_MILLI = 13_889
EPOCH_LOG = 4  # epochs per subnet `lnl why` can explain
LITE_EPOCH = "Lite's own epoch: the exact inputs and intermediates it used"

# Coinbase (run_coinbase.rs, subnets/emission_weights.rs at v602; D12). Emission weights
# are u64 parts of u64::MAX: owner = InitialSubnetOwnerCut (11796/65535, about 18%), the
# validator slot is half of the rest, and the miner slot absorbs the rounding.
DEFAULT_BLOCK_EMISSION = 1_000_000_000  # rao of alpha per block, before halvings
OWNER_EMISSION = 11_796 * fixed.U64_MAX // 65_535
VALIDATOR_EMISSION = (fixed.U64_MAX - OWNER_EMISSION) // 2
MINER_EMISSION = fixed.U64_MAX - OWNER_EMISSION - VALIDATOR_EMISSION
# emit_to_subnets' slots [burn, recycle, owner, validator, miner, gamma] with the
# localnet defaults (default_emission_weights; no gamma shares).
EMISSION_SPLIT = (0, 0, OWNER_EMISSION, VALIDATOR_EMISSION, MINER_EMISSION, 0)


def apportion_largest_remainder(shares: tuple[int, ...] | list[int], budget: int) -> list[int]:
    """run_coinbase.rs `apportion_largest_remainder` (subtensor #3490, v602): `budget` rao
    split across `shares` by largest remainder (ties: larger share, then lower index).
    Zero shares get nothing; the payouts sum to `budget` whenever any share is non-zero."""
    payouts = [0] * len(shares)
    total = sum(shares)
    if total == 0 or budget == 0:
        return payouts
    remainders = []
    for idx, share in enumerate(shares):
        if share == 0:
            continue
        payouts[idx], rem = divmod(share * budget, total)
        if rem:
            remainders.append((idx, rem, share))
    leftover = budget - sum(payouts)
    remainders.sort(key=lambda r: (-r[1], -r[2], r[0]))
    for idx, _, _ in remainders[:leftover]:
        payouts[idx] += 1
    return payouts


# Pool validation (extensions/subtensor.rs at v602). A call the transaction extension refuses
# is never included: the node answers InvalidTransaction::Custom(code), and the SDK names it
# from that code. The code comes from From<Error<T>> for CustomTransactionError
# (common/src/transaction_error.rs); every other pallet error becomes BadRequest (255).
WEIGHT_GUARDED_CALLS = frozenset(
    {
        "set_mechanism_weights",
        "commit_timelocked_weights",
        "commit_timelocked_mechanism_weights",
    }
)
NULL_UID_BUDGET = 2_500  # subnets/mechanism.rs TOTAL_NULL_WEIGHT_BUDGET
MAX_CRV3_COMMIT_SIZE_BYTES = 32 * 1024
BAD_REQUEST = 255
CUSTOM_TRANSACTION_ERROR = {
    "ColdkeySwapAnnounced": 0,
    "AmountTooLow": 1,
    "NotEnoughStakeToSetWeights": 1,
    "NotEnoughBalanceToStake": 2,
    "SubnetNotExists": 3,
    "HotKeyAccountNotExists": 4,
    "NotEnoughStakeToWithdraw": 5,
    "CommittingWeightsTooFast": 6,
    "SettingWeightsTooFast": 6,
    "NetworkTxRateLimitExceeded": 6,
    "InsufficientLiquidity": 7,
    "SlippageTooHigh": 8,
    "TransferDisallowed": 9,
    "HotKeyNotRegisteredInNetwork": 10,
    "InvalidIpAddress": 11,
    "ServingRateLimitExceeded": 12,
    "InvalidPort": 13,
    "InvalidRevealRound": 15,
    "NoWeightsCommitFound": 16,
    "RevealTooEarly": 17,
    "InputLengthsUnequal": 18,
    "HotKeyNotRegisteredInSubNet": 19,
    "EvmKeyAssociateRateLimitExceeded": 20,
    "ColdkeySwapDisputed": 21,
    "NonAssociatedColdKey": 25,
    "DelegateTakeTooLow": 26,
    "DelegateTakeTooHigh": 27,
}


def _pool_rejection(call: str, error: str) -> dict:
    """A submission the pool refused: no block, fee, nonce or events. `error_name` is the
    pallet error the guard raised; `custom_code` is what the node reports for it."""
    code = CUSTOM_TRANSACTION_ERROR.get(error, BAD_REQUEST)
    return {
        "success": False,
        "pool_rejected": True,
        "error_name": error,
        "custom_code": code,
        "message": f"Invalid Transaction: Custom error: {code} ({error})",
        "block": None,
        "block_hash": None,
        "extrinsic_id": None,
        "extrinsic_hash": None,
        "fee_rao": None,
        "events": [],
        "call": call,
    }


_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def _account_order(n: Neuron) -> tuple:
    """A hotkey's place in an AccountId-keyed BTreeMap: its 32 public-key bytes, read from
    the SS58 address (one-byte network prefix). Names that aren't SS58 sort after, by name."""
    try:
        v = 0
        for ch in n.hotkey:
            v = v * 58 + _B58.index(ch)
        raw = v.to_bytes(35, "big")
        return (0, raw[1:33])
    except (ValueError, OverflowError):
        return (1, n.hotkey.encode())


def block_emission(issuance: int) -> int:
    """block_emission.rs get_block_emission_for_issuance: halves each time issuance passes
    another half of the remaining 21M supply (10.5M TAO first). Locally it stays at 1 alpha
    per block: 10.5M blocks would take a month of 0.25 s blocks."""
    half = 10_500_000_000_000_000
    if issuance >= 2 * half:
        return 0
    residual = math.floor(math.log2(1 / (1 - issuance / (2 * half))))
    return DEFAULT_BLOCK_EMISSION >> residual


# The public Substrate development accounts (sr25519 //Name; secrets are public).
DEV_COLDKEYS = {
    "alice": "5GrwvaEF5zXb26Fz9rcQpDWS57CtERHpNehXCPcNoHGKutQY",
    "bob": "5FHneW46xGXgs5mUiveU4sbTyGBzmstUspZC92UhjJM694ty",
    "charlie": "5FLSigC9HGRKVhB9FiEo4Y3koPsNmBmLJbpXg2mp1hXcS59Y",
    "dave": "5DAAnrj7VHTznn2AWBemMuyBwZWs6FNFjdyVXUeYum3PTXFy",
    "eve": "5HGjWAeFDfFCWPsjFQdVV2Msvz2XtMktvgocEZcCj68kUMaw",
    "ferdie": "5CiPPseXPECbkjWCa6MnjNokrgYjMqmKndv2rSnekmSK2DjL",
}
SUDO = DEV_COLDKEYS["alice"]  # as on localnet: //Alice is root
GREEK = "αβγδεζηθικλμνξοπρστυφχψω"


# Swap (pallets/swap at 24e1fc7b; D14). A new subnet's pool holds the lock in TAO and the
# same amount of alpha, with balancer weights 0.5/0.5, for which the balancer is plain
# constant product. The fee is FeeRate/65535 of the input (default 33, about 0.05%).
# Not modelled: the runtime's per-block TAO/alpha injection into the pool, which drifts
# the reserves and weights over time (LIMITATIONS.md).
SWAP_FEE_RATE = 33
RAO = 1_000_000_000
MIN_STAKE_RAO = 2_000_000  # DefaultMinStake (capture: InitialMinStake)
DEFAULT_NEURON_BURN_COST = 1_000_000_000  # lib.rs DefaultNeuronBurnCost: 1 TAO


def swap_fee(amount: int) -> int:
    """impls.rs calculate_fee_amount (U64F64 rate, truncated): lite/pool.py."""
    return pool.fee_amount(amount, SWAP_FEE_RATE)


def pool_price_rao(sn) -> int:
    """Rao of TAO per alpha (current_alpha_price): tao_in / alpha_in at equal weights."""
    return sn.tao_in * RAO // sn.alpha_in if sn.alpha_in else 0


def median_alpha_price_bits(subnets) -> int:
    """stake_utils.rs get_median_subnet_alpha_price, as U64F64 bits: the median of the
    non-root subnets' positive alpha prices (the mean of the middle two for an even count);
    1.0 when there are none."""
    one = 1 << 64
    prices_ = sorted(
        (sn.tao_in << 64) // sn.alpha_in
        for sn in subnets
        if sn.netuid != 0 and sn.alpha_in and sn.tao_in
    )
    if not prices_:
        return one
    lo, hi = prices_[(len(prices_) - 1) // 2], prices_[len(prices_) // 2]
    return (lo + hi) // 2


def pool_alpha_for_lock(lock: int, median_bits: int) -> int:
    """subnet.rs do_register_network: the new pool's alpha = floor(lock / median price)."""
    return ((lock << 128) // median_bits) >> 64 if median_bits else 0


def alpha_for_tao(sn, tao: int) -> int:
    """alpha_reserve x (1 - tao_reserve / (tao_reserve + tao)), the balancer's own rounding."""
    return pool.buy_alpha(sn.alpha_in, sn.tao_in, tao)


def tao_for_alpha(sn, alpha: int) -> int:
    return pool.sell_alpha(sn.alpha_in, sn.tao_in, alpha)


def max_tao_in(sn, limit_price_rao: int) -> int:
    """Largest TAO input (fee included) that keeps the price at or below the limit."""
    if limit_price_rao <= pool_price_rao(sn):
        return 0
    target = math.isqrt(sn.tao_in * sn.alpha_in * limit_price_rao // RAO)
    net = max(0, target - sn.tao_in)
    return net * 65_535 // (65_535 - SWAP_FEE_RATE)


def max_alpha_in(sn, limit_price_rao: int) -> int:
    """Largest alpha input (fee included) that keeps the price at or above the limit."""
    if limit_price_rao <= 0:
        return 2**64 - 1
    if limit_price_rao >= pool_price_rao(sn):
        return 0
    target = math.isqrt(sn.tao_in * sn.alpha_in * RAO // limit_price_rao)
    net = max(0, target - sn.alpha_in)
    return net * 65_535 // (65_535 - SWAP_FEE_RATE)


class LiteError(Exception):
    """A chain-side failure, named exactly as the pallet names it."""

    def __init__(self, name: str, detail: str = "") -> None:
        super().__init__(detail or name)
        self.name = name


class Unsupported(LiteError):
    """Something Lite doesn't model yet (raised as NotImplementedError client-side)."""

    def __init__(self, what: str) -> None:
        super().__init__("LiteUnsupported", f"Lite does not support {what} yet")


def _ensure(cond: bool, name: str) -> None:
    if not cond:
        raise LiteError(name)


def _as_bytes(v: Any) -> bytes:
    """A Vec<u8> call argument: bytes over the wire, or a 0x-hex string."""
    if isinstance(v, (bytes, bytearray, memoryview)):
        return bytes(v)
    if isinstance(v, str):
        return bytes.fromhex(v.removeprefix("0x"))
    return bytes(v)


def _hash(*parts: Any) -> str:
    return "0x" + hashlib.blake2b(repr(parts).encode(), digest_size=32).hexdigest()


def _event(module: str, name: str, attributes: Any) -> dict:
    """Decoded event record, shaped like the RPC backend's (capture)."""
    ev = {"module_id": module, "event_id": name, "attributes": attributes}
    return {
        "phase": "ApplyExtrinsic",
        "extrinsic_idx": EXTRINSIC_INDEX,
        "event": ev,
        **ev,
        "topics": [],
    }


def _empty_axon() -> dict:
    return {
        "block": 0,
        "version": 0,
        "ip": 0,
        "port": 0,
        "ip_type": 0,
        "protocol": 0,
        "placeholder1": 0,
        "placeholder2": 0,
    }


@dataclass
class Neuron:
    uid: int
    hotkey: str
    coldkey: str
    registered_at: int
    last_update: int
    axon: dict = field(default_factory=_empty_axon)
    alpha_stake: int = 0  # rao: emissions credited to this hotkey, plus stake added to it
    emission: int = 0  # rao, the last epoch's combined emission (as the runtime stores it)
    incentive: int = 0  # u16 (PerU16)
    dividends: int = 0  # u16
    consensus: int = 0  # u16
    validator_trust: int = 0  # u16
    validator_permit: bool = False
    active: bool = True  # recomputed at each epoch (activity_cutoff)
    # lnl fork: the I64F64 stake a mainnet stand-in holds beyond its alpha (inherited TAO x
    # TaoWeight and fractions); 0 on Lite's own neurons, which have no root stake
    stake_extra_bits: int = 0


@dataclass
class Mechanism:
    """Mechanism 1 and up of a subnet (mechanism 0 lives in Subnet.weights and .bonds and in
    each neuron's fields): its own weights, bonds and last updates, and its last outputs
    (Incentive and ConsensusByMechanism are stored per mechanism; mechanism.rs)."""

    weights: dict[int, list[tuple[int, int]]] = field(default_factory=dict)
    bonds: dict[int, list[tuple[int, int]]] = field(default_factory=dict)
    last_update: dict[int, int] = field(default_factory=dict)  # uid -> block
    incentive: dict[int, int] = field(default_factory=dict)  # uid -> u16
    consensus: dict[int, int] = field(default_factory=dict)  # uid -> u16


@dataclass
class Subnet:
    netuid: int
    owner_coldkey: str
    owner_hotkey: str
    registered_at: int
    name: str
    symbol: str
    params: dict[str, Any]
    locked: int
    neurons: list[Neuron] = field(default_factory=list)
    weights: dict[int, list[tuple[int, int]]] = field(default_factory=dict)
    bonds: dict[int, list[tuple[int, int]]] = field(default_factory=dict)  # u16, col-max-upscaled
    last_epoch: int = 0  # LastEpochBlock
    last_step: int = 0  # LastMechansimStepBlock (bonds masking)
    first_emission: int | None = None
    subtoken_enabled: bool = False
    pending_server: int = 0  # PendingServerEmission (rao)
    pending_validator: int = 0  # PendingValidatorEmission
    pending_owner_cut: int = 0  # PendingOwnerCut
    alpha_out_issued: int = 0  # alpha emitted to participants so far
    tao_in: int = 0  # pool TAO reserve (rao); starts at the lock, as on the real chain
    alpha_in: int = 0  # pool alpha reserve
    stakes: dict[tuple[str, str], int] = field(default_factory=dict)  # (hotkey, coldkey) -> alpha
    epoch_index: int = 0  # SubnetEpochIndex: +1 each time the epoch fires
    moving_price: int = 0  # SubnetMovingPrice (I96F32 bits): the emission-share EMA
    protocol_alpha: int = 0  # SubnetProtocolAlpha: alpha the coinbase bought with excess TAO
    excess_tao: int = 0  # SubnetExcessTao: this block's excess TAO that bought alpha
    # TimelockedWeightCommits (mechanism 0): epoch -> [(hotkey, block, commit, reveal round)]
    commits: dict[int, list[tuple[str, int, bytes, int]]] = field(default_factory=dict)
    # the last EPOCH_LOG epochs' exact inputs and hotkeys, for `lnl why` (rows are shared
    # with the live state until they change, so this costs little)
    epoch_log: deque = field(default_factory=lambda: deque(maxlen=EPOCH_LOG))
    # mechanisms 1.. (MechanismCountCurrent > 1); and mechanism 0's own consensus, which the
    # runtime stores apart from the subnet-level, folded Consensus once there are several
    mechs: dict[int, Mechanism] = field(default_factory=dict)
    consensus0: dict[int, int] = field(default_factory=dict)

    def mechanism(self, m: int) -> Mechanism:
        return self.mechs.setdefault(m, Mechanism())

    @property
    def mechanism_count(self) -> int:
        return max(1, int(self.params.get("MechanismCountCurrent") or 1))

    def uid_of(self, hotkey: str) -> int | None:
        return next((n.uid for n in self.neurons if n.hotkey == hotkey), None)

    @property
    def owner_uid(self) -> int | None:
        return self.uid_of(self.owner_hotkey)


class Chain:
    def __init__(
        self,
        defaults: Defaults,
        clock: Callable[[], float] = time.time,
        drand: crv3.DrandBackend | None = None,
    ) -> None:
        self.d = defaults
        self.drand = drand or crv3.DrandBackend()
        self.pulses: OrderedDict[int, str] = OrderedDict()  # Drand.Pulses: round -> signature
        self.head = 0
        self.clock = clock
        self.genesis_ms = int(clock() * 1000)
        self.stamps: deque[int] = deque(maxlen=RECENT_BLOCKS)  # ms of blocks head-len+1..head
        self.free: dict[str, int] = {}
        self.nonces: dict[str, int] = {}
        self.owner_of: dict[str, str] = {}  # hotkey -> coldkey (SubtensorModule.Owner)
        self.subnets: dict[int, Subnet] = {}
        # (block_hash, ext_hash) -> result, oldest first, at most RECENT_RESULTS
        self.results: OrderedDict[tuple[str, str], dict] = OrderedDict()
        self.globals = dict(defaults.globals)
        self.globals.setdefault("CommitRevealWeightsVersion", crv3.COMMIT_REVEAL_VERSION)
        # network lock cost state (B3): NetworkLastLockCost defaults to the minimum lock
        self.globals.setdefault("NetworkMinLockCost", defaults.network_lock_cost_rao)
        self.globals.setdefault("NetworkLastLockCost", self.globals["NetworkMinLockCost"])
        self.globals.setdefault("NetworkLockReductionInterval", prices.LOCK_REDUCTION_INTERVAL)
        self.last_lock_block = 0  # RateLimitKey::NetworkLastRegistered
        self.gate_bar = 0  # EmissionGateBar (U64F64 bits); 0 until first computed
        self.commitments = Commitments()  # the Commitments pallet (lite/commitments.py)
        self.dropped_commits = 0  # weight commits that expired unrevealed (reveal_commits.rs)
        # neurons replaced by a registration into a full subnet (`lnl warp` reports them)
        self.deregistered: deque[dict] = deque(maxlen=RECENT_RESULTS)
        self.fork_info: dict | None = None  # lnl fork: what was loaded (lite/fork.py)
        self.mev_key = encapsulation_key()
        self.genesis = _hash("lnl-genesis", defaults.spec_version)
        self.free[DEV_COLDKEYS["alice"]] = defaults.alice_free_rao
        for name, addr in DEV_COLDKEYS.items():
            if name != "alice":
                self.free[addr] = defaults.dev_free_rao
        for netuid in defaults.netuids_at_genesis:  # localnet ships with 0 (root) and 1
            self._create_subnet(netuid, SUDO, SUDO, lock=0, at=0)

    # -- chain clock --------------------------------------------------------------------
    def block_hash(self, n: int) -> str | None:
        if n < 0 or n > self.head:
            return None
        return self.genesis if n == 0 else _hash("lnl-block", n)

    def header(self, n: int) -> dict:
        return {"number": n, "parentHash": self.block_hash(n - 1) or "0x" + "00" * 32}

    def produce_block(self) -> None:
        self.head += 1
        self.stamps.append(int(self.clock() * 1000))
        for sn in self.subnets.values():  # block_step 1: registration prices decay
            p = sn.params
            p["Burn"] = prices.decayed_burn(
                int(p["Burn"]), int(p.get("MinBurn") or 0), int(p.get("MaxBurn") or prices.U64_MAX),
                int(p.get("BurnHalfLife") or 0), self.head,
            )  # fmt: skip
        # Commitments on_initialize: reveal timelocked commitments whose pulse is in (Lite
        # records only transactions' events, so the reveal events aren't kept)
        self.commitments.reveal(self.head, self.pulses, self.drand.decrypt)
        for sn in self.subnets.values():  # block_step 3: reveal matured weights
            if sn.netuid != 0:
                self._reveal_commits(sn)
        self._tao_side()  # block_step 4: run_coinbase, TAO side (emit_to_subnets)
        for sn in self.subnets.values():  # then the alpha side and the epochs
            self._block_step(sn)
        for sn in self.subnets.values():  # block_step 5: moving prices AFTER their use
            if sn.netuid != 0 and sn.first_emission is not None:
                sn.moving_price = pool.next_moving_price(
                    sn.moving_price,
                    pool.price_bits(sn.alpha_in, sn.tao_in),
                    self.head - (sn.first_emission - 1),
                    int(sn.params.get("EMAPriceHalvingBlocks") or pool.EMA_HALVING_BLOCKS),
                )

    def _tao_side(self) -> None:
        """run_coinbase.rs emit_to_subnets, TAO side (D21). Each block's TAO emission is
        shared by moving price (subnet_emissions.rs get_shares). Of a subnet's share,
        get_subnet_terms injects alpha up to root_proportion x its alpha emission; Lite has
        no root stake, so that cap is 0 and the whole share is excess TAO. inject_and_maybe_swap
        spends it on alpha, fee-free, at any price; the protocol keeps the alpha."""
        emitting = [
            sn
            for sn in self.subnets.values()
            if sn.netuid != 0
            and sn.first_emission is not None
            and sn.subtoken_enabled
            and sn.params.get("NetworkRegistrationAllowed", True)
        ]
        if not emitting:
            return
        shares = pool.emission_shares({sn.netuid: sn.moving_price for sn in emitting})
        if self.gate_bar == 0 or self.head % 360 == 0:  # maybe_update_emission_gate_bar
            self.gate_bar = pool.gate_bar(shares) or self.gate_bar
        shares = pool.gate(shares, self.gate_bar)
        total = block_emission(0)  # 1 TAO a block: the localnet's issuance is far below 10.5M
        for sn in emitting:
            excess = pool.tao_emission(total, shares[sn.netuid])
            sn.excess_tao = 0
            if excess <= 0:
                continue
            bought = pool.buy_alpha(sn.alpha_in, sn.tao_in, excess)
            if bought <= 0:  # ReservesTooLow: the swap fails and the TAO is recycled
                continue
            sn.tao_in += excess
            sn.alpha_in -= bought
            sn.protocol_alpha += bought
            sn.excess_tao = excess

    def network_lock_cost(self) -> int:
        g = self.globals
        return prices.network_lock_cost(
            int(g["NetworkLastLockCost"]), int(g["NetworkMinLockCost"]), self.last_lock_block,
            self.head, int(g["NetworkLockReductionInterval"]),
        )  # fmt: skip

    def timestamp_ms(self, n: int) -> int:
        """Timestamp.set of block n: when Lite produced it. Older than the last RECENT_BLOCKS
        blocks: estimated from the oldest one kept, at the configured block time."""
        if n <= 0:
            return self.genesis_ms
        first = self.head - len(self.stamps) + 1
        if n >= first:
            return self.stamps[n - first]
        oldest = self.stamps[0] if self.stamps else self.genesis_ms
        return max(self.genesis_ms, oldest - int((first - n) * self.d.block_time * 1000))

    def block_number_of(self, block_hash: str) -> int | None:
        if block_hash == self.genesis:
            return 0
        low = max(1, self.head - RECENT_BLOCKS)
        return next(
            (n for n in range(self.head, low - 1, -1) if self.block_hash(n) == block_hash), None
        )

    def op_block(self, number: int | None = None, block_hash: str | None = None) -> dict | None:
        """chain_getBlock as the SDK decodes it (substrate.get_block): the header with its hash,
        the Timestamp.set inherent, then the block's transactions (Lite gives each its own
        block). Lite keeps no state roots or digests (B2): those are fixed placeholders."""
        n = (
            self.head
            if number is None and block_hash is None
            else (int(number) if number is not None else self.block_number_of(block_hash))
        )
        if n is None or n < 0 or n > self.head:
            return None
        h = self.block_hash(n)
        header = {
            **self.header(n),
            "stateRoot": _hash("lnl-state-root", n),
            "extrinsicsRoot": _hash("lnl-extrinsics-root", n),
            "digest": {"logs": []},
            "hash": h,
        }
        now = {"name": "now", "type": "Moment", "value": self.timestamp_ms(n)}
        stamp = {"call": {"call_module": "Timestamp", "call_function": "set", "call_args": [now]}}
        txs = []
        for (bh, _), r in self.results.items():
            if bh == h:
                module, function = r["call"].split(".", 1)
                call = {"call_module": module, "call_function": function, "call_args": []}
                txs.append({"extrinsic_hash": r["extrinsic_hash"], "call": call})
        return {"header": header, "extrinsics": [stamp, *txs]}

    # -- server ops: reads --------------------------------------------------------------
    def op_info(self) -> dict:
        return {
            "head": self.head,
            "finalized": self.head,
            "spec_version": self.d.spec_version,
            "genesis": self.genesis,
        }

    def op_events(self, block_hash: str | None = None) -> list:
        """System.Events of a block as Lite records them: each transaction's events (Lite gives
        every transaction its own block; the last RECENT_RESULTS are kept)."""
        h = block_hash or self.block_hash(self.head)
        return [e for (bh, _), r in self.results.items() if bh == h for e in r["events"]]

    def op_block_hash(self, block: int | None = None) -> str | None:
        return self.block_hash(self.head if block is None else int(block))

    def op_header(self, block: int | None = None) -> dict:
        return self.header(self.head if block is None else int(block))

    def op_nonce(self, address: str) -> int:
        return self.nonces.get(address, 0)

    def op_mev_key(self) -> bytes:
        return self.mev_key

    def op_query(self, module: str, item: str, params: list | None = None) -> Any:
        return self.read(module, item, list(params or []))

    def op_query_map(self, module: str, item: str, params: list | None = None) -> list:
        return self.read_map(module, item, list(params or []))

    def op_exists(self, module: str, item: str, params: list | None = None) -> bool:
        """storage_exists: is the key stored, rather than read back as its default? Lite
        stores per-subnet items only for subnets that exist, and maps only for keys it has
        written; anything that reads as None isn't stored."""
        p = list(params or [])
        if module == "SubtensorModule":
            if item == "Owner":
                return p[0] in self.owner_of
            if p and item not in ("Owner",) and int(p[0]) not in self.subnets:
                return False
        try:
            return self.read(module, item, p) is not None
        except Unsupported:
            return False

    def op_has_entries(self, module: str, item: str, params: list | None = None) -> bool:
        """map_has_entries: does the map hold any key under this prefix?"""
        try:
            return bool(self.read_map(module, item, list(params or [])))
        except Unsupported:
            return False

    def op_weight(self, module: str, function: str) -> dict | None:
        """The dispatch weight the real chain reported for this call, if captured."""
        return self.d.weights.get(f"{module}.{function}")

    def op_runtime_call(self, api: str, method: str, params: list | None = None) -> Any:
        p = list(params or [])
        if (api, method) == ("SubnetInfoRuntimeApi", "get_metagraph"):
            sn = self.subnets.get(int(p[0]))
            return None if sn is None else self.metagraph(sn)
        if (api, method) == ("SubnetInfoRuntimeApi", "get_next_epoch_start_block"):
            return self.next_epoch_start_block(int(p[0]))
        if (api, method) == ("SubnetRegistrationRuntimeApi", "get_network_registration_cost"):
            return self.network_lock_cost()
        if (api, method) == ("SubnetRegistrationRuntimeApi", "get_commit_burn"):
            return None  # no commitment burns on Lite: disabled, as by default on the chain
        if (api, method) == ("SubnetRegistrationRuntimeApi", "get_channel_commitment"):
            netuid, mecid, channel, hotkey = int(p[0]), int(p[1]), int(p[2]), str(p[3])
            index = mecid * GLOBAL_MAX_SUBNET_COUNT + netuid
            return self.commitments.channel_of.get((index, hotkey, channel))
        if (api, method) == ("SwapRuntimeApi", "current_alpha_price"):
            sn = self.subnets.get(int(p[0]))
            return RAO if sn is None or sn.netuid == 0 else pool_price_rao(sn)
        if (api, method) == ("StakeInfoRuntimeApi", "get_stake_info_for_hotkey_coldkey_netuid"):
            hotkey, coldkey, netuid = str(p[0]), str(p[1]), int(p[2])
            sn = self.subnets.get(netuid)
            alpha = sn.stakes.get((hotkey, coldkey), 0) if sn else 0
            return self._stake_info(hotkey, coldkey, netuid) if alpha else None
        if (api, method) == ("StakeInfoRuntimeApi", "get_stake_info_for_coldkey"):
            return self._stake_infos(str(p[0]))
        if (api, method) == ("StakeInfoRuntimeApi", "get_stake_info_for_coldkeys"):
            return [[ck, self._stake_infos(str(ck))] for ck in p[0]]
        raise Unsupported(f"runtime API {api}.{method}")

    def _stake_info(self, hotkey: str, coldkey: str, netuid: int) -> dict:
        sn = self.subnets[netuid]
        return {
            "hotkey": hotkey,
            "coldkey": coldkey,
            "netuid": netuid,
            "stake": sn.stakes.get((hotkey, coldkey), 0),
            "locked": 0,
            "emission": 0,
            "tao_emission": 0,
            "drain": 0,
            "is_registered": sn.uid_of(hotkey) is not None,
        }

    def _stake_infos(self, coldkey: str) -> list[dict]:
        return [
            self._stake_info(hk, ck, netuid)
            for netuid, sn in sorted(self.subnets.items())
            for (hk, ck), alpha in sorted(sn.stakes.items())
            if ck == coldkey and alpha > 0
        ]

    def op_constant(self, module: str, name: str) -> Any:
        key = f"{module}.{name}"
        if key not in self.d.constants:
            raise Unsupported(f"constant {key}")
        return self.d.constants[key]

    def op_top(self) -> dict:
        """A compact view for `lnl top`: head, and per subnet its neurons and weights."""
        subnets = []
        for netuid, sn in sorted(self.subnets.items()):
            neurons = []
            for n in sn.neurons:
                ax = n.axon
                endpoint = (
                    f"{ip_to_str(ax['ip_type'], ax['ip'])}:{ax['port']}" if ax["ip"] else None
                )
                neurons.append(
                    {
                        "uid": n.uid,
                        "hotkey": n.hotkey,
                        "axon": endpoint,
                        "validator_permit": n.validator_permit or n.uid == sn.owner_uid,
                        "owner": n.uid == sn.owner_uid,
                    }
                )
            subnets.append(
                {
                    "netuid": netuid,
                    "symbol": sn.symbol,
                    "owner": sn.owner_coldkey,
                    "started": sn.first_emission is not None,
                    "neurons": neurons,
                    "weights": {
                        str(u): [list(x) for x in row] for u, row in sorted(sn.weights.items())
                    },
                }
            )
        return {"head": self.head, "subnets": subnets}

    def op_fee(self, module: str, function: str) -> int:
        return int(self.d.fees.get(f"{module}.{function}", 0))

    def op_find_extrinsic(self, ext_hash: str, block_hash: str) -> dict | None:
        return self.results.get((block_hash, ext_hash))

    def op_fund(self, address: str, rao: int) -> int:
        """Dev convenience (lnl): credit an account."""
        self.free[address] = self.free.get(address, 0) + int(rao)
        return self.free[address]

    def op_advance(self, n: int = 1) -> int:
        for _ in range(int(n)):
            self.produce_block()
        return self.head

    # -- lnl warp: fast-forward, every block produced exactly as the clock would --------------
    def op_warp_mark(self) -> dict:
        """Where a warp starts: compared with the end by op_warp_summary."""
        return {
            "block": self.head,
            "subnets": {
                str(k): [sn.epoch_index, sn.alpha_out_issued] for k, sn in self.subnets.items()
            },
            "deregistered": self._dereg_count(),
            "dropped_commits": self.dropped_commits,
        }

    def _dereg_count(self) -> int:
        return self.deregistered[-1]["seq"] if self.deregistered else 0

    def op_warp(self, n: int) -> int:
        """Produce n blocks now (each with its block step: epochs, emission, reveals, price
        decay). The CLI calls this in short chunks so connected clients are answered between
        them."""
        for _ in range(max(0, int(n))):
            self.produce_block()
        return self.head

    def op_warp_summary(self, mark: dict) -> dict:
        """What happened since `mark`: epochs and alpha emitted per subnet, immunity periods
        that ended, neurons deregistered, weight commits dropped."""
        start = int(mark["block"])
        gone = [d for d in self.deregistered if d["seq"] > int(mark["deregistered"])]
        subnets = []
        for k, sn in sorted(self.subnets.items()):
            if k == 0:
                continue
            e0, a0 = mark["subnets"].get(str(k), [0, 0])
            immunity = int(sn.params["ImmunityPeriod"])
            ended = [
                {"uid": n.uid, "hotkey": n.hotkey, "block": n.registered_at + immunity}
                for n in sn.neurons
                if start < n.registered_at + immunity <= self.head and n.hotkey != sn.owner_hotkey
            ]
            ended += [  # neurons since replaced: their immunity ended before they went
                {"uid": d["uid"], "hotkey": d["hotkey"], "block": d["registered_at"] + immunity}
                for d in gone
                if d["netuid"] == k and start < d["registered_at"] + immunity <= d["block"]
            ]
            ended.sort(key=lambda e: (e["block"], e["uid"]))
            subnets.append(
                {
                    "netuid": k,
                    "epochs": sn.epoch_index - int(e0),
                    "alpha_emitted_rao": sn.alpha_out_issued - int(a0),
                    "immunity_ended": ended,
                }
            )
        return {
            "from": start,
            "to": self.head,
            "blocks": self.head - start,
            "subnets": subnets,
            "deregistered": gone,
            "dropped_commits": self.dropped_commits - int(mark["dropped_commits"]),
            # a forked mainnet subnet: its pool and TAO share follow Lite from here (fork.py)
            "fork": self.fork_info["netuid"] if self.fork_info else None,
        }

    def stats(self) -> dict:
        out = {
            "head": self.head,
            "subnets": sorted(self.subnets),
            "neurons": sum(len(s.neurons) for s in self.subnets.values()),
        }
        if (msg := self.drand_problem()) is not None:
            out["drand"] = msg
        if self.fork_info is not None:
            f = self.fork_info
            out["fork"] = f"fork of mainnet subnet {f['netuid']} at block {f['block']}"
        return out

    def op_fork_info(self) -> dict | None:
        return self.fork_info

    def drand_problem(self) -> str | None:
        """Commit-reveal needs the drand beacon over the internet (B6, D18). Offline, Lite
        keeps every commit and keeps retrying; this says so plainly instead of staying
        silent. None when nothing waits or the last fetch worked."""
        error = getattr(self.drand, "last_error", None)
        if not error:
            return None
        weights = sum(len(q) for sn in self.subnets.values() for q in sn.commits.values())
        records = len(self.commitments.timelocked)
        dropped = self.dropped_commits
        if not weights and not records and not dropped:
            return None
        parts = [
            f"{n} {what}{'s' if n != 1 else ''} {how}"
            for n, what, how in (
                (weights, "weight commit", "waiting to be revealed"),
                (records, "timelocked commitment", "waiting to be revealed"),
                (dropped, "weight commit", "dropped unrevealed at the end of its reveal epoch"),
            )
            if n
        ]
        return (
            f"commit-reveal: can't reach the drand beacon ({error}): {'; '.join(parts)}. "
            "As on the chain, a weight commit not revealed by the end of its reveal epoch is "
            "dropped. Reconnect, or turn commit-reveal off for offline work."
        )

    # -- server ops: writes -------------------------------------------------------------
    def op_submit(
        self, module: str, function: str, params: dict, signer: str, ext_hash: str | None = None
    ) -> dict:
        """Apply one extrinsic in its own new block (instant inclusion and finality), unless
        the pool refuses it first. A refused call produces no block: validation reads the
        current state at the next block's number, as frame_executive's validate_transaction
        does, and nothing is included."""
        params = dict(params or {})
        try:
            self._validate(module, function, params, signer)
        except LiteError as e:
            return _pool_rejection(f"{module}.{function}", e.name)
        self.produce_block()
        return self._apply(module, function, params, signer, ext_hash)

    def _validate(self, module: str, function: str, params: dict, signer: str) -> None:
        """extensions/subtensor.rs SubtensorTransactionExtension::validate at v602, for the
        weight calls Lite supports: the CheckWeights guard, then CheckRateLimits. Both run
        again before dispatch, so a call that fails them is never included. The other guards
        (staking, serving, delegate take) aren't ported: their failures stay dispatch errors."""
        if module != "SubtensorModule" or function not in WEIGHT_GUARDED_CALLS:
            return
        p, direct = params, function == "set_mechanism_weights"
        netuid, mecid = int(p["netuid"]), int(p.get("mecid") or 0)
        uids = [int(u) for u in p.get("dests") or []]
        if direct:  # check_input_lengths
            _ensure(len(uids) == len(p["weights"]), "WeightVecNotEqualSize")
        # check_min_stake -> ensure_min_stake
        _ensure(netuid != 0, "CanNotSetRootNetworkWeights")
        sn = self.subnets.get(netuid)
        uid = sn.uid_of(signer) if sn else None
        _ensure(uid is not None, "HotKeyNotRegisteredInSubNet")
        neuron = sn.neurons[uid]
        null = sn.params.get("SubnetEpochConsensus") == "Null"
        _ensure(not null or neuron.validator_permit, "NeuronNoValidatorPermit")
        owner = uid == sn.owner_uid
        threshold = int(self.globals.get("StakeThreshold") or 0)
        _ensure(owner or neuron.alpha_stake >= threshold, "NotEnoughStakeToSetWeights")
        if function != "commit_timelocked_weights":
            _ensure(mecid < sn.mechanism_count, "MechanismDoesNotExist")
        if direct:  # check_null_weight_row_limit
            _ensure(len(uids) <= len(sn.neurons), "UidsLengthExceedUidsInSubNet")
            if null:
                row_limit = max(1, NULL_UID_BUDGET // sn.mechanism_count)
                _ensure(len(uids) <= row_limit, "TooManyWeightsForNullMechanism")
        cr = bool(sn.params.get("CommitRevealWeightsEnabled"))
        if direct:  # check_commit_reveal -> check_direct_set
            _ensure(not cr, "CommitRevealEnabled")
            key = int(sn.params.get("WeightsVersionKey") or 0)
            _ensure(key == 0 or int(p["version_key"]) >= key, "IncorrectWeightVersionKey")
            self_weight = len(p["weights"]) == 1 and uids[0] == uid
            permit = neuron.validator_permit or (not null and (self_weight or owner))
            _ensure(permit, "NeuronNoValidatorPermit")
        else:  # check_commit_reveal -> check_timelocked_commit
            _ensure(cr, "CommitRevealDisabled")
            # Not ported: reveal_round >= Drand LastStoredRound (InvalidRevealRound). The
            # chain's stored round trails the wall clock while Lite reads the wall clock's
            # round, and the SDK picks one round below it at fast-block timing.
            version = int(self.globals.get("CommitRevealWeightsVersion") or 0)
            _ensure(int(p["commit_reveal_version"]) == version, "IncorrectCommitRevealVersion")
            size = MAX_CRV3_COMMIT_SIZE_BYTES // sn.mechanism_count if null else None
            limit = size or crv3.YUMA_COMMIT_SIZE_BYTES
            _ensure(len(_as_bytes(p["commit"])) <= limit, "CommitPayloadTooLarge")
        if direct and cr:  # CheckRateLimits: a direct set on a commit-reveal subnet is exempt
            return
        mech = sn.mechs.get(mecid) if mecid else None
        last = mech.last_update.get(uid, 0) if mech else (0 if mecid else neuron.last_update)
        limit = int(sn.params["WeightsSetRateLimit"])
        too_fast = "SettingWeightsTooFast" if direct else "CommittingWeightsTooFast"
        _ensure(last == 0 or self.head + 1 - last >= limit, too_fast)  # the next block

    def op_submit_shielded(
        self, carrier_signer: str, inner: dict, inner_hash: str, carrier_hash: str | None = None
    ) -> dict:
        """MEV Shield: the carrier and its (already known) inner call land in one block.

        Lite never decrypts: LiteSubstrate signed the inner extrinsic itself and sends the
        recorded call (LITE_CHAIN_SPEC.md §5.3). The inner result is kept for find_extrinsic.
        """
        self.produce_block()
        carrier = self._apply("MevShield", "submit_encrypted", {}, carrier_signer, carrier_hash)
        self._apply(
            inner["module"],
            inner["function"],
            dict(inner.get("params") or {}),
            inner["signer"],
            inner_hash,
            nonce_already_used=False,
        )
        return carrier

    def _apply(
        self,
        module: str,
        function: str,
        params: dict,
        signer: str,
        ext_hash: str | None,
        nonce_already_used: bool = False,
    ) -> dict:
        block_hash = self.block_hash(self.head)
        ext_hash = ext_hash or _hash("ext", self.head, module, function, signer)
        if not nonce_already_used:
            self.nonces[signer] = self.nonces.get(signer, 0) + 1
        call = f"{module}.{function}"
        fee = int(self.d.fees.get(call, 0))
        fee = min(fee, self.free.get(signer, 0))  # hotkeys often hold nothing; charge what's there
        self.free[signer] = self.free.get(signer, 0) - fee
        events = [_event("Balances", "Withdraw", {"who": signer, "amount": fee})] if fee else []
        try:
            handler = getattr(self, f"_tx_{module}_{function}", None)
            if handler is None:
                raise Unsupported(f"call {call}")
            events += handler(signer, **params) or []
            ok, err, message = True, None, "Success"
            events.append(_event("System", "ExtrinsicSuccess", {}))
        except LiteError as e:
            ok, err, message = False, e.name, str(e)
            events.append(_event("System", "ExtrinsicFailed", {"dispatch_error": e.name}))
        result = {
            "success": ok,
            "error_name": err,
            "message": message,
            "block": self.head,
            "block_hash": block_hash,
            "extrinsic_id": f"{self.head}-{EXTRINSIC_INDEX}",
            "extrinsic_hash": ext_hash,
            "fee_rao": fee,
            "events": events,
            "call": call,
        }
        self.results[(block_hash, ext_hash)] = result
        while len(self.results) > RECENT_RESULTS:
            self.results.popitem(last=False)
        return result

    # -- transactions (each mirrors the named pallet function) ---------------------------
    def _subnet(self, netuid: int, err: str = "SubnetNotExists") -> Subnet:
        sn = self.subnets.get(int(netuid))
        if sn is None:
            raise LiteError(err)
        return sn

    def _tx_MevShield_submit_encrypted(self, signer: str, **_: Any) -> list:
        return [_event("MevShield", "EncryptedSubmitted", {"who": signer})]

    def _tx_SubtensorModule_register_network(
        self, coldkey: str, hotkey: str, mechid: int = 1
    ) -> list:
        """subnets/subnet.rs do_register_network (subset that applies to Lite)."""
        _ensure(self.owner_of.get(hotkey, coldkey) == coldkey, "NonAssociatedColdKey")
        _ensure(int(mechid) == 1, "MechanismDoesNotExist")
        lock = self.network_lock_cost()  # root.rs get_network_lock_cost (B3)
        _ensure(self.free.get(coldkey, 0) >= lock, "CannotAffordLockCost")
        netuid = next(n for n in range(1, 1 << 16) if n not in self.subnets)
        median = median_alpha_price_bits(self.subnets.values())  # before this subnet exists
        self.free[coldkey] -= lock
        sn = self._create_subnet(netuid, coldkey, hotkey, lock=lock, at=self.head)
        sn.alpha_in = pool_alpha_for_lock(lock, median)  # the pool's alpha at the median price
        self.globals["NetworkLastLockCost"] = lock
        self.last_lock_block = self.head
        return [
            _event("SubtensorModule", "SubnetOwnerHotkeySet", [netuid, hotkey]),
            _event("SubtensorModule", "NetworkAdded", [netuid, 1]),
        ]

    def _create_subnet(self, netuid: int, coldkey: str, hotkey: str, lock: int, at: int) -> Subnet:
        params = dict(self.d.subnet)
        # subnet.rs init_new_network: set_burn(DefaultNeuronBurnCost), 1 TAO. (The capture's
        # Burn, 1.0195 TAO, is one subnet's price after registrations and decay; D21, H6.)
        params["Burn"] = DEFAULT_NEURON_BURN_COST
        if at == 0:  # the localnet's own genesis subnets
            params.update(GENESIS_SUBNET_PARAMS.get(netuid, {}))
            lock = GENESIS_POOLS.get(netuid, lock)  # their pools (SubnetTAO = SubnetAlphaIn)
        symbol = self.d.token_symbols.get(netuid) or GREEK[(netuid - 1) % len(GREEK)]
        sn = Subnet(
            netuid=netuid,
            owner_coldkey=coldkey,
            owner_hotkey=hotkey,
            registered_at=at,
            name=f"lite-{netuid}",
            symbol=symbol,
            params=params,
            locked=lock,
            # subnet.rs init_new_network: LastEpochBlock = now - netuid mod tempo (a stagger)
            last_epoch=max(0, at - netuid % max(int(params["Tempo"]), 1)),
            tao_in=lock,
            alpha_in=lock,
        )
        self.subnets[netuid] = sn
        if netuid != 0:
            self.owner_of.setdefault(hotkey, coldkey)
            self._append_neuron(sn, hotkey, coldkey)  # the owner hotkey becomes uid 0
        return sn

    def _append_neuron(self, sn: Subnet, hotkey: str, coldkey: str) -> int:
        """subnets/registration.rs register_neuron: append, or prune when full."""
        if len(sn.neurons) < int(sn.params["MaxAllowedUids"]):
            uid = len(sn.neurons)
            sn.neurons.append(Neuron(uid, hotkey, coldkey, self.head, last_update=self.head))
            for mech in sn.mechs.values():
                mech.last_update[uid] = self.head
            return uid
        immunity = int(sn.params["ImmunityPeriod"])
        prunable = [
            n
            for n in sn.neurons
            if self.head - n.registered_at >= immunity and n.hotkey != sn.owner_hotkey
        ]
        _ensure(bool(prunable), "NoNeuronIdAvailable")
        victim = min(prunable, key=lambda n: (n.emission, n.registered_at, n.uid))
        self.deregistered.append(
            {
                "seq": self._dereg_count() + 1,
                "block": self.head,
                "netuid": sn.netuid,
                "uid": victim.uid,
                "hotkey": victim.hotkey,
                "registered_at": victim.registered_at,
                "replaced_by": hotkey,
            }
        )
        sn.weights.pop(victim.uid, None)
        for mech in sn.mechs.values():
            mech.weights.pop(victim.uid, None)
            mech.last_update[victim.uid] = self.head
            mech.incentive.pop(victim.uid, None)
            mech.consensus.pop(victim.uid, None)
        sn.neurons[victim.uid] = Neuron(victim.uid, hotkey, coldkey, self.head, self.head)
        return victim.uid

    def _tx_SubtensorModule_register_limit(
        self, coldkey: str, netuid: int, hotkey: str, limit_price: int
    ) -> list:
        """registration.rs do_register_limit (v602): burned registration, refused when the
        burn price this block is above `limit_price` (rao). The SDK's BurnedRegister sends it,
        MEV-shielded, with the price plus 5% unless the caller gives a limit."""
        netuid = int(netuid)
        _ensure(netuid != 0, "RegistrationNotPermittedOnRootSubnet")
        sn = self._subnet(netuid)
        _ensure(int(sn.params["Burn"]) <= int(limit_price), "RegistrationPriceLimitExceeded")
        return self._tx_SubtensorModule_burned_register(coldkey, netuid, hotkey)

    def _tx_SubtensorModule_burned_register(self, coldkey: str, netuid: int, hotkey: str) -> list:
        """subnets/registration.rs check_registration_inner + execute_registration."""
        _ensure(int(netuid) != 0, "RegistrationNotPermittedOnRootSubnet")
        sn = self._subnet(netuid)
        _ensure(
            bool(sn.params.get("NetworkRegistrationAllowed", True)), "SubNetRegistrationDisabled"
        )
        _ensure(sn.uid_of(hotkey) is None, "HotKeyAlreadyRegisteredInSubNet")
        burn = int(sn.params["Burn"])
        keep_alive = self.free.get(coldkey, 0) - self.d.existential_deposit_rao
        _ensure(keep_alive >= burn, "NotEnoughBalanceToStake")
        _ensure(self.owner_of.get(hotkey, coldkey) == coldkey, "NonAssociatedColdKey")
        uid = self._append_neuron(sn, hotkey, coldkey)
        self.owner_of.setdefault(hotkey, coldkey)
        self.free[coldkey] -= burn
        # collateral.rs pay_registration_with_result: the burn buys alpha through the pool
        # (swap_tao_for_alpha with the fee, at any price), and that alpha is recycled. So the
        # pool keeps the TAO less the fee, which goes to the block author (D21, H5).
        fee = swap_fee(burn)
        bought = alpha_for_tao(sn, burn - fee)
        if bought > 0:
            sn.tao_in += burn - fee
            sn.alpha_in -= bought
        p = sn.params  # bump_registration_price_after_registration (B3)
        p["Burn"] = prices.bumped_burn(
            burn,
            int(p.get("MinBurn") or 0),
            int(p.get("MaxBurn") or prices.U64_MAX),
            int(p.get("BurnIncreaseMult") or 0),
        )
        return [_event("SubtensorModule", "NeuronRegistered", [int(netuid), uid, hotkey])]

    def _tx_SubtensorModule_serve_axon(
        self,
        hotkey: str,
        netuid: int,
        version: int,
        ip: int,
        port: int,
        ip_type: int,
        protocol: int,
        placeholder1: int = 0,
        placeholder2: int = 0,
    ) -> list:
        """subnets/serving.rs do_serve_axon -> validate_serve_axon (exact order)."""
        sn = self._subnet(netuid)
        uid = sn.uid_of(hotkey)
        _ensure(uid is not None, "HotKeyNotRegisteredInNetwork")
        _ensure(int(ip_type) in (4, 6), "InvalidIpType")
        _ensure(is_valid_ip_address(int(ip_type), int(ip), allow_zero=True), "InvalidIpAddress")
        prev = sn.neurons[uid].axon
        rate = int(sn.params["ServingRateLimit"])
        last = int(prev["block"])
        _ensure(rate == 0 or last == 0 or self.head - last >= rate, "ServingRateLimitExceeded")
        _ensure(int(port) != 0, "InvalidPort")
        sn.neurons[uid].axon = {
            "block": self.head,
            "version": int(version),
            "ip": int(ip),
            "port": int(port),
            "ip_type": int(ip_type),
            "protocol": int(protocol),
            "placeholder1": int(placeholder1),
            "placeholder2": int(placeholder2),
        }
        return [_event("SubtensorModule", "AxonServed", [int(netuid), hotkey])]

    def _tx_SubtensorModule_set_mechanism_weights(
        self, hotkey: str, netuid: int, mecid: int, dests: list, weights: list, version_key: int
    ) -> list:
        """subnets/weights.rs internal_set_weights (exact order, Yuma mechanism)."""
        netuid = int(netuid)
        uids, values = [int(u) for u in dests], [int(w) for w in weights]
        _ensure(netuid != 0, "CanNotSetRootNetworkWeights")
        _ensure(len(uids) == len(values), "WeightVecNotEqualSize")
        sn = self._subnet(netuid, "MechanismDoesNotExist")
        _ensure(
            int(mecid) < int(sn.params.get("MechanismCountCurrent", 1)), "MechanismDoesNotExist"
        )
        _ensure(len(uids) <= len(sn.neurons), "UidsLengthExceedUidsInSubNet")
        uid = sn.uid_of(hotkey)
        _ensure(uid is not None, "HotKeyNotRegisteredInSubNet")
        owner = uid == sn.owner_uid
        _ensure(
            owner or sn.neurons[uid].alpha_stake >= int(self.globals.get("StakeThreshold") or 0),
            "NotEnoughStakeToSetWeights",
        )
        key = int(sn.params.get("WeightsVersionKey") or 0)
        _ensure(key == 0 or int(version_key) >= key, "IncorrectWeightVersionKey")
        mecid = int(mecid)
        mech = sn.mechanism(mecid) if mecid else None
        if not sn.params.get("CommitRevealWeightsEnabled"):
            last = mech.last_update.get(uid, 0) if mech else sn.neurons[uid].last_update
            limit = int(sn.params["WeightsSetRateLimit"])
            _ensure(last == 0 or self.head - last >= limit, "SettingWeightsTooFast")
        self_weight = len(values) == 1 and bool(uids) and uids[0] == uid
        _ensure(self_weight or owner or sn.neurons[uid].validator_permit, "NeuronNoValidatorPermit")
        _ensure(len(set(uids)) == len(uids), "DuplicateUids")
        _ensure(all(0 <= u < len(sn.neurons) for u in uids), "UidVecContainInvalidOne")
        min_len = min(len(sn.neurons), int(sn.params["MinAllowedWeights"]))
        _ensure(self_weight or len(values) >= min_len, "WeightVecLengthIsLow")
        upscaled = max_upscale(values)
        limit_w = int(sn.params["MaxWeightsLimit"])
        _ensure(
            self_weight or limit_w == U16_MAX or max_limited(upscaled, limit_w), "MaxWeightExceeded"
        )
        row = list(zip(uids, upscaled, strict=True))
        if mech is not None:  # mechanism 1 and up: LastUpdate is per mechanism storage index
            mech.weights[uid] = row
            if not sn.params.get("CommitRevealWeightsEnabled"):
                mech.last_update[uid] = self.head
            return [_event("SubtensorModule", "WeightsSet", [mecid * 4096 + netuid, uid])]
        sn.weights[uid] = row
        if not sn.params.get("CommitRevealWeightsEnabled"):  # step 18: with commit-reveal on,
            sn.neurons[uid].last_update = self.head  # LastUpdate is the commit's block
        return [_event("SubtensorModule", "WeightsSet", [netuid, uid])]

    def _tx_SubtensorModule_start_call(self, coldkey: str, netuid: int) -> list:
        """subnets/subnet.rs do_start_call (exact order)."""
        sn = self._subnet(netuid)
        _ensure(coldkey == sn.owner_coldkey, "NotSubnetOwner")
        _ensure(sn.first_emission is None, "FirstEmissionBlockNumberAlreadySet")
        delay = int(self.d.constants.get("SubtensorModule.InitialStartCallDelay") or 0)
        _ensure(self.head >= sn.registered_at + delay, "StartCallNotReady")
        sn.first_emission = self.head + 1
        sn.subtoken_enabled = True
        return [
            _event("SubtensorModule", "FirstEmissionBlockNumberSet", [int(netuid), self.head + 1])
        ]

    # -- staking (staking/stake_utils.rs validate_add_stake / validate_remove_stake) ----------
    def _add_alpha(self, sn: Subnet, hotkey: str, coldkey: str, alpha: int) -> None:
        """Credit alpha to a (hotkey, coldkey) position; a neuron's alpha_stake is its
        hotkey's total on the subnet (TotalHotkeyAlpha)."""
        if alpha <= 0:
            return
        sn.stakes[(hotkey, coldkey)] = sn.stakes.get((hotkey, coldkey), 0) + alpha
        uid = sn.uid_of(hotkey)
        if uid is not None:
            sn.neurons[uid].alpha_stake += alpha

    def _add_stake(
        self, coldkey: str, hotkey: str, netuid: int, amount: int, max_amount: int
    ) -> list:
        netuid, amount = int(netuid), int(amount)
        sn = self._subnet(netuid)
        _ensure(sn.subtoken_enabled, "SubtokenDisabled")
        _ensure(amount >= MIN_STAKE_RAO + swap_fee(MIN_STAKE_RAO), "AmountTooLow")
        _ensure(amount <= max_amount, "SlippageTooHigh")
        keep_alive = self.free.get(coldkey, 0) - self.d.existential_deposit_rao
        _ensure(keep_alive >= amount, "NotEnoughBalanceToStake")
        _ensure(hotkey in self.owner_of, "HotKeyAccountNotExists")
        fee = swap_fee(amount)
        alpha_out = alpha_for_tao(sn, amount - fee)
        _ensure(amount - fee + fee >= MIN_STAKE_RAO, "AmountTooLow")
        _ensure(alpha_out > 0, "InsufficientLiquidity")
        self.free[coldkey] -= amount
        sn.tao_in += amount - fee
        sn.alpha_in -= alpha_out
        self._add_alpha(sn, hotkey, coldkey, alpha_out)
        return [
            _event("SubtensorModule", "StakeAdded", [coldkey, hotkey, amount, alpha_out, netuid])
        ]

    def _remove_stake(
        self, coldkey: str, hotkey: str, netuid: int, alpha: int, max_amount: int
    ) -> list:
        netuid, alpha = int(netuid), int(alpha)
        sn = self._subnet(netuid)
        _ensure(alpha > 0, "AmountTooLow")
        held = sn.stakes.get((hotkey, coldkey), 0)
        _ensure(alpha <= held, "NotEnoughStakeToWithdraw")
        fee = swap_fee(alpha)
        tao_out = tao_for_alpha(sn, alpha - fee)
        if held - alpha:
            _ensure(tao_out >= MIN_STAKE_RAO, "AmountTooLow")
        _ensure(alpha <= max_amount, "SlippageTooHigh")
        _ensure(hotkey in self.owner_of, "HotKeyAccountNotExists")
        sn.stakes[(hotkey, coldkey)] = held - alpha
        uid = sn.uid_of(hotkey)
        if uid is not None:
            sn.neurons[uid].alpha_stake -= alpha
        sn.alpha_in += alpha - fee
        sn.tao_in -= tao_out
        self.free[coldkey] = self.free.get(coldkey, 0) + tao_out
        return [
            _event("SubtensorModule", "StakeRemoved", [coldkey, hotkey, tao_out, alpha, netuid])
        ]

    def _tx_SubtensorModule_add_stake(
        self, coldkey: str, hotkey: str, netuid: int, amount_staked: int
    ) -> list:
        return self._add_stake(coldkey, hotkey, netuid, amount_staked, 2**64 - 1)

    def _tx_SubtensorModule_add_stake_limit(
        self,
        coldkey: str,
        hotkey: str,
        netuid: int,
        amount_staked: int,
        limit_price: int,
        allow_partial: bool,
    ) -> list:
        sn = self._subnet(netuid)
        max_amount = max_tao_in(sn, int(limit_price))
        amount = int(amount_staked)
        if allow_partial:
            amount = min(amount, max_amount)
        return self._add_stake(coldkey, hotkey, netuid, amount, max_amount)

    def _tx_SubtensorModule_remove_stake(
        self, coldkey: str, hotkey: str, netuid: int, amount_unstaked: int
    ) -> list:
        return self._remove_stake(coldkey, hotkey, netuid, amount_unstaked, 2**64 - 1)

    def _tx_SubtensorModule_remove_stake_limit(
        self,
        coldkey: str,
        hotkey: str,
        netuid: int,
        amount_unstaked: int,
        limit_price: int,
        allow_partial: bool,
    ) -> list:
        sn = self._subnet(netuid)
        max_amount = max_alpha_in(sn, int(limit_price))
        amount = int(amount_unstaked)
        if allow_partial:
            amount = min(amount, max_amount)
        return self._remove_stake(coldkey, hotkey, netuid, amount, max_amount)

    def _tx_AdminUtils_sudo_set_commit_reveal_weights_enabled(
        self, signer: str, netuid: int, enabled: bool
    ) -> list:
        """admin-utils sudo_set_commit_reveal_weights_enabled: owner or root, window, exists."""
        sn = self.subnets.get(int(netuid))
        if sn is not None and signer not in (sn.owner_coldkey, SUDO):
            raise LiteError("NotSubnetOwner")
        if sn is not None:
            self._ensure_admin_window_open(sn)
        _ensure(sn is not None, "SubnetDoesNotExist")
        sn.params["CommitRevealWeightsEnabled"] = bool(enabled)
        return [_event("SubtensorModule", "CommitRevealEnabled", [int(netuid), bool(enabled)])]

    def _tx_AdminUtils_sudo_set_commit_reveal_weights_interval(
        self, signer: str, netuid: int, interval: int
    ) -> list:
        """admin-utils sudo_set_commit_reveal_weights_interval: owner or root, window, exists,
        then set_reveal_period's bounds."""
        sn = self.subnets.get(int(netuid))
        if sn is not None and signer not in (sn.owner_coldkey, SUDO):
            raise LiteError("NotSubnetOwner")
        if sn is not None:
            self._ensure_admin_window_open(sn)
        _ensure(sn is not None, "SubnetDoesNotExist")
        _ensure(int(interval) <= crv3.MAX_REVEAL_PERIOD, "RevealPeriodTooLarge")
        _ensure(int(interval) >= crv3.MIN_REVEAL_PERIOD, "RevealPeriodTooSmall")
        sn.params["RevealPeriodEpochs"] = int(interval)
        return [_event("SubtensorModule", "CommitRevealPeriodsSet", [int(netuid), int(interval)])]

    # -- the Commitments pallet (lite/commitments.py) -------------------------------------
    def _tx_Commitments_set_commitment(self, who: str, netuid: int, info: Any) -> list:
        """lib.rs set_commitment, signed by the hotkey: AllowCommitments (subnet exists, the
        hotkey is registered on it), then the pallet's own checks. A ResetBondsFlag field in
        this commitment clears the bonds to this hotkey (reset_bonds_for_subnet)."""
        netuid = int(netuid)
        sn = self.subnets.get(netuid)
        _ensure(sn is not None and sn.uid_of(who) is not None, "AccountNotAllowedCommit")
        try:
            out = self.commitments.set_commitment(netuid, who, info, self.head, sn.epoch_index)
        except CommitError as e:
            raise LiteError(e.name) from None
        flagged = self.commitments.has_reset_bonds_flag(info)
        if flagged:
            _reset_bonds_for_subnet(sn, sn.uid_of(who))
        return [_event("Commitments", name, attrs) for name, attrs in out]

    def _tx_Commitments_set_commitment_to(
        self,
        coldkey: str,
        netuid: int,
        mecid: int,
        channel: int,
        hotkey: str,
        info: Any,
        max_burn: int = 0,
    ) -> list:
        """lib.rs set_commitment_to, signed by the hotkey's coldkey. No burn is configured
        on Lite, so the commitment is free apart from the fee and max_burn isn't touched."""
        netuid, mecid = int(netuid), int(mecid)
        sn = self.subnets.get(netuid)
        _ensure(
            sn is not None and mecid < int(sn.params.get("MechanismCountCurrent", 1)),
            "MechanismDoesNotExist",
        )
        _ensure(sn.uid_of(hotkey) is not None, "AccountNotAllowedCommit")
        _ensure(self.owner_of.get(hotkey) == coldkey, "AccountNotAuthorized")
        try:
            out = self.commitments.set_commitment_to(
                netuid, mecid, int(channel), hotkey, info, self.head, sn.epoch_index
            )
        except CommitError as e:
            raise LiteError(e.name) from None
        return [_event("Commitments", name, attrs) for name, attrs in out]

    # -- commit-reveal (lite/crv3.py; subnets/weights.rs, coinbase/reveal_commits.rs) -------
    def _should_run_epoch(self, sn: Subnet) -> bool:
        tempo = int(sn.params["Tempo"])
        return tempo > 0 and self.head - sn.last_epoch >= tempo

    def _current_epoch_with_lookahead(self, sn: Subnet) -> int:
        """weights.rs: SubnetEpochIndex, +1 if this block's epoch hasn't fired yet."""
        return sn.epoch_index + (1 if self._should_run_epoch(sn) else 0)

    def _tx_SubtensorModule_commit_timelocked_weights(
        self, hotkey: str, netuid: int, commit: Any, reveal_round: int, commit_reveal_version: int
    ) -> list:
        return self._tx_SubtensorModule_commit_timelocked_mechanism_weights(
            hotkey, netuid, 0, commit, reveal_round, commit_reveal_version
        )

    def _tx_SubtensorModule_commit_timelocked_mechanism_weights(
        self,
        hotkey: str,
        netuid: int,
        mecid: int,
        commit: Any,
        reveal_round: int,
        commit_reveal_version: int,
    ) -> list:
        """weights.rs internal_commit_timelocked_weights (exact order, Yuma mechanism)."""
        netuid, mecid = int(netuid), int(mecid)
        sn = self._subnet(netuid, "MechanismDoesNotExist")
        _ensure(mecid < int(sn.params.get("MechanismCountCurrent", 1)), "MechanismDoesNotExist")
        _ensure(bool(sn.params.get("CommitRevealWeightsEnabled")), "CommitRevealDisabled")
        if mecid:
            raise Unsupported("commit-reveal on mechanism 1 and up (mechanism 0 works)")
        version = int(self.globals.get("CommitRevealWeightsVersion") or 0)
        _ensure(int(commit_reveal_version) == version, "IncorrectCommitRevealVersion")
        uid = sn.uid_of(hotkey)
        _ensure(uid is not None, "HotKeyNotRegisteredInSubNet")
        last, limit = sn.neurons[uid].last_update, int(sn.params["WeightsSetRateLimit"])
        _ensure(last == 0 or self.head - last >= limit, "CommittingWeightsTooFast")
        epoch = self._current_epoch_with_lookahead(sn)
        data = _as_bytes(commit)
        _ensure(len(data) <= crv3.YUMA_COMMIT_SIZE_BYTES, "CommitPayloadTooLarge")
        queue = sn.commits.setdefault(epoch, [])
        mine = sum(1 for who, *_ in queue if who == hotkey)
        cap = int(sn.params.get("MaxTimelockedCommitsPerHotkey") or crv3.MAX_COMMITS_PER_HOTKEY)
        if mine >= cap:
            if not queue:
                sn.commits.pop(epoch, None)
            raise LiteError("TooManyUnrevealedCommits")
        queue.append((hotkey, self.head, data, int(reveal_round)))
        sn.neurons[uid].last_update = self.head
        netuid_index = mecid * 4096 + netuid
        return [
            _event(
                "SubtensorModule",
                "TimelockedWeightsCommitted",
                [hotkey, netuid_index, crv3.blake2_256(data), int(reveal_round)],
            )
        ]

    def _reveal_commits(self, sn: Subnet) -> None:
        """reveal_commits.rs reveal_crv3_commits_for_subnet, every block before the epoch."""
        if not sn.commits:
            return
        period = int(sn.params.get("RevealPeriodEpochs") or crv3.DEFAULT_REVEAL_PERIOD)
        cur = self._current_epoch_with_lookahead(sn)
        reveal_epoch = max(0, cur - period)
        for epoch in [e for e in sn.commits if e < reveal_epoch]:  # expired
            self.dropped_commits += len(sn.commits.pop(epoch))
        if cur < period:
            return
        unrevealed = []
        for who, block, data, round_number in sn.commits.pop(reveal_epoch, []):
            sig = self.pulses.get(round_number)
            if sig is None:  # the pulse hasn't arrived: retried every block of this epoch
                unrevealed.append((who, block, data, round_number))
                continue
            plain = self.drand.decrypt(data, round_number, sig)
            payload = None if plain is None else crv3.decode_payload(plain, crv3.account_id(who))
            if payload is None:
                continue
            uids, values, version_key = payload
            with contextlib.suppress(LiteError):  # a failed set is skipped, as on the chain
                self._tx_SubtensorModule_set_mechanism_weights(
                    who, sn.netuid, 0, uids, values, version_key
                )
        if unrevealed:
            sn.commits[reveal_epoch] = unrevealed

    def drand_rounds_needed(self) -> list[int]:
        """Published rounds Lite doesn't have yet: those pending commits wait for and, while
        any subnet has commit-reveal on, the latest one. The chain's drand pallet stores every
        pulse as it's published, so a commit whose round came out before it is revealed on
        time; fetching only after the commit landed made Lite's reveals late by the fetch
        time (about 1 s, 4 blocks, on a home connection). Off everywhere: no network use."""
        now = crv3.current_round(self.clock())
        want = {r for sn in self.subnets.values() for q in sn.commits.values() for *_, r in q}
        want |= self.commitments.rounds_needed()  # timelocked commitments wait for these too
        if any(sn.params.get("CommitRevealWeightsEnabled") for sn in self.subnets.values()):
            want.add(now)
        return sorted(r for r in want if r not in self.pulses and r <= now)

    def pulses_pending(self, ahead: int = 3) -> list[int]:
        """Rounds that pending weight commits and timelocked commitments name, that Lite
        hasn't stored yet and that are out within `ahead` rounds of now (on-demand blocks
        wait for these; a round further off isn't waited for)."""
        last = crv3.current_round(self.clock()) + ahead
        want = {r for sn in self.subnets.values() for q in sn.commits.values() for *_, r in q}
        want |= self.commitments.rounds_needed()
        return sorted(r for r in want if r not in self.pulses and r <= last)

    def add_pulse(self, round_number: int, signature: str) -> None:
        self.pulses[int(round_number)] = signature
        while len(self.pulses) > crv3.KEEP_PULSES:
            self.pulses.popitem(last=False)

    def next_epoch_start_block(self, netuid: int) -> int | None:
        """coinbase/run_coinbase.rs get_next_epoch_start_block (24e1fc7b): LastEpochBlock +
        tempo, or None when tempo is 0. PendingEpochAt (an owner-triggered epoch) is always 0
        on Lite, which has no epoch trigger. A subnet that doesn't exist reads the storage
        defaults, as the runtime does: LastEpochBlock 0 and the default tempo."""
        sn = self.subnets.get(netuid)
        tempo = int((sn.params if sn else self.d.subnet).get("Tempo") or 0)
        if tempo == 0:
            return None
        return (sn.last_epoch if sn else 0) + tempo

    def _ensure_admin_window_open(self, sn: Subnet) -> None:
        """utils/misc.rs is_in_admin_freeze_window: remaining blocks < AdminFreezeWindow."""
        tempo = int(sn.params["Tempo"])
        if tempo == 0:
            return
        remaining = max(0, sn.last_epoch + tempo - self.head)
        _ensure(
            remaining >= int(self.globals.get("AdminFreezeWindow") or 0),
            "AdminActionProhibitedDuringWeightsWindow",
        )

    # -- coinbase + Yuma epoch (ported from the runtime: lite/yuma.py, DECISIONS.md D12) -----
    def _block_step(self, sn: Subnet) -> None:
        """run_coinbase.rs, per block: accrue the subnet's alpha emission into the owner,
        validator and miner slots once emissions have started; then, every `tempo` blocks,
        drain them through the epoch. Epochs also run before `start_call` (with nothing to
        pay), as on the real chain: they assign permits and activity."""
        if sn.netuid == 0:
            return
        if sn.first_emission is not None and self.head >= sn.first_emission:
            alpha_out = block_emission(sn.alpha_out_issued)
            sn.alpha_out_issued += alpha_out
            _, _, owner, validator, miner, _ = apportion_largest_remainder(
                EMISSION_SPLIT, alpha_out
            )
            sn.pending_owner_cut += owner
            sn.pending_validator += validator
            sn.pending_server += miner
        if self.head - sn.last_epoch >= int(sn.params["Tempo"]):
            self._epoch(sn)

    def _epoch_input(
        self, sn: Subnet, m: int, mining: int, dividend: int, rao: int | None
    ) -> yuma.EpochInput:
        """One mechanism's EpochInput (mechanism 0's data lives in the subnet and neurons)."""
        p = sn.params
        ns = sn.neurons
        mech = sn.mechs.get(m) if m else None
        if mech is None:
            weights, bonds = dict(sn.weights), dict(sn.bonds)
            last_update = [n.last_update for n in ns]
            previous = [sn.consensus0.get(n.uid, n.consensus) for n in ns]
        else:
            weights, bonds = dict(mech.weights), dict(mech.bonds)
            last_update = [mech.last_update.get(n.uid, 0) for n in ns]
            previous = [mech.consensus.get(n.uid, 0) for n in ns]
        la = self._liquid_alpha(sn)
        if la is not None:
            la.previous_consensus = previous
        return yuma.EpochInput(
            n=len(ns),
            current_block=self.head,
            activity_cutoff=self.activity_cutoff(sn),
            last_update=last_update,
            block_at_registration=[n.registered_at for n in ns],
            stake_rao=[n.alpha_stake for n in ns],
            stake_bits=(
                [(n.alpha_stake << 64) + n.stake_extra_bits for n in ns]
                if any(n.stake_extra_bits for n in ns)
                else None
            ),
            stake_threshold=int(self.globals.get("StakeThreshold") or 0),
            owner_uid=sn.owner_uid,
            validator_permit=[n.validator_permit for n in ns],
            max_allowed_validators=int(p["MaxAllowedValidators"]),
            weights=weights,
            bonds=bonds,
            kappa=int(p["Kappa"]),
            bonds_penalty=int(p.get("BondsPenalty", U16_MAX)),
            bonds_moving_average=int(p["BondsMovingAverage"]),
            bond_cutoff_block=sn.last_step + 1 if sn.last_step else self.head - int(p["Tempo"]),
            mining_budget=mining,
            dividend_budget=dividend,
            yuma3=bool(p.get("Yuma3On", True)),
            null=p.get("SubnetEpochConsensus") == "Null",
            commit_blocks=self._commit_blocks(sn) if m == 0 else None,
            liquid_alpha=la,
            rao_emission=rao,
        )

    def _epoch(self, sn: Subnet) -> None:
        """drain_pending + distribute_emission: run Yuma, then pay the owner cut to the
        owner hotkey, incentive to miners (burned if it's an owner hotkey) and dividends to
        validators pro rata from the validator pool. No root stake, childkeys or
        collateral on a local chain, so those branches are absent. With several mechanisms,
        each runs on its share of the budget and the subnet-level values are folded
        (epoch_per_mechanism_with_budgets; lite/mechanisms.py)."""
        server, validator, owner_cut = sn.pending_server, sn.pending_validator, sn.pending_owner_cut
        sn.pending_server = sn.pending_validator = sn.pending_owner_cut = 0
        ns = sn.neurons
        k = sn.mechanism_count
        if k == 1:
            inps = [self._epoch_input(sn, 0, server, validator, None)]
            weights = None
        else:
            split = sn.params.get("MechanismEmissionSplit")
            miners = mechanisms.split_emissions(server, split, k)
            divs = mechanisms.split_emissions(validator, split, k)
            subs = mechanisms.split_emissions(server + validator, split, k)
            inps = [self._epoch_input(sn, m, miners[m], divs[m], subs[m]) for m in range(k)]
            weights = mechanisms.sub_weights(subs, server + validator)
        outs = [yuma.epoch(inp) for inp in inps]
        sn.epoch_log.append((self.head, inps, [n.hotkey for n in ns], LITE_EPOCH, weights))
        sn.last_epoch = self.head
        sn.epoch_index += 1  # SubnetEpochIndex, which commit-reveal keys commits by
        out = outs[0] if k == 1 else _folded(outs, weights)
        for n in ns:
            u = n.uid
            n.active = out.active[u]
            n.validator_permit = out.new_validator_permit[u]
            n.consensus, n.incentive = out.consensus[u], outs[0].incentive[u]
            n.dividends, n.validator_trust = out.dividends[u], out.validator_trust[u]
            n.emission = out.combined_emission[u]
        for m, o in enumerate(outs):
            bonds = sn.bonds if m == 0 else sn.mechanism(m).bonds
            for u, row in o.bonds.items():
                if row:
                    bonds[u] = row
                else:
                    bonds.pop(u, None)
            if m:
                mech = sn.mechanism(m)
                mech.incentive = dict(enumerate(o.incentive))
                mech.consensus = dict(enumerate(o.consensus))
        sn.consensus0 = dict(enumerate(outs[0].consensus)) if k > 1 else {}
        # distribute_dividends_and_incentives
        owner_uid = sn.owner_uid
        if owner_uid is not None:
            self._add_alpha(sn, sn.owner_hotkey, sn.owner_coldkey, owner_cut)
        owner_hotkeys = {n.uid for n in ns if n.coldkey == sn.owner_coldkey}
        for n in ns:
            if out.server_emission[n.uid] and n.uid not in owner_hotkeys:
                self._add_alpha(sn, n.hotkey, n.coldkey, out.server_emission[n.uid])
        pool = validator if sum(out.server_emission) else validator + server
        if sum(out.validator_emission):
            # calculate_dividend_and_incentive_distribution_inner (v602, #3490): the validator
            # budget is apportioned in whole rao by largest remainder, each hotkey weighted by
            # its epoch dividend (no child keys or root stake here, so that is its whole unit),
            # in the BTreeMap's order: by account id. Before v602 each share was truncated.
            paid = sorted((n for n in ns if out.validator_emission[n.uid]), key=_account_order)
            shares = [out.validator_emission[n.uid] for n in paid]
            for n, divs in zip(paid, apportion_largest_remainder(shares, pool), strict=True):
                # split_dividend_take: the take is floor(take_float * divs) and the nominators
                # get the rest, so the hotkey's own position is credited all of divs (before
                # v602 both parts were truncated: Phase 8B, H8). Each validator here owns its
                # own stake.
                self._add_alpha(sn, n.hotkey, n.coldkey, divs)
        sn.last_step = self.head

    def _commit_blocks(self, sn: Subnet) -> list[int | None] | None:
        """run_epoch.rs commit-reveal column mask: each uid's earliest unexpired commit block
        (is_commit_expired: current epoch > commit epoch + reveal period), or None when
        commit-reveal is off. At the epoch the runtime's SubnetEpochIndex is already one up."""
        if not sn.params.get("CommitRevealWeightsEnabled"):
            return None
        period = int(sn.params.get("RevealPeriodEpochs") or crv3.DEFAULT_REVEAL_PERIOD)
        current = sn.epoch_index + 1
        out: list[int | None] = [None] * len(sn.neurons)
        for commit_epoch, queue in sn.commits.items():
            if current > commit_epoch + period:
                continue
            for who, block, *_ in queue:
                uid = sn.uid_of(who)
                if uid is not None:
                    out[uid] = block if out[uid] is None else min(out[uid], block)
        return out

    def op_why(
        self,
        netuid: int | None,
        uid: int,
        block: int | None = None,
        mechanism: int | None = None,
    ) -> dict:
        """`lnl why`: explain one uid's result in one of the subnet's last epochs. Without a
        netuid: the newest subnet that has run an epoch. A subnet with several mechanisms
        gets the combined view, or one mechanism in full with `mechanism`."""
        from localnet_lite import why

        if netuid is None:
            have = [k for k, s in self.subnets.items() if k != 0 and s.epoch_log]
            if not have:
                raise ValueError("no subnet has run an epoch yet; wait one tempo, or lnl warp")
            netuid = max(have)
        sn = self._subnet(int(netuid))
        if not sn.epoch_log:
            raise ValueError(
                f"subnet {netuid} has run no epoch yet (one runs every {sn.params['Tempo']} "
                "blocks; lnl warp gets there at once)"
            )
        blocks = [e[0] for e in sn.epoch_log]
        found = [e for e in sn.epoch_log if block is None or e[0] == int(block)]
        if not found:
            raise ValueError(
                f"no epoch of subnet {netuid} at block {block} is kept; Lite keeps the last "
                f"{EPOCH_LOG}: blocks {', '.join(map(str, blocks))}"
            )
        # a forked mainnet epoch also says how its runtime folded emission (D27); Lite's own
        # epochs sum it
        at, inps, hotkeys, source, weights, *fold_mode = found[-1]
        if mechanism is not None and not 0 <= int(mechanism) < len(inps):
            raise ValueError(
                f"subnet {netuid} has no mechanism {mechanism} (it has {len(inps)}: "
                f"0 to {len(inps) - 1})"
            )
        if len(inps) > 1 and mechanism is None:
            return why.explain_mechanisms(
                inps, weights, int(uid), netuid=int(netuid), block=at, hotkeys=hotkeys,
                source=source, emission_summed=fold_mode[0] if fold_mode else True,
            )  # fmt: skip
        m = int(mechanism or 0)
        r = why.explain(
            inps[m], int(uid), netuid=int(netuid), block=at, hotkeys=hotkeys, source=source
        )
        if len(inps) > 1:
            r["mechanism"] = m
            r["mechanism_share"] = weights[m] / (1 << 64) if weights else None
        return r

    def op_epochs(self, netuid: int) -> list[int]:
        """The blocks of the epochs `lnl why` can explain on this subnet, oldest first."""
        return [b for b, *_ in self._subnet(int(netuid)).epoch_log]

    @staticmethod
    def _liquid_alpha(sn: Subnet) -> yuma.LiquidAlpha | None:
        """LiquidAlphaOn (read on Yuma3 subnets only); off on the localnet, on for some
        mainnet subnets a fork brings in."""
        p = sn.params
        if not (p.get("LiquidAlphaOn") and p.get("Yuma3On", True)):
            return None
        low, high = [*(p.get("AlphaValues") or ()), 0, 0][:2]
        return yuma.LiquidAlpha(
            alpha_low=int(low),
            alpha_high=int(high),
            steepness=int(p.get("AlphaSigmoidSteepness") or 0),
            mode=str(p.get("LiquidAlphaConsensusMode") or "Auto"),
            previous_consensus=[n.consensus for n in sn.neurons],
        )

    @staticmethod
    def activity_cutoff(sn: Subnet) -> int:
        """utils/misc.rs get_activity_cutoff_blocks: factor x tempo / 1000, at least 1."""
        factor = int(sn.params.get("ActivityCutoffFactorMilli") or ACTIVITY_CUTOFF_FACTOR_MILLI)
        return max(1, factor * int(sn.params["Tempo"]) // 1000)

    # -- storage reads --------------------------------------------------------------------
    PARAM_ITEMS = frozenset(
        {
            "Burn",
            "CollateralLockShare",
            "CommitRevealWeightsEnabled",
            "RevealPeriodEpochs",
            "MaxTimelockedCommitsPerHotkey",
            "MaxWeightsLimit",
            "MechanismCountCurrent",
            "MinAllowedWeights",
            "SubnetEpochConsensus",
            "WeightsSetRateLimit",
            "Tempo",
            "ImmunityPeriod",
            "ActivityCutoff",
            "ServingRateLimit",
            "MaxAllowedUids",
            "MaxAllowedValidators",
            "NetworkRegistrationAllowed",
            "MinBurn",
            "MaxBurn",
            "Kappa",
            "Rho",
            "BondsMovingAverage",
            "AdjustmentInterval",
            "TargetRegistrationsPerInterval",
            "WeightsVersionKey",
            "Difficulty",
            "Yuma3On",
            "LiquidAlphaOn",
            "BondsPenalty",
        }
    )

    def read(self, module: str, item: str, p: list) -> Any:
        if (module, item) == ("Drand", "LastStoredRound"):
            # the round the chain's drand worker keeps up with (Lite fetches pulses on demand)
            return crv3.current_round(self.clock())
        if (module, item) == ("Timestamp", "Now"):
            return self.timestamp_ms(self.head)  # a read pinned to an old block sees now (B2)
        if module == "SubtensorModule":
            if item in self.globals and not p:
                return self.globals[item]
            if item == "TotalNetworks":
                return len(self.subnets)
            if item == "Owner":
                return self.owner_of.get(p[0])
            sn = self.subnets.get(int(p[0])) if p else None
            if item == "NetworksAdded":
                return sn is not None
            if sn is None:
                return self._missing(item)
            if item in self.PARAM_ITEMS:
                return sn.params.get(item)
            simple = {
                "SubnetworkN": len(sn.neurons),
                "LastEpochBlock": sn.last_epoch,
                "SubnetEpochIndex": sn.epoch_index,
                "BlocksSinceLastStep": self.head - sn.last_epoch,
                "PendingEpochAt": 0,  # no owner-triggered epochs on Lite
                "SubnetLocked": sn.locked,
                "NetworkRegisteredAt": sn.registered_at,
                "SubnetOwner": sn.owner_coldkey,
                "SubnetOwnerHotkey": sn.owner_hotkey,
                "FirstEmissionBlockNumber": sn.first_emission,
                "SubtokenEnabled": sn.subtoken_enabled,
                "TokenSymbol": sn.symbol,
                "SubnetTAO": sn.tao_in,
                "SubnetAlphaIn": sn.alpha_in,
                "SubnetMovingPrice": {"bits": sn.moving_price},
                "SubnetProtocolAlpha": sn.protocol_alpha,
                "SubnetExcessTao": sn.excess_tao,
                "SubnetTaoInEmission": 0,  # no injection without root stake (see _tao_side)
                "SubnetAlphaInEmission": 0,
                "LastUpdate": [n.last_update for n in sn.neurons],
                "ValidatorPermit": [n.validator_permit for n in sn.neurons],
            }
            if item in simple:
                return simple[item]
            if item == "Uids":
                return sn.uid_of(p[1])
            if item == "Keys":
                uid = int(p[1])
                return sn.neurons[uid].hotkey if uid < len(sn.neurons) else None
            if item == "Axons":
                uid = sn.uid_of(p[1])
                return (
                    None if uid is None or not sn.neurons[uid].axon["ip"] else sn.neurons[uid].axon
                )
            if item == "Weights":
                return [list(x) for x in sn.weights.get(int(p[1]), [])]
            if item == "Bonds":
                return [list(x) for x in sn.bonds.get(int(p[1]), [])]
        if module == "Commitments":
            return self.commitments.read(item, p)
        if module == "System" and item == "Account":
            return {
                "nonce": self.nonces.get(p[0], 0),
                "consumers": 0,
                "providers": 1,
                "sufficients": 0,
                "data": {"free": self.free.get(p[0], 0), "reserved": 0, "frozen": 0, "flags": 0},
            }
        raise Unsupported(f"storage item {module}.{item}")

    def _missing(self, item: str) -> Any:
        """A per-subnet item queried for a subnet that doesn't exist: the storage default."""
        if item in {"LastUpdate", "ValidatorPermit", "Weights", "Bonds"}:
            return []
        if item in {"SubnetworkN", "SubnetLocked", "NetworkRegisteredAt", "Burn", "LastEpochBlock",
                    "SubnetEpochIndex", "BlocksSinceLastStep", "PendingEpochAt"}:  # fmt: skip
            return 0
        if item in self.PARAM_ITEMS:  # ValueQuery: the runtime's default (e.g. DefaultTempo)
            return self.d.subnet.get(item)
        return None

    def read_map(self, module: str, item: str, p: list) -> list:
        if (module, item) == ("SubtensorModule", "TimelockedWeightCommits") and p:
            sn = self.subnets.get(int(p[0]) % 4096)
            return (
                []
                if sn is None
                else [[e, [list(c) for c in q]] for e, q in sorted(sn.commits.items())]
            )
        if (module, item) == ("SubtensorModule", "TokenSymbol"):
            return [[n, s.symbol] for n, s in sorted(self.subnets.items())]
        if (module, item) == ("SubtensorModule", "NetworksAdded"):
            return [[n, True] for n in sorted(self.subnets)]
        if module == "Commitments":
            rows = self.commitments.read_map(item, p)
            if rows is not None:
                return rows
        if (module, item) == ("SubtensorModule", "Uids") and p:
            sn = self.subnets.get(int(p[0]))
            return [] if sn is None else [[n.hotkey, n.uid] for n in sn.neurons]
        raise Unsupported(f"storage map {module}.{item}")

    # -- metagraph (computed from state, keyed exactly like the runtime's) ----------------
    def metagraph(self, sn: Subnet) -> dict:
        ns = sn.neurons
        p = sn.params
        mg: dict[str, Any] = {
            "netuid": sn.netuid,
            "name": list(sn.name.encode()),
            "symbol": list(sn.symbol.encode()),
            "network_registered_at": sn.registered_at,
            "owner_hotkey": sn.owner_hotkey,
            "owner_coldkey": sn.owner_coldkey,
            "block": self.head,
            "tempo": int(p["Tempo"]),
            "last_step": sn.last_epoch,
            "blocks_since_last_step": self.head - sn.last_epoch,
            "subnet_emission": 0,
            "alpha_in": sn.alpha_in,
            "alpha_out": 0,
            "tao_in": sn.tao_in,
            "alpha_out_emission": 0,
            "alpha_in_emission": 0,
            "tao_in_emission": 0,
            "pending_alpha_emission": sn.pending_server + sn.pending_validator,
            "pending_root_emission": 0,
            "subnet_volume": 0,
            "moving_price": {"bits": sn.moving_price},
            "rho": p.get("Rho"),
            "kappa": p.get("Kappa"),
            "min_allowed_weights": p.get("MinAllowedWeights"),
            "max_weights_limit": p.get("MaxWeightsLimit"),
            "weights_version": p.get("WeightsVersionKey"),
            "weights_rate_limit": p.get("WeightsSetRateLimit"),
            "activity_cutoff": p.get("ActivityCutoff"),
            "max_validators": p.get("MaxAllowedValidators"),
            "num_uids": len(ns),
            "max_uids": p.get("MaxAllowedUids"),
            "burn": p.get("Burn"),
            "difficulty": p.get("Difficulty"),
            "registration_allowed": p.get("NetworkRegistrationAllowed"),
            "pow_registration_allowed": False,
            "immunity_period": p.get("ImmunityPeriod"),
            "min_burn": p.get("MinBurn"),
            "max_burn": p.get("MaxBurn"),
            "adjustment_interval": p.get("AdjustmentInterval"),
            "target_regs_per_interval": p.get("TargetRegistrationsPerInterval"),
            "serving_rate_limit": p.get("ServingRateLimit"),
            "commit_reveal_weights_enabled": bool(p.get("CommitRevealWeightsEnabled")),
            "bonds_moving_avg": p.get("BondsMovingAverage"),
            "hotkeys": [n.hotkey for n in ns],
            "coldkeys": [n.coldkey for n in ns],
            "identities": [None for _ in ns],
            "axons": [n.axon for n in ns],
            "active": [n.active for n in ns],
            "validator_permit": [n.validator_permit for n in ns],
            "pruning_score": [],  # the runtime returns empty lists for these three (capture)
            "last_update": [n.last_update for n in ns],
            "emission": [n.emission for n in ns],
            "dividends": [n.dividends for n in ns],
            "incentives": [n.incentive for n in ns],
            "consensus": [n.consensus for n in ns],
            "trust": [],
            "rank": [],
            "block_at_registration": [n.registered_at for n in ns],
            "alpha_stake": [n.alpha_stake for n in ns],
            "tao_stake": [0 for _ in ns],
            "total_stake": [n.alpha_stake for n in ns],
            "tao_dividends_per_hotkey": [[n.hotkey, 0] for n in ns],
            "alpha_dividends_per_hotkey": [[n.hotkey, 0] for n in ns],
            "collateral_locked": [0 for _ in ns],
            "collateral_min": [0 for _ in ns],
            "collateral_earned": [0 for _ in ns],
            "identity": None,
        }
        # Subnet-level fields Lite doesn't model (difficulty bounds, liquid alpha, ...) take
        # the captured runtime's value; order follows the runtime's own key order.
        keys = self.d.metagraph_keys or tuple(mg)
        sample = self.d.metagraph_sample
        out = {k: mg[k] if k in mg else sample.get(k) for k in keys}
        out.update({k: v for k, v in mg.items() if k not in out})
        return out


# -- pure helpers (mirroring the pallet's, tested directly) ---------------------------------
def _folded(outs: list[yuma.EpochOutput], weights: list[int]) -> yuma.EpochOutput:
    """The subnet-level output of several mechanisms' epochs (mechanism.rs): u16 values
    weighted by each mechanism's budget share; combined and paid emissions summed, as
    runtimes from spec 499 do (mechanisms.fold_emission); active and permits ORed.
    Incentive stays per mechanism."""
    n = len(outs[0].active)
    fold16 = lambda name: mechanisms.fold([getattr(o, name) for o in outs], weights, U16_MAX)  # noqa: E731
    return yuma.EpochOutput(
        active=[any(o.active[u] for o in outs) for u in range(n)],
        new_validator_permit=[any(o.new_validator_permit[u] for o in outs) for u in range(n)],
        consensus=fold16("consensus"),
        incentive=outs[0].incentive,
        dividends=fold16("dividends"),
        validator_trust=fold16("validator_trust"),
        server_emission=[sum(o.server_emission[u] for o in outs) for u in range(n)],
        validator_emission=[sum(o.validator_emission[u] for o in outs) for u in range(n)],
        combined_emission=mechanisms.fold_emission(
            [o.combined_emission for o in outs], weights, summed=True
        ),
        stake_weight=fold16("stake_weight"),
    )


def _reset_bonds_for_subnet(sn: Subnet, uid: int) -> None:
    """run_epoch.rs reset_bonds_for_subnet (v602): with BondsResetOn, on a Yuma subnet only,
    take `uid` out of every bond row of every mechanism, and remove a row left empty.
    (24e1fc7b's do_reset_bonds covered mechanism 0 only and kept empty rows: D28.)"""
    if not sn.params.get("BondsResetOn") or sn.params.get("SubnetEpochConsensus") == "Null":
        return
    tables = [sn.bonds] + [sn.mechs[m].bonds for m in range(1, sn.mechanism_count) if m in sn.mechs]
    for table in tables:
        for row_uid, row in list(table.items()):
            kept = [(j, v) for j, v in row if j != uid]
            if len(kept) == len(row):
                continue
            if kept:
                table[row_uid] = kept
            else:
                del table[row_uid]


def is_valid_ip_address(ip_type: int, addr: int, allow_zero: bool) -> bool:
    """subnets/serving.rs is_valid_ip_address (exact): rejects 0 (unless allowed), IPv4
    >= u32::MAX and 127.0.0.1, IPv6 all-ones and ::1."""
    if not allow_zero and addr == 0:
        return False
    if ip_type == 4 and (addr >= 0xFFFFFFFF or addr == 0x7F000001):
        return False
    return not (ip_type == 6 and addr in ((1 << 128) - 1, 1))


def max_upscale(values: list[int]) -> list[int]:
    """vec_u16_max_upscale_to_u16: scale so the largest weight is 65535."""
    top = max(values, default=0)
    if top == 0:
        return list(values)
    return [int(v * U16_MAX // top) for v in values]


def max_limited(upscaled: list[int], limit: int) -> bool:
    """check_vec_max_limited: the largest normalised weight is within MaxWeightsLimit."""
    total = sum(upscaled)
    if total == 0:
        return True
    return max(upscaled) * U16_MAX // total <= limit


def ip_to_str(ip_type: int, ip: int) -> str:
    return str(ipaddress.IPv4Address(ip) if ip_type == 4 else ipaddress.IPv6Address(ip))
