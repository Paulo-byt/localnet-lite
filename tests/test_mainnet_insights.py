"""scripts/mainnet_insights.py (Phase 8D, Part D): the classification and the summary.
CI's test job regenerates the full insights from the stored epochs (`--check`)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("insights", ROOT / "scripts" / "mainnet_insights.py")
insights = importlib.util.module_from_spec(spec)
spec.loader.exec_module(insights)


def test_every_cause_lnl_why_gives_has_a_category() -> None:
    from localnet_lite import why

    source = (ROOT / "src" / "localnet_lite" / "why.py").read_text(encoding="utf-8")
    body = source[source.index("def _zero_reasons") : source.index("_DROP = {")]
    for prefix, code in insights.CAUSES:
        assert prefix in body, prefix  # the texts this script maps are still why's
        assert code in insights.LABELS
    assert why is not None
    with pytest.raises(ValueError, match="doesn't know"):
        insights.cause("a new reason")


def epoch(net: int, **kw) -> dict:
    base = {
        "netuid": net, "mechanism": 0, "epoch_block": 100 + net,
        "captured_at": f"2026-12-05T06:0{net}:00Z", "consensus": "Yuma", "commit_reveal": True,
        "uids": 8, "validator_permits": 1, "uids_with_incentive": 2, "top_uid": 1,
        "top_share": 0.5, "owner_uid": 0, "owner_share": 0.0,
        "miners": {"earned": 2, "no_weight": 5}, "earning_miners_with_a_clipped_weight": 1,
        "dropped_by": {},
    }  # fmt: skip
    return base | kw


def test_the_summary_adds_up() -> None:
    s = insights.summarize(
        [
            epoch(1, top_share=0.95, owner_share=0.6),
            epoch(2, miners={"earned": 1, "dropped": 2}, dropped_by={"no_permit": 2}),
        ]
    )
    assert s["miners"] == 10 and s["zero_incentive"] == 7
    assert s["outcomes"] == {"earned": 3, "no_weight": 5, "dropped": 2}
    assert (s["top_uid_at_least_half"], s["top_uid_at_least_90pct"]) == (2, 1)
    assert (s["owner_at_least_half"], s["owner_any"]) == (1, 1)
    assert s["captured"] == {"from": "2026-12-05T06:01:00Z", "to": "2026-12-05T06:02:00Z"}
    text = insights.markdown(s)
    assert "the usual reason (71.4% of cases)" in text  # 5 of the 7 zeros had no weight
    assert "winner-takes-all" in text and "burn" in text and "newly registered" in text
    assert "wrongdoing" in text  # the owner-hotkey finding says the data can't judge intent
    assert "What this data can't show" in text and insights.REPRO in text
    assert "netuid" not in text  # aggregate only: per-subnet detail is in the JSON
    assert insights.svg(s).startswith("<svg") and "How incentive is distributed" in insights.svg(s)


def test_the_committed_insights_are_consistent() -> None:
    data = json.loads((ROOT / "docs" / "evidence" / "mainnet_insights.json").read_text("utf-8"))
    assert data["subnets"] == 133 and data["epochs"] == len(data["per_epoch"])
    assert sum(data["outcomes"].values()) == data["miners"]
    assert data["zero_incentive"] == data["miners"] - data["outcomes"]["earned"]
    md = (ROOT / "docs" / "evidence" / "mainnet_insights.md").read_text("utf-8")
    assert insights.headline(data) in md
