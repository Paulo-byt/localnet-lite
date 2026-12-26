"""`lnl fork`: a mainnet subnet, as captured at one of its epochs, loaded into a fresh Lite chain.

The fixture is capture.py's (the same format the mainnet accuracy test replays). Loading it:

- the chain's head is set to the epoch's block, so registration ages, activity, immunity and
  the epoch schedule line up with mainnet;
- every mainnet neuron becomes a stand-in at its uid: its hotkey, coldkey, registration
  block, last update, the stake its epoch used, its weights and bonds and its last outputs.
  Stand-ins can't sign (their keys aren't here), so they never set new weights;
- the subnet's hyperparameters, its pool, and its epoch counter come along; the captured
  epoch is put in `lnl why`'s log, replayed through Lite's Yuma.

What's approximated is listed in `APPROXIMATIONS` (and docs/FORK.md); `load` returns the
ones that apply to this fork, and `lnl fork` prints them.
"""

from __future__ import annotations

from typing import Any

from . import mechanisms, pool

# Each approximation in one line (what `lnl fork` prints) and in full (docs/FORK.md).
SHORT = {
    "stand-ins": "mainnet neurons are stand-ins: they can't sign; their weights stay as captured",
    "stake": "stake frozen per neuron (child keys and root TAO x TaoWeight folded in)",
    "delegators": "delegators merged into each hotkey's own position",
    "emission": "emission split is the localnet's (18/41/41), no root dividends",
    "tao": "TAO emission share is Lite's (no other subnets, no maturity discount)",
    "pool": "pool keeps its depth: mainnet's pool liquidity tax isn't applied",
    "commits": "pending commit-reveal commits not copied",
    "axons": "axons cleared: nothing contacts mainnet machines",
    "params": "uncaptured hyperparameters keep the localnet's defaults",
}
APPROXIMATIONS = {
    "stand-ins": "Mainnet neurons are stand-ins: their keys aren't available, so they can't "
    "sign. Their weights stay as captured; after the activity cutoff they turn inactive and "
    "their weights stop counting, as a validator that stops setting weights would.",
    "stake": "Stake is frozen at the epoch's value per neuron: alpha with child and parent "
    "keys applied, plus root TAO x TaoWeight. Lite has no root network or child keys, so it "
    "changes only by what Lite pays and what you stake.",
    "delegators": "Each hotkey's stake is held as one position under its own coldkey "
    "(mainnet's individual delegators aren't copied).",
    "emission": "Emission uses the localnet's split (18% owner, 41% validators, 41% miners) "
    "with no root dividends; mainnet's per-subnet emission weights and root share are not "
    "applied.",
    "tao": "The pool is mainnet's at the epoch; other mainnet subnets aren't on Lite, so "
    "this subnet's share of TAO emission is Lite's, not mainnet's. That also leaves out "
    "mainnet's maturity discount (FlowPriceMaturityLambda), which lowers a subnet's share "
    "by how much of its stake hasn't matured.",
    "pool": "Lite applies no pool liquidity tax. Mainnet burns the same small fraction of "
    "each pool's TAO and alpha reserves every block (PoolLiquidityTaxBps, a yearly rate): "
    "the price stays the same, but the pool thins. A forked pool keeps its depth through "
    "lnl warp, so a swap on it slips less than the same swap would on mainnet later on.",
    "commits": "Pending commit-reveal commits aren't copied (they're encrypted to future "
    "drand rounds); stored weights are.",
    "axons": "Axons are cleared, so nothing on your laptop contacts mainnet machines.",
    "params": "Hyperparameters the capture doesn't read keep the localnet's defaults "
    "(WeightsSetRateLimit, MinAllowedWeights, MaxWeightsLimit, the registration burn).",
}


def _runtime_note(spec: int, lite_spec: int, mechanism_count: int = 1) -> str:
    if spec == lite_spec:
        return f"Runtime: mainnet spec {spec}, the same runtime as Lite's chain (D24)."
    if not mechanisms.emission_summed(spec):
        note = (
            f"Runtime: mainnet runtime {spec} vs Lite's {lite_spec}: identical epoch code "
            "except the two-mechanism emission fold, which Lite selects by the capture's spec "
            "(D27)."
        )
        if mechanism_count > 1:
            note += (
                f" This subnet has several mechanisms: the captured epoch is explained with "
                f"runtime {spec}'s fold (each uid's emission weighted by budget share), and "
                f"Lite's own later epochs sum it, as runtimes from "
                f"{mechanisms.EMISSION_SUM_SPEC} on do."
            )
        return note
    return (
        f"Runtime: mainnet runtime {spec} vs Lite's {lite_spec}: only this epoch's replay "
        "(above) compares the two; other differences between them aren't checked."
    )


def load(chain, fx: dict, *, commit_reveal: bool | None = None) -> dict:
    """Apply fixture `fx` to `chain` (a fresh lite/state.py Chain). Returns the fork's info:
    netuid, block, capture date, and the approximations that apply."""
    from localnet_lite import replay

    from .state import DEFAULT_NEURON_BURN_COST, Neuron, Subnet

    netuid, block = int(fx["netuid"]), int(fx["epoch_block"])
    p, nr, m = fx["params"], fx["neurons"], fx["mechs"][0]
    out = fx["outputs"]
    n = nr["n"]

    chain.head = max(chain.head, block)
    chain.globals["StakeThreshold"] = int(p["stake_threshold"])
    for genesis in chain.subnets.values():  # keep the genesis subnets' epochs in step
        genesis.last_epoch = block - 1

    params = dict(chain.d.subnet)
    params.update(
        {
            "Tempo": p["tempo"],
            "Kappa": p["kappa"],
            "BondsPenalty": p["bonds_penalty"],
            "BondsMovingAverage": p["bonds_moving_average"],
            "ActivityCutoffFactorMilli": p["activity_cutoff_factor_milli"],
            "MaxAllowedValidators": p["max_allowed_validators"],
            "MaxAllowedUids": max(p["max_allowed_uids"], n),
            "ImmunityPeriod": p["immunity_period"],
            # the subnet's own epoch, so a Null subnet stays Null after a warp (one elected
            # validator sets incentive, dividends follow stake) instead of running Yuma
            "SubnetEpochConsensus": p["consensus"],
            "Yuma3On": p["yuma3"],
            "LiquidAlphaOn": p["liquid_alpha"],
            "AlphaValues": list(p["alpha_values"]),
            "AlphaSigmoidSteepness": p["alpha_sigmoid_steepness"],
            "LiquidAlphaConsensusMode": p["liquid_alpha_consensus_mode"],
            "CommitRevealWeightsEnabled": (
                p["commit_reveal"] if commit_reveal is None else bool(commit_reveal)
            ),
            "RevealPeriodEpochs": p["reveal_period"],
            "Burn": DEFAULT_NEURON_BURN_COST,
            "MechanismCountCurrent": p["mechanisms"],
            "MechanismEmissionSplit": p.get("mechanism_split"),
        }
    )
    tw64 = ((int(p["tao_weight"]) << 32) // ((1 << 64) - 1)) << 32
    pl = fx.get("pool") or {}
    tao_in, alpha_in = int(pl.get("tao_in") or 0), int(pl.get("alpha_in") or 0)
    sn = Subnet(
        netuid=netuid,
        owner_coldkey=fx.get("owner_coldkey") or "",
        owner_hotkey=fx.get("owner_hotkey") or "",
        registered_at=0,
        name=fx.get("name") or f"mainnet-{netuid}",
        symbol=fx.get("symbol") or "",
        params=params,
        locked=tao_in,
        last_epoch=block,
        last_step=block,
        first_emission=block - 1,
        subtoken_enabled=True,
        alpha_out_issued=int(pl.get("alpha_out") or 0),
        tao_in=tao_in,
        alpha_in=alpha_in,
        epoch_index=int(fx.get("epoch_index") or 0),
        moving_price=pool.price_bits(alpha_in, tao_in) >> 32 if alpha_in else 0,
    )
    hotkeys, coldkeys = nr["hotkeys"], nr["coldkeys"]

    def at(xs: list | None, u: int, default: Any = 0) -> Any:
        return xs[u] if xs is not None and u < len(xs) else default

    for u in range(n):
        alpha = int(nr["alpha_stake"][u])
        neuron = Neuron(
            uid=u,
            hotkey=hotkeys[u],
            coldkey=coldkeys[u],
            registered_at=int(nr["block_at_registration"][u]),
            last_update=int(at(m["last_update"], u)),
            alpha_stake=alpha,
            emission=int(at(out.get("emission"), u)),
            incentive=int(at(m["outputs"]["incentive"], u)),
            dividends=int(at(out.get("dividends"), u)),
            consensus=int(at(m["outputs"]["consensus"], u)),
            validator_trust=int(at(out.get("validator_trust"), u)),
            validator_permit=bool(at(out.get("validator_permit"), u, False)),
            active=bool(at(out.get("active"), u, True)),
            stake_extra_bits=int(nr["tao_stake"][u]) * tw64,
        )
        sn.neurons.append(neuron)
        chain.owner_of.setdefault(hotkeys[u], coldkeys[u])
        if alpha:
            sn.stakes[(hotkeys[u], coldkeys[u])] = alpha
    sn.weights = {int(k): [(int(j), int(w)) for j, w in v] for k, v in m["weights"].items()}
    sn.bonds = {int(k): [(int(j), int(w)) for j, w in v] for k, v in m["outputs"]["bonds"].items()}
    for k_, mx in enumerate(fx["mechs"][1:], start=1):  # every other mechanism, the same way
        mech = sn.mechanism(k_)
        mech.weights = {int(k): [(int(j), int(w)) for j, w in v] for k, v in mx["weights"].items()}
        mech.bonds = {
            int(k): [(int(j), int(w)) for j, w in v] for k, v in mx["outputs"]["bonds"].items()
        }
        mech.last_update = {u: int(at(mx["last_update"], u)) for u in range(n)}
        mech.incentive = {u: int(at(mx["outputs"]["incentive"], u)) for u in range(n)}
        mech.consensus = {u: int(at(mx["outputs"]["consensus"], u)) for u in range(n)}
    if p["mechanisms"] > 1:
        sn.consensus0 = {u: int(at(m["outputs"]["consensus"], u)) for u in range(n)}
    chain.subnets[netuid] = sn

    rep = replay.compare(fx)
    inps, weights, _ = replay.explain_all(fx)
    verdict = (
        "the replay matches what mainnet stored"
        if rep.exact
        else "the replay DIFFERS from what mainnet stored"
    )
    sn.epoch_log.append(
        (
            block,
            inps,
            list(hotkeys),
            f"mainnet's epoch at block {block} (captured {fx['captured_at']}), replayed "
            f"through Lite's Yuma: {verdict}",
            weights,
            # how that runtime folded each uid's emission across mechanisms (D27)
            mechanisms.emission_summed(fx["spec_version"]),
        )
    )
    applies = [k for k in APPROXIMATIONS if k != "commits" or p["commit_reveal"]]
    spec, lite_spec = int(fx["spec_version"]), int(chain.d.spec_version)
    notes = [SHORT[k] for k in applies]
    if spec == lite_spec:
        notes.append(f"runtime {spec}, as Lite's chain")
    elif not mechanisms.emission_summed(spec):
        notes.append(
            f"runtime {spec} vs Lite's {lite_spec}: identical epoch code except the mechanism "
            "fold (D27)"
        )
        if p["mechanisms"] > 1:
            notes.append("Lite's epochs sum it across mechanisms; this one is explained weighted")
    else:
        notes.append(f"runtime {spec} vs Lite's {lite_spec}: compared by this replay only")
    long = [APPROXIMATIONS[k] for k in applies] + [_runtime_note(spec, lite_spec, p["mechanisms"])]
    info = {
        "netuid": netuid,
        "block": block,
        "captured_at": fx["captured_at"],
        "spec_version": fx["spec_version"],
        "neurons": n,
        "variant": replay.variant(fx),
        "replay_exact": rep.exact,
        "commit_reveal": params["CommitRevealWeightsEnabled"],
        "approximations": notes,
        "approximations_long": long,
    }
    chain.fork_info = info
    return info
