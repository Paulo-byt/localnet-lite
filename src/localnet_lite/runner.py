"""Run a scenario (localnet_lite.scenario) against one chain through the SDK.

The same code drives Lite and Real: only the `bt.Client` differs. Needs the `sdk` extra.

On Real (the official localnet) two things happen first, as **setup**, and are reported
separately from the scenario's own steps:

- each role's coldkey is topped up from //Alice (the only funded account on localnet);
- just before the first `set_hyperparameter`, root (//Alice) sets AdminFreezeWindow to 0
  if it isn't already (with tempo 10 the default 10-block window rejects owner
  hyperparameter calls in all but the epoch block; Lite already uses 0: DECISIONS.md D8).
  It runs after the registrations because that order is the one that worked in the
  capture runs.
"""

from __future__ import annotations

import contextlib
import socket
import time
from dataclasses import asdict, dataclass, field

import bittensor as bt

from .dev_keys import dev_wallet
from .drand_timing import commit_moment
from .real_setup import open_admin_window
from .registration import burned_register
from .scenario import (
    CALLS,
    AddStake,
    AddSubnet,
    Register,
    RegisterSubnet,
    RemoveStake,
    Scenario,
    ServeAxon,
    SetHyperparameter,
    SetWeights,
    StartCall,
    WaitBlocks,
    WaitEpochs,
    epoch_target,
)

S = bt.storage.SubtensorModule
RAO = 10**9
# The official localnet's 0.25 s blocks occasionally drop a shielded registration; the
# reference subnet retries the same two errors (examples/reference_subnet/chain.py).
REGISTER_ATTEMPTS = 10
TRANSIENT_SHIELD_ERRORS = (
    "shielded inner expiration is not yet finalized",
    "The pool marked the extrinsic invalid after submission",
    "AncientBirthBlock",  # parity CI run 46405369378: a retry after a dropped attempt
    # parity CI runs 46411341691, 46414050051: a later re-signed attempt; the SDK's own
    # remedy for it is to re-sign and retry, which each attempt does (root cause open, D10)
    "BadProof",
)
# A Real-mode weight commit (commit-reveal on) rejected before inclusion, so nothing landed
# and a retry can't double it (docs/evidence/pool_flake.md): retried at the next good moment.
WEIGHT_COMMIT_ATTEMPTS = 3
COMMIT_REJECTED_BEFORE_INCLUSION = (
    "InvalidRevealRound",  # the SDK's reveal round fell behind the stored one at submission
    "The pool marked the extrinsic invalid after submission",  # a pulse overtook it (U5)
)
NEURON_FIELDS = ("uid", "hotkey", "axon", "validator_permit", "active")
# Yuma outputs as the SDK reports them (u16 / 65535); rank and trust are empty on the
# runtime (the SDK shows 0), consensus/incentive/dividends are computed each epoch.
YUMA_FIELDS = ("incentive", "dividends", "rank", "trust", "consensus")


@dataclass
class StepResult:
    index: int
    action: str
    role: str | None
    call: str
    expected_error: str | None
    success: bool
    error: str | None = None
    message: str = ""
    attempts: int = 1
    # each retried attempt's failure, "<error name>: <message>" (Real-mode evidence)
    retry_errors: list[str] = field(default_factory=list)
    waited_blocks: int = 0
    seconds: float = 0.0
    block: int | None = None  # the block its extrinsic landed in (a wait: the block reached)

    @property
    def as_expected(self) -> bool:
        if self.expected_error is None:
            return self.success
        return not self.success and self.error == self.expected_error


@dataclass
class RunResult:
    scenario: str
    backend: str  # "lite" or "real"
    endpoint: str
    steps: list[StepResult] = field(default_factory=list)
    setup: list[dict] = field(default_factory=list)
    netuid: int | None = None
    observed: dict = field(default_factory=dict)
    seconds: float = 0.0
    stopped_at: int | None = None  # the 1-based step that didn't go as expected
    fatal: str | None = None
    base_block: int | None = None  # the block the subnet was registered in
    other_netuids: dict[str, int] = field(default_factory=dict)  # add_subnet role -> netuid
    # Replayed at another run's block offsets (parity, D21): the steps that missed theirs
    align_misses: list[dict] = field(default_factory=list)
    aligned: bool = False

    @property
    def passed(self) -> bool:
        return self.fatal is None and self.stopped_at is None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["passed"] = self.passed
        return d


def publishable_host() -> str:
    """A local address the chain accepts in ServeAxon (it rejects exactly 127.0.0.1).

    127.0.0.2 routes to loopback on Linux and Windows; macOS configures only 127.0.0.1, so
    there the machine's primary IPv4 is used (found without sending a packet).
    """
    with contextlib.suppress(OSError), socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.2", 0))
        return "127.0.0.2"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("192.0.2.1", 9))  # TEST-NET-1: a UDP connect only picks a route
        return s.getsockname()[0]


def _error_of(r: bt.ExtrinsicResult) -> str | None:
    if r.success:
        return None
    return getattr(r.error, "name", None) or (r.message or "unknown error")


def _inclusion_block(r: bt.ExtrinsicResult) -> int | None:
    """The block an extrinsic landed in, from its id ("<block>-<index>")."""
    try:
        return int(str(r.extrinsic_id).split("-", 1)[0])
    except (TypeError, ValueError):
        return None


async def _execute(client: bt.Client, intent, wallet) -> tuple[bool, str | None, str, int | None]:
    try:
        r = await client.execute(intent, wallet)
    except bt.ChainError as e:
        return False, e.name or str(e), str(e), None
    return r.success, _error_of(r), r.message or "", _inclusion_block(r)


class Runner:
    def __init__(
        self,
        client: bt.Client,
        scenario: Scenario,
        backend: str,
        endpoint: str,
        align: list[int | None] | None = None,
    ):
        if backend not in ("lite", "real"):
            raise ValueError(f"backend must be 'lite' or 'real', not {backend!r}")
        self.client = client
        self.sc = scenario
        self.backend = backend
        # Dev keys (public secrets) are fine here: a scenario only ever runs on Lite or on
        # the Real-mode localnet, which is what dev_wallet()'s LNL_MODE check guards.
        self.wallets = {
            role: dev_wallet(name, allow_any_network=True) for role, name in scenario.roles.items()
        }
        self.result = RunResult(scenario.name, backend, endpoint)
        self.uids: dict[str, int] = {}
        self.weights_block: int | None = None  # block the last set_weights landed in
        self.observe_at: int | None = None  # pin observation reads to this block
        self._window_opened = False
        # Block offsets from the registration block, one per step, to land each extrinsic
        # at (parity replays Lite at Real's offsets: D21). None: as fast as it goes.
        self.align = align
        self.result.aligned = align is not None

    # -- setup (Real only) ----------------------------------------------------------------
    async def fund_roles(self) -> None:
        """Top each role's coldkey up from //Alice: the owner to the lock cost + 100 TAO,
        the others to 100 TAO."""
        alice = dev_wallet("alice", allow_any_network=True)
        lock = int(
            await self.client.runtime(
                bt.runtime_api.SubnetRegistrationRuntimeApi.get_network_registration_cost, []
            )
            or 0
        )
        for role, w in self.wallets.items():
            if w.name == "alice":
                continue
            # the owner pays the lock; an add_subnet role pays a later, doubled one
            if role == self.sc.owner:
                want = lock + 100 * RAO
            elif role in self.sc.subnet_owners:
                want = 4 * lock + 100 * RAO
            else:
                want = 100 * RAO
            have = int((await self.client.balances.get(w.coldkey.ss58_address)).rao)
            if have >= want:
                self.result.setup.append(
                    {"what": f"{role} ({w.name}) already holds {have / RAO:,.0f} TAO", "ok": True}
                )
                continue
            amount = (want - have) / RAO + 1
            ok, err, _, _ = await _execute(
                self.client, bt.Transfer(dest_ss58=w.coldkey.ss58_address, amount_tao=amount), alice
            )
            self.result.setup.append(
                {"what": f"fund {role} ({w.name}) with {amount:.0f} TAO from //Alice", "ok": ok}
                | ({"error": err} if err else {})
            )
            if not ok:
                raise RuntimeError(f"setup: funding {role} failed: {err}")

    async def open_admin_window(self) -> None:
        if self._window_opened or self.backend != "real":
            return
        self._window_opened = True
        done = await open_admin_window(self.client)
        if done["what"].startswith("root"):  # it changed something: report it as setup
            self.result.setup.append(done)

    # -- helpers --------------------------------------------------------------------------
    @property
    def netuid(self) -> int:
        assert self.result.netuid is not None
        return self.result.netuid

    async def _uid(self, role: str) -> int | None:
        if role in self.uids:
            return self.uids[role]
        mg = await self.client.subnets.metagraph(self.netuid)
        n = mg.by_hotkey(self.wallets[role].hotkey.ss58_address) if mg else None
        if n is not None:
            self.uids[role] = n.uid
        return None if n is None else n.uid

    async def _wait(self, blocks: int) -> None:
        target = await self.client.block() + blocks
        await self.client.wait_for_block(target, timeout=blocks * 30 + 60)

    def _target(self, i: int) -> int | None:
        """The block step i's extrinsic should land in, when replaying at given offsets."""
        if self.align is None or i < 2 or i > len(self.align) or self.result.base_block is None:
            return None
        off = self.align[i - 1]
        return None if off is None else self.result.base_block + off

    async def _clear_of_the_epoch_stagger(self) -> None:
        """Before a replayed registration: a new subnet's first epoch is staggered back by
        netuid mod tempo (init_new_network), saturating at block 0. On a fresh Lite chain the
        registration would land in block 1 and saturate, shifting every epoch against Real's;
        so register only once the chain is past one tempo."""
        tempo = int(await self.client.query(S.Tempo, [4095]) or 0)  # unused netuid: the default
        head = await self.client.block()
        if head < tempo:
            await self.client.wait_for_block(tempo, timeout=tempo * 30 + 60)

    async def _wait_until_landing_at(self, target: int | None) -> None:
        """Wait so that the next extrinsic lands in `target`: on Lite each one gets its own
        new block, so submit right after block target - 1 is produced."""
        if target is None:
            return
        head = await self.client.block()
        if head < target - 1:
            await self.client.wait_for_block(target - 1, timeout=(target - head) * 30 + 60)

    # -- steps ----------------------------------------------------------------------------
    async def step(self, i: int, step) -> StepResult:
        role = getattr(step, "as_", None)
        res = StepResult(i, step.action, role, CALLS[step.action], step.expect.error, True)
        w = self.wallets.get(role) if role else None
        t0 = time.monotonic()
        land_at = None if isinstance(step, WaitBlocks | WaitEpochs) else self._target(i)
        if i == 1 and self.align is not None:
            await self._clear_of_the_epoch_stagger()
        await self._wait_until_landing_at(land_at)
        if isinstance(step, RegisterSubnet):
            try:
                r = await self.client.execute(bt.RegisterSubnet(), w)
                res.success, res.error, res.message = r.success, _error_of(r), r.message or ""
                res.block = _inclusion_block(r)
                self.result.base_block = res.block
                if r.success:
                    self.result.netuid = int((r.data or {}).get("netuid") or 0) or None
                    if self.result.netuid is None:
                        res.success, res.error = False, "no netuid in the RegisterSubnet result"
            except bt.ChainError as e:
                res.success, res.error, res.message = False, e.name or str(e), str(e)
        elif isinstance(step, AddSubnet):
            try:
                r = await self.client.execute(bt.RegisterSubnet(), w)
                res.success, res.error, res.message = r.success, _error_of(r), r.message or ""
                res.block = _inclusion_block(r)
                if r.success:
                    self.result.other_netuids[role] = int((r.data or {}).get("netuid") or 0)
            except bt.ChainError as e:
                res.success, res.error, res.message = False, e.name or str(e), str(e)
        elif isinstance(step, Register):
            await self._register(res, w, role)
        elif isinstance(step, StartCall):
            netuid = self.result.other_netuids.get(role, self.netuid)  # an added subnet's
            res.success, res.error, res.message, res.block = await _execute(
                self.client, bt.StartCall(netuid=netuid), w
            )
        elif isinstance(step, SetHyperparameter):
            await self.open_admin_window()
            res.success, res.error, res.message, res.block = await _execute(
                self.client,
                bt.SetHyperparameter(netuid=self.netuid, name=step.name, value=step.value),
                w,
            )
        elif isinstance(step, ServeAxon):
            ip = step.ip or publishable_host()
            res.success, res.error, res.message, res.block = await _execute(
                self.client, bt.ServeAxon(netuid=self.netuid, ip=ip, port=step.port), w
            )
        elif isinstance(step, SetWeights):
            await self._set_weights(res, step, w, role)
        elif isinstance(step, WaitBlocks):
            await self._wait(step.blocks)
            res.waited_blocks = step.blocks
            res.block = await self.client.block()
        elif isinstance(step, AddStake | RemoveStake):
            hotkey = self.wallets[step.hotkey or role].hotkey.ss58_address
            if isinstance(step, AddStake):
                intent = bt.AddStake(
                    hotkey_ss58=hotkey,
                    netuid=self.netuid,
                    amount_tao=step.amount_tao,
                    slippage_protection=step.slippage_protection,
                )
            else:
                intent = bt.RemoveStake(
                    hotkey_ss58=hotkey,
                    netuid=self.netuid,
                    amount_alpha=step.amount_alpha,
                    slippage_protection=step.slippage_protection,
                )
            try:
                res.success, res.error, res.message, res.block = await _execute(
                    self.client, intent, w
                )
            except bt.BittensorError as e:  # e.g. "nothing to unstake"
                res.success, res.error, res.message = False, type(e).__name__, str(e)
        elif isinstance(step, WaitEpochs):
            # Epochs run every `tempo` blocks from the last one (L + kT). Count them from
            # the block the last weights landed in, not from when this step starts: over a
            # slow link an epoch can pass in between, and bonds would then see one more
            # EMA step on one chain than on the other.
            mg = await self.client.subnets.metagraph(self.netuid)
            last, tempo, now = int(mg.last_step), int(mg.tempo), await self.client.block()
            ref = self.weights_block if self.weights_block is not None else now
            target = epoch_target(last, tempo, ref, step.epochs)

            if now > target:
                res.message = f"already {now - target} blocks past the target epoch"
            wait = max(1, target + 1 - now)
            await self._wait(wait)
            res.waited_blocks = wait
            res.block = await self.client.block()
            self.observe_at = target + 1  # read the state right after that epoch
        res.seconds = round(time.monotonic() - t0, 2)
        if land_at is not None and res.block is not None and res.block != land_at:
            base = self.result.base_block or 0
            self.result.align_misses.append(
                {"step": i, "want_offset": land_at - base, "got_offset": res.block - base}
            )
        return res

    async def _register(self, res: StepResult, w, role: str) -> None:
        for attempt in range(1, REGISTER_ATTEMPTS + 1):
            res.attempts = attempt
            try:
                r = await burned_register(self.client, w, self.netuid, mode=self.backend)
                res.success, res.error, res.message = r.success, _error_of(r), r.message or ""
                res.block = _inclusion_block(r)
            except bt.ChainError as e:
                res.success, res.error, res.message = False, e.name or str(e), str(e)
            transient = not res.success and any(
                m in f"{res.error} {res.message}" for m in TRANSIENT_SHIELD_ERRORS
            )
            if not transient:
                break
            res.retry_errors.append(f"{res.error}: {res.message}"[:300])
            self.uids.pop(role, None)
            if await self._uid(role) is not None:  # it landed after all
                res.success, res.error, res.message = True, None, "registered (after a retry)"
                break
            if attempt < REGISTER_ATTEMPTS:
                await self._wait(1)
        if res.success:
            self.uids.pop(role, None)
            await self._uid(role)

    async def _set_weights(self, res: StepResult, step: SetWeights, w, role: str) -> None:
        uids: list[int] = []
        for target in step.weights:
            uid = await self._uid(target)
            if uid is None:
                res.success, res.error = False, f"role {target!r} is not registered"
                return
            uids.append(uid)
        me = await self._uid(role)
        if step.wait_rate_limit and me is not None:
            limit = int(await self.client.query(S.WeightsSetRateLimit, [self.netuid]) or 0)
            last = list(await self.client.query(S.LastUpdate, [self.netuid]) or [])
            last_update = int(last[me]) if me < len(last) else 0
            wait = max(0, last_update + limit - await self.client.block()) if last_update else 0
            if wait:
                await self._wait(wait)
                res.waited_blocks = wait
        timelocked = self.backend == "real" and bool(
            await self.client.query(S.CommitRevealWeightsEnabled, [self.netuid])
        )
        intent = bt.SetWeights(netuid=self.netuid, uids=uids, weights=list(step.weights.values()))
        for attempt in range(1, WEIGHT_COMMIT_ATTEMPTS + 1):
            res.attempts = attempt
            if timelocked:
                # a timelocked commit: submit just after a drand pulse, so the next pulse
                # can't overtake it in the pool, and not just before an epoch (D25)
                await commit_moment(self.client, self.netuid)
            r = None
            try:
                r = await self.client.execute(intent, w)
                res.success, res.error, res.message = r.success, _error_of(r), r.message or ""
            except bt.ChainError as e:
                res.success, res.error, res.message = False, e.name or str(e), str(e)
            text = f"{res.error or ''} {res.message}"
            rejected = any(m in text for m in COMMIT_REJECTED_BEFORE_INCLUSION)
            if res.success or not timelocked or not rejected or attempt == WEIGHT_COMMIT_ATTEMPTS:
                break
            # rejected before it was included, so nothing landed: a recovered flake if the
            # next try lands (parity notes it), never a second commit
            res.retry_errors.append(f"{res.error}: {res.message}"[:300])
        if r is not None:
            res.block = _inclusion_block(r)
            if r.success:
                self.weights_block = res.block

    # -- what the chain shows afterwards ----------------------------------------------------
    async def observe(self) -> dict:
        if self.result.netuid is None:
            return {}
        # Every read below is pinned to one block: over a slow link the reads span several
        # blocks, and an epoch passing mid-way would mix two states.
        at = self.observe_at if self.observe_at is not None else await self.client.block()
        mg = await self.client.subnets.metagraph(self.netuid, at)
        if mg is None:
            return {"exists": False}
        by_hotkey = {w.hotkey.ss58_address: role for role, w in self.wallets.items()}
        by_uid: dict[int, str] = {}
        neurons: dict[str, dict] = {}
        for n in mg.neurons:
            label = by_hotkey.get(n.hotkey, f"uid{n.uid}")
            by_uid[n.uid] = label
            neurons[label] = {
                **{f: getattr(n, f) for f in NEURON_FIELDS},
                **{f: float(getattr(n, f) or 0) for f in YUMA_FIELDS},
                "emission_rao": int(n.emission.rao),
                "alpha_stake_rao": int(n.alpha_stake.rao),
                "last_update": n.last_update,
                "block_at_registration": n.block_at_registration,
            }
        weights: dict[str, dict[str, int]] = {}
        bonds: dict[str, dict[str, int]] = {}
        for n in mg.neurons:
            for item, into in ((S.Weights, weights), (S.Bonds, bonds)):
                row = await self.client.query(item, [self.netuid, n.uid], block=at) or []
                if row:
                    into[by_uid[n.uid]] = {
                        by_uid.get(int(d), f"uid{int(d)}"): int(v)
                        for d, v in (tuple(x) for x in row)
                    }
        crv = await self.client.query(S.CommitRevealWeightsEnabled, [self.netuid], block=at)
        settings = {}
        for name in ("Yuma3On", "LiquidAlphaOn", "BondsPenalty", "Kappa", "BondsMovingAverage"):
            value = await self.client.query(getattr(S, name), [self.netuid], block=at)
            settings[name] = value if isinstance(value, bool) else int(value or 0)

        async def pool_of(netuid: int) -> dict:
            out = {}
            for name, item in (
                ("tao_in", S.SubnetTAO),
                ("alpha_in", S.SubnetAlphaIn),
                ("moving_price_bits", S.SubnetMovingPrice),
            ):
                value = await self.client.query(item, [netuid], block=at)
                out[name] = int(value["bits"] if isinstance(value, dict) else value or 0)
            return out

        pool = await pool_of(self.netuid)
        other_pools = {
            role: await pool_of(netuid) for role, netuid in self.result.other_netuids.items()
        }
        return {
            "block": mg.block,
            "pool": pool,
            "other_pools": other_pools,
            "num_uids": len(mg.neurons),
            "neurons": neurons,
            "weights": weights,
            "bonds": bonds,
            "yuma_settings": settings,
            "commit_reveal_weights_enabled": bool(crv),
            "tempo": mg.tempo,
        }

    async def run(self) -> RunResult:
        t0 = time.monotonic()
        try:
            if self.backend == "real":
                await self.fund_roles()
            for i, step in enumerate(self.sc.steps, 1):
                res = await self.step(i, step)
                self.result.steps.append(res)
                if not res.as_expected:
                    self.result.stopped_at = i
                    break
            self.result.observed = await self.observe()
        except Exception as e:  # report it; the caller decides the exit code
            self.result.fatal = f"{type(e).__name__}: {e}"[:500]
        self.result.seconds = round(time.monotonic() - t0, 1)
        return self.result


async def run_scenario(
    client: bt.Client,
    scenario: Scenario,
    backend: str,
    endpoint: str,
    align: list[int | None] | None = None,
) -> RunResult:
    """Run every step in order, stopping at the first one that doesn't go as expected.
    `align`: land each step's extrinsic at these block offsets from the registration."""
    async with client:
        return await Runner(client, scenario, backend, endpoint, align).run()


def block_offsets(run: dict) -> list[int | None]:
    """Each step's block offset from the subnet's registration block in a finished run
    (RunResult.to_dict()), for replaying another chain at the same offsets."""
    base = run.get("base_block")
    return [
        None if base is None or s.get("block") is None else int(s["block"]) - int(base)
        for s in run.get("steps") or []
    ]
