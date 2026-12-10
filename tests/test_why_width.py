"""`lnl why` fits the terminal: every view laid out to 80, 100 and 140 columns, nothing cut
or broken inside a word, and the same words in the same order as the unwrapped text."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest

from localnet_lite import why
from localnet_lite.lite import fork
from localnet_lite.lite.defaults import load_defaults
from localnet_lite.lite.state import Chain

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "mainnet"
WIDTHS = (80, 100, 140)


def forked(name: str) -> tuple[Chain, int]:
    fx = json.loads(gzip.decompress((FIXTURES / f"{name}.json.gz").read_bytes()))
    c = Chain(load_defaults())
    fork.load(c, fx, commit_reveal=False)
    return c, fx["netuid"]


def views() -> dict:
    """Each view's unwrapped text, keyed by name, as callables of the width."""
    c64, n64 = forked("sn64")
    c68, n68 = forked("sn68")
    miner = c64.op_why(n64, 21)  # weighted by 14 validators, consensus trims two weights
    validator = c64.op_why(n64, 1)  # bonds, dividends
    combined = c68.op_why(n68, 5)  # two mechanisms
    mech = c68.op_why(n68, 5, mechanism=1)
    return {
        "miner": lambda w: why.render(miner, width=w),
        "miner --detail": lambda w: why.render(miner, detail=True, width=w),
        "validator --detail": lambda w: why.render(validator, detail=True, width=w),
        "two mechanisms": lambda w: why.render_mechanisms(combined, width=w),
        "--mechanism 1 --detail": lambda w: why.render(mech, detail=True, width=w),
    }


VIEWS = views()


@pytest.mark.parametrize("width", WIDTHS)
@pytest.mark.parametrize("name", sorted(VIEWS))
def test_every_view_fits_the_terminal(name: str, width: int) -> None:
    text = VIEWS[name](width)
    flat = VIEWS[name](None)
    longest = max(len(line) for line in text.splitlines())
    assert longest < width, (name, width, longest)  # one column kept free (Windows consoles)
    assert text.split() == flat.split(), name  # nothing cut, no word broken
    assert why.NB not in text and why.NB not in flat
    # a continuation is indented under its own line, so it reads as part of it
    for prev, line in zip(text.splitlines(), text.splitlines()[1:], strict=False):
        if line and prev and line not in flat:
            assert len(line) - len(line.lstrip()) > len(prev) - len(prev.lstrip()) or (
                prev not in flat
            ), (name, width, line)


def test_the_arrow_stays_with_its_number() -> None:
    text = VIEWS["miner"](80)
    assert "uid 59   stake  22.6%   weight 0.2450   -> 5.5% of all ranks;" in text
    assert not any(line.rstrip().endswith("->") for line in text.splitlines())


def test_wide_terminals_keep_lines_whole() -> None:
    wide = VIEWS["miner"](140)
    assert any(len(line) > 100 for line in wide.splitlines())  # no needless wrapping
    assert wide.replace("\n", " ").split() == VIEWS["miner"](None).split()


def test_the_cli_uses_the_terminal_width(monkeypatch) -> None:
    from localnet_lite import cli

    for width in WIDTHS:
        monkeypatch.setenv("COLUMNS", str(width))
        assert cli._columns() == width


def test_fit_wraps_at_spaces_and_never_splits_a_glued_phrase() -> None:
    """The layout `lnl status` and `lnl fork` print through too (textfit.fit)."""
    from localnet_lite.textfit import NB, fit

    line = (
        "Mainnet's last epoch replays exactly on Lite's Yuma. Ask: "
        f"lnl{NB}why{NB}<uid>{NB}--netuid{NB}64"
    )
    for width in WIDTHS:
        out = fit(line, width)
        assert all(len(row) < width for row in out.splitlines())
        assert "lnl why <uid> --netuid 64" in out  # the command never splits
        assert NB not in out
    bullet = fit(
        "  - mainnet neurons are stand-ins: they can't sign; their weights stay as captured", 80
    )
    first, rest = bullet.splitlines()
    assert first.startswith("  - ") and rest.startswith("      ")  # hanging indent
    assert fit(line, None) == line.replace(NB, " ")  # no width: lines left as they are


REASONS = {
    "incentive": [
        "no validator with a permit gave it any weight",
        "consensus for it is 0: validators holding more than 50% of the active stake gave it no "
        "weight, so every weight it got was clipped to 0",
        "every weight it was given was dropped before consensus (from validators without a permit)",
        "only validators with no active stake weighted it (inactive, or no stake counted)",
        "its rank rounds to 0 at u16 precision",
    ],
    "dividends": [
        "it has no validator permit, so it holds no bonds",
        "it is inactive: it last set weights at block 8085461, more than 5000 blocks (the "
        "activity cutoff) before the epoch",
        "none of its stake counts (below the stake threshold)",
        "it holds no bonds yet (no weights kept on any miner)",
        "its bonds are on miners whose incentive is 0",
        "Null consensus pays dividends by stake, and it has none",
    ],
}


@pytest.mark.parametrize("width", WIDTHS)
def test_every_zero_reason_reads_as_one_sentence(width: int) -> None:
    """Each reason `lnl why` can give, in its text view: "<X> is 0 because <reason>.", with
    at most one colon, laid out to the width. --json keeps the reason's own words."""
    base = forked("sn64")[0].op_why(64, 1)  # a validator: both reasons get printed
    base["as_validator"]["permit"] = True
    cases = [("incentive", r) for r in REASONS["incentive"]]
    cases += [("dividends", r) for r in REASONS["dividends"]]
    cases.append(
        (
            "incentive",
            "Null consensus: only the highest-stake neuron (uid 0) sets incentive, and it gave "
            "this neuron no weight",
        )
    )
    for kind, reason in cases:
        r = json.loads(json.dumps(base))
        r["zero"] = {kind: reason}
        if kind == "incentive":
            r["as_miner"]["weighted_by"] = []
            r["as_miner"]["dropped"] = []
            r["as_validator"]["permit"] = False
            r["dividends_u16"] = 0
        flat = why.render(r)
        head = "Incentive is 0 because " if kind == "incentive" else "Dividends are 0 because "
        (sentence,) = [line.strip() for line in flat.splitlines() if head in line]
        assert sentence.count(":") <= 1, sentence  # never "is 0: ...: ..."
        if reason.startswith("Null consensus: only "):
            assert sentence == head + "under Null consensus only " + reason[21:] + "."
        else:
            assert sentence == head + reason + "."
        text = why.render(r, width=width)
        assert max(len(line) for line in text.splitlines()) < width
        assert text.split() == flat.split()


def test_json_keeps_each_reason_word_for_word() -> None:
    """--json is unchanged: the reasons in `zero` are _zero_reasons' own words."""
    r = forked("sn64")[0].op_why(64, 21)
    assert r["zero"]["dividends"].startswith("it is inactive: it last set weights at block ")
