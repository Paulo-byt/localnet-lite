"""`lnl why`: why a neuron got its incentive, dividends and emission in one epoch, in words.

`explain` reruns the epoch (lite/yuma.py) with a trace and reads the answer off its
intermediates: which validators weighted the neuron and with how much stake, what consensus
clipped, what was dropped and why, which bonds earned its dividends, and its share of the
epoch's emission. On Lite the inputs are the ones Lite's own epoch used (exact). In Real
mode they're read off the chain and replayed (capture.py, replay.py), and the result says
whether the replay matches what the chain stored.

Pure Python (no SDK), so the Lite server can answer `why` itself. `render` turns the result
into text: a short default for reading on camera, or every step with `detail`.
"""

from __future__ import annotations

from localnet_lite.lite import fixed as fx
from localnet_lite.lite import yuma
from localnet_lite.textfit import NB, fit

ONE = 1 << 32
RAO = 10**9
SHOW = 5  # rows in the short output


def _f(x: int) -> float:
    return x / ONE


def _short(key: str | None) -> str:
    return f"{key[:6]}...{key[-4:]}" if key and len(key) > 12 else (key or "")


def traced_epoch(inp: yuma.EpochInput) -> tuple[yuma.EpochTrace, yuma.EpochOutput]:
    """The epoch and its trace, once, for `explain(..., run=...)`."""
    t = yuma.EpochTrace()
    return t, yuma.epoch(inp, t)


def explain(
    inp: yuma.EpochInput,
    uid: int,
    *,
    netuid: int,
    block: int,
    source: str,
    hotkeys: list[str] | None = None,
    stored: dict | None = None,
    run: tuple[yuma.EpochTrace, yuma.EpochOutput] | None = None,
) -> dict:
    """Everything `lnl why` says about `uid` in the epoch `inp` describes, as plain data.

    `stored` (optional) is what the chain stored for that epoch, field -> per-uid list; the
    result then says whether the replay matches it (Real mode). `run` (optional) is
    `traced_epoch(inp)`, to explain many uids of one epoch without rerunning it."""
    n = inp.n
    if not 0 <= uid < n:
        raise ValueError(f"uid {uid} is not on subnet {netuid} (it has uids 0 to {n - 1})")
    t, out = run if run is not None else traced_epoch(inp)
    hk = hotkeys or [""] * n
    total_rank = sum(t.ranks)

    # -- as a miner: who weighted it, what consensus did, what was dropped ---------------------
    weighted = []
    for i, row in enumerate(t.weights):
        w = dict(row).get(uid)
        if not w:  # no entry, or a weight of 0: it gave this neuron nothing
            continue
        c = dict(t.clipped[i]).get(uid, 0)
        contrib = fx.mul(t.active_stake[i], c)
        reason = None
        if t.active_stake[i] == 0:
            reason = "inactive" if t.inactive[i] else "no stake counted"
        weighted.append(
            {
                "validator": i,
                "hotkey": hk[i],
                "stake_share": _f(t.active_stake[i]),
                "weight": _f(w),
                "clipped_to": _f(c) if c < w else None,
                "rank": _f(contrib),
                "share_of_ranks": contrib / total_rank if total_rank else 0.0,
                "no_effect": reason,
            }
        )
    weighted.sort(key=lambda r: (-r["rank"], -r["weight"]))
    dropped = [
        {"validator": i, "hotkey": hk[i], "reason": why}
        for (i, j), why in sorted(t.dropped.items())
        if j == uid and not (why == "self" and i == uid)
    ]
    self_weight = (uid, uid) in t.dropped
    miner = {
        "weighted_by": weighted,
        "dropped": dropped,
        "self_weight_dropped": self_weight,
        "consensus": _f(t.consensus[uid]) if t.consensus else 0.0,
        "clipped": sum(1 for r in weighted if r["clipped_to"] is not None),
        "rank": _f(t.ranks[uid]),
    }

    # -- as a validator: permit, stake, trust, the bonds that paid its dividends -----------------
    bonds = []
    if not inp.null and t.ema_bonds_norm:
        for j, b in t.ema_bonds_norm[uid]:
            earned = fx.mul(b, t.incentive[j])
            bonds.append(
                {
                    "miner": j,
                    "hotkey": hk[j],
                    "bond_share": _f(b),
                    "miner_incentive": _f(t.incentive[j]),
                    "earns": _f(earned),
                }
            )
        bonds.sort(key=lambda r: -r["earns"])
    validator = {
        "permit": bool(t.permits[uid]),
        "new_permit": bool(out.new_validator_permit[uid]),
        "active": not t.inactive[uid],
        "last_update": inp.last_update[uid],
        "stake_share": _f(t.stake[uid]),
        "active_stake_share": _f(t.active_stake[uid]),
        "trust": _f(t.validator_trust[uid]) if t.validator_trust else 0.0,
        "bonds": bonds,
        "yuma3": inp.yuma3,
        "weights_dropped": sorted(
            {why for (i, _), why in t.dropped.items() if i == uid and why != "self"}
        ),
    }

    rao = t.rao_emission
    result = {
        "netuid": netuid,
        "uid": uid,
        "hotkey": hk[uid],
        "epoch_block": block,
        "source": source,
        "consensus_type": "Null" if inp.null else ("Yuma3" if inp.yuma3 else "Yuma"),
        "liquid_alpha": inp.liquid_alpha is not None,
        "incentive": out.incentive[uid] / 65535,
        "dividends": out.dividends[uid] / 65535,
        "incentive_u16": out.incentive[uid],
        "dividends_u16": out.dividends[uid],
        "emission_rao": out.combined_emission[uid],
        "epoch_emission_rao": rao,
        "miner_emission_rao": out.server_emission[uid],
        "validator_emission_rao": out.validator_emission[uid],
        "kappa": inp.kappa / 65535,
        "activity_cutoff": inp.activity_cutoff,
        "null_winner": t.null_winner,
        "as_miner": miner,
        "as_validator": validator,
        "zero": _zero_reasons(inp, t, out, uid, miner, validator),
    }
    if stored is not None:
        result["chain_check"] = _check(out, stored, uid)
    return result


def _zero_reasons(inp, t, out, uid, miner, validator) -> dict:
    """Why incentive or dividends are 0, when they are: the first cause in the epoch's order."""
    reasons = {}
    if out.incentive[uid] == 0:
        if inp.null:
            w = t.null_winner
            reasons["incentive"] = (
                f"Null consensus: only the highest-stake neuron (uid {w}) sets incentive, "
                "and it gave this neuron no weight"
            )
        elif not miner["weighted_by"]:
            if miner["dropped"]:
                kinds = sorted({d["reason"] for d in miner["dropped"]})
                reasons["incentive"] = (
                    "every weight it was given was dropped before consensus ("
                    + ", ".join(_DROP[k] for k in kinds)
                    + ")"
                )
            else:
                reasons["incentive"] = "no validator with a permit gave it any weight"
        elif miner["consensus"] == 0:
            reasons["incentive"] = (
                "consensus for it is 0: validators holding more than "
                f"{inp.kappa / 65535:.0%} of the active stake gave it no weight, so every "
                "weight it got was clipped to 0"
            )
        elif all(r["no_effect"] for r in miner["weighted_by"]):
            reasons["incentive"] = (
                "only validators with no active stake weighted it (inactive, or no stake counted)"
            )
        else:
            reasons["incentive"] = "its rank rounds to 0 at u16 precision"
    if out.dividends[uid] == 0 and not inp.null:
        if not validator["permit"]:
            reasons["dividends"] = "it has no validator permit, so it holds no bonds"
        elif not validator["active"]:
            reasons["dividends"] = (
                f"it is inactive: it last set weights at block {validator['last_update']}, more "
                f"than {inp.activity_cutoff} blocks (the activity cutoff) before the epoch"
            )
        elif validator["active_stake_share"] == 0:
            reasons["dividends"] = "none of its stake counts (below the stake threshold)"
        elif not validator["bonds"]:
            reasons["dividends"] = "it holds no bonds yet (no weights kept on any miner)"
        else:
            reasons["dividends"] = "its bonds are on miners whose incentive is 0"
    elif out.dividends[uid] == 0 and inp.null and not (inp.stake_bits or [0] * inp.n)[uid]:
        reasons["dividends"] = "Null consensus pays dividends by stake, and it has none"
    return reasons


# How the text view says these (the --json reasons stay as _zero_reasons words them)
_DROPPED = {
    "permit": "weights from validators without a permit",
    "self": "self-weights",
    "outdated": "weights set before it last registered",
    "commit": "weights committed before it last registered",
}
_NO_EFFECT = {"inactive": "it is inactive", "no stake counted": "none of its stake counts"}


def _because(reason: str) -> str:
    """A --json reason as the clause after "Incentive is 0 because" (no second colon)."""
    null = "Null consensus: only "
    if reason.startswith(null):
        return "under Null consensus only " + reason[len(null) :]
    return reason


_DROP = {
    "permit": "from validators without a permit",
    "self": "self-weights",
    "outdated": "set before it last registered",
    "commit": "committed before it last registered",
}


def _check(out: yuma.EpochOutput, stored: dict, uid: int) -> dict:
    """Does the replay match what the chain stored, for this uid and for the whole subnet?"""
    fields = {
        "incentive": out.incentive,
        "dividends": out.dividends,
        "consensus": out.consensus,
        "emission": out.combined_emission,
    }
    per_field = {}
    for name, lite in fields.items():
        chain = stored.get(name)
        if chain is None:
            continue
        equal = sum(1 for a, b in zip(lite, chain, strict=False) if a == b)
        per_field[name] = {"equal": equal, "of": min(len(lite), len(chain))}
    return {
        "all_equal": all(v["equal"] == v["of"] for v in per_field.values()),
        "fields": per_field,
    }


# -- text ------------------------------------------------------------------------------------


def _cut(weight: float, kept: float | None) -> str:
    """What consensus did to a weight: nothing, cut it to a value, or trimmed it by less than
    the 4 decimals shown (then the amount, so the two numbers don't read the same)."""
    if kept is None:
        return ""
    if weight - kept >= 0.00005:
        return f"; consensus cut it to {kept:.4f}"
    return f"; consensus trimmed it by {weight - kept:.1e}"


def _pct(x: float) -> str:
    return f"{x * 100:.1f}%"


def _alpha(rao: int) -> str:
    return f"{rao / RAO:,.3f} alpha"


def render(r: dict, detail: bool = False, width: int | None = None) -> str:
    """`lnl why`'s text: short by default (readable on camera), every step with `detail`,
    laid out for a terminal `width` columns wide (None: unwrapped)."""
    who = f"uid {r['uid']}" + (f" ({_short(r['hotkey'])})" if r["hotkey"] else "")
    lines = [
        f"Why {who} on subnet {r['netuid']} got what it got, epoch at block {r['epoch_block']}",
        f"  {r['source']}",
        "",
        f"  Incentive {r['incentive']:.4f}   Dividends {r['dividends']:.4f}   "
        f"Emission {_alpha(r['emission_rao'])}"
        + (
            f" ({_pct(r['emission_rao'] / r['epoch_emission_rao'])} of the epoch's "
            f"{_alpha(r['epoch_emission_rao'])})"
            if r["epoch_emission_rao"]
            else ""
        ),
    ]
    if r.get("mechanism") is not None:
        share = r.get("mechanism_share")
        part = f", {_pct(share)} of the subnet's emission" if share is not None else ""
        lines.insert(2, f"  Mechanism {r['mechanism']}{part}; the subnet combines its mechanisms.")
    m, v, zero = r["as_miner"], r["as_validator"], r["zero"]
    if r["consensus_type"] == "Null":
        lines += ["", f"  Null consensus: uid {r['null_winner']}, which has the highest stake, "
                  "alone sets incentive; dividends follow stake."]  # fmt: skip

    # miner
    head = len(lines)
    lines.append("")
    if m["weighted_by"]:
        clipped = f"; consensus cut {m['clipped']} of those weights" if m["clipped"] else ""
        n_w = len(m["weighted_by"])
        lines.append(
            f"  As a miner: {n_w} validator{'s' if n_w != 1 else ''} weighted it{clipped}."
        )
        rows = m["weighted_by"] if detail else m["weighted_by"][:SHOW]
        for w in rows:
            kept = _cut(w["weight"], w["clipped_to"])
            note = f"  (no effect: {_NO_EFFECT[w['no_effect']]})" if w["no_effect"] else ""
            lines.append(
                f"    uid {w['validator']:<4} stake {_pct(w['stake_share']):>6}   "
                f"weight {w['weight']:.4f}   ->{NB}{_pct(w['share_of_ranks'])} of all ranks"
                + kept
                + note
            )
        if not detail and len(m["weighted_by"]) > SHOW:
            lines.append(f"    ... {len(m['weighted_by']) - SHOW} more (--detail)")
    if m["dropped"]:
        by = {}
        for d in m["dropped"]:
            by.setdefault(d["reason"], []).append(str(d["validator"]))
        for reason, uids in by.items():
            lines.append(f"    Dropped {_DROPPED[reason]}: uid {', '.join(uids)}")
    is_validator = v["permit"] or r["dividends_u16"] > 0
    if "incentive" in zero and (m["weighted_by"] or m["dropped"] or not is_validator):
        lines.append(f"  Incentive is 0 because {_because(zero['incentive'])}.")
    elif m["weighted_by"]:
        lines.append(f"  Its incentive is its share of all ranks: {r['incentive']:.4f}.")

    if len(lines) == head + 1:  # nothing to say as a miner
        lines.pop()

    # validator
    if not is_validator and v["new_permit"]:
        lines.append(
            "  It holds a validator permit from the next epoch (its stake is among the top)."
        )
    if is_validator:
        lines.append("")
        state = ("active" if v["active"] else "inactive") + (
            ", validator permit" if v["permit"] else ", no permit"
        )
        lines.append(
            f"  As a validator: {state}, {_pct(v['active_stake_share'])} of the active stake, "
            f"trust {v['trust']:.3f}."
        )
        bonds = v["bonds"] if detail else v["bonds"][:SHOW]
        if bonds:
            lines.append("    Dividends come from its bonds on miners with incentive:")
            for b in bonds:
                lines.append(
                    f"      miner uid {b['miner']:<4} bond share {_pct(b['bond_share']):>6} x "
                    f"incentive {b['miner_incentive']:.4f} ->{NB}{b['earns']:.5f}"
                )
            if not detail and len(v["bonds"]) > SHOW:
                lines.append(f"      ... {len(v['bonds']) - SHOW} more (--detail)")
            if v["yuma3"]:
                lines.append(
                    "    (Yuma3: that sum times its active stake, normalized over validators.)"
                )
    if "dividends" in zero and (v["permit"] or r["incentive_u16"] == 0):
        lines.append(f"  Dividends are 0 because {_because(zero['dividends'])}.")

    if detail:
        lines += [
            "",
            f"  Detail: kappa {r['kappa']:.3f}, activity cutoff {r['activity_cutoff']} blocks, "
            f"{r['consensus_type']}" + (" with liquid alpha" if r["liquid_alpha"] else ""),
            f"  Paid this epoch: as a miner {_alpha(r['miner_emission_rao'])}, as a validator "
            f"{_alpha(r['validator_emission_rao'])} (before the validator take split).",
        ]
    if "chain_check" in r:
        c = r["chain_check"]
        verdict = "matches" if c["all_equal"] else "DIFFERS from"
        parts = ", ".join(f"{k} {x['equal']}/{x['of']}" for k, x in c["fields"].items())
        lines += ["", f"  This replay {verdict} what the chain stored ({parts})."]
    return fit("\n".join(lines), width)


def explain_mechanisms(
    inps: list[yuma.EpochInput],
    weights: list[int],
    uid: int,
    *,
    netuid: int,
    block: int,
    source: str,
    hotkeys: list[str] | None = None,
    emission_summed: bool = True,
) -> dict:
    """A subnet with several mechanisms: each mechanism's result for `uid`, its share of the
    epoch's emission, and the subnet-level values those fold into (mechanism.rs). The
    emission is summed across mechanisms on runtimes from spec 499, and Lite's chain; pass
    `emission_summed=False` for an epoch from an older runtime (mechanisms.fold_emission)."""
    from localnet_lite.lite import mechanisms

    outs = [yuma.epoch(inp) for inp in inps]
    n = inps[0].n
    if not 0 <= uid < n:
        raise ValueError(f"uid {uid} is not on subnet {netuid} (it has uids 0 to {n - 1})")
    rows = []
    for m, (inp, out, w) in enumerate(zip(inps, outs, weights, strict=True)):
        rows.append(
            {
                "mechanism": m,
                "share": w / (1 << 64),
                "incentive": out.incentive[uid] / 65535,
                "dividends": out.dividends[uid] / 65535,
                "emission_rao": out.combined_emission[uid],
                "miner_emission_rao": out.server_emission[uid],
                "validator_emission_rao": out.validator_emission[uid],
                "epoch_emission_rao": inp.rao_emission or 0,
            }
        )
    fold16 = lambda name: mechanisms.fold([getattr(o, name) for o in outs], weights, 65535)  # noqa: E731
    combined = {
        "dividends": fold16("dividends")[uid] / 65535,
        "consensus": fold16("consensus")[uid] / 65535,
        "emission_rao": mechanisms.fold_emission(
            [o.combined_emission for o in outs], weights, emission_summed
        )[uid],
        "miner_emission_rao": sum(o.server_emission[uid] for o in outs),
        "validator_emission_rao": sum(o.validator_emission[uid] for o in outs),
        "emission_summed": emission_summed,
    }
    hk = hotkeys or [""] * n
    return {
        "netuid": netuid,
        "uid": uid,
        "hotkey": hk[uid],
        "epoch_block": block,
        "source": source,
        "mechanisms": rows,
        "combined": combined,
    }


def render_mechanisms(r: dict, width: int | None = None) -> str:
    """The combined view: each mechanism's part, and what they add up to, laid out for a
    terminal `width` columns wide (None: unwrapped)."""
    who = f"uid {r['uid']}" + (f" ({_short(r['hotkey'])})" if r["hotkey"] else "")
    lines = [
        f"Why {who} on subnet {r['netuid']} got what it got, epoch at block {r['epoch_block']}",
        f"  {r['source']}",
        "",
        f"  This subnet runs {len(r['mechanisms'])} mechanisms; each scores its own weights on "
        "its share of the epoch's emission:",
    ]
    for m in r["mechanisms"]:
        lines.append(
            f"    mechanism {m['mechanism']} ({_pct(m['share'])} of the emission): "
            f"incentive {m['incentive']:.4f}   dividends {m['dividends']:.4f}   "
            f"emission {_alpha(m['emission_rao'])}"
        )
    c = r["combined"]
    # from runtime 499 the stored emission is the mechanisms' sum; before, it was weighted
    # by each mechanism's share a second time (lite/mechanisms.py, D27)
    stored = (
        "dividends weighted by each mechanism's share; emission the mechanisms' added up"
        if c.get("emission_summed", True)
        else "each mechanism's value weighted by its share; runtimes before spec 499 weighted "
        "each mechanism's emission by its share a second time, so it is below what was paid"
    )
    lines += [
        "",
        f"  Paid this epoch: as a miner {_alpha(c['miner_emission_rao'])}, as a validator "
        f"{_alpha(c['validator_emission_rao'])} (the mechanisms' payments added up).",
        f"  As the chain stores it: dividends {c['dividends']:.4f}, emission "
        f"{_alpha(c['emission_rao'])} ({stored}).",
        f"  One mechanism in full: lnl why {r['uid']} --netuid {r['netuid']} --mechanism M",
    ]
    return fit("\n".join(lines), width)
