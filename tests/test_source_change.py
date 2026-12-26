"""The one manifest line added to the bittensor-core sdist before the Windows build (D29).

A small stand-in sdist (the two files source_change.py reads) is built in tmp_path."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "spikes" / "windows_wheel" / "source_change.py"
spec = importlib.util.spec_from_file_location("source_change", SCRIPT)
sc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sc)

MANIFEST = """[package]
name = "bittensor-core-py"

[lib]
crate-type = ["cdylib"]

[dependencies]
bittensor-core = { path = "../bittensor-core" }
hex = "0.4.3"

[features]
default = ["ledger", "pq-prover"]
"""
LOCK = """[[package]]
name = "risc0-zkvm-platform"
version = "2.2.3"
source = "registry+https://github.com/rust-lang/crates.io-index"
"""


def sdist(tmp_path: Path, manifest: str = MANIFEST, lock: str = LOCK) -> Path:
    (tmp_path / "sdk" / "bittensor-core-py").mkdir(parents=True)
    (tmp_path / sc.MANIFEST).write_text(manifest, encoding="utf-8")
    (tmp_path / "Cargo.lock").write_text(lock, encoding="utf-8")
    return tmp_path


def test_adds_exactly_one_line_and_writes_its_diff(tmp_path) -> None:
    src = sdist(tmp_path / "src")
    diff = tmp_path / "source-changes.diff"
    assert sc.main(["source_change.py", str(src), str(diff)]) == 0
    after = (src / sc.MANIFEST).read_text(encoding="utf-8")
    assert after == MANIFEST.replace("[dependencies]\n", f"[dependencies]\n{sc.LINE}\n")
    assert sc.LINE == (
        'risc0-zkvm-platform = { version = "2.2.3", features = ["export-syscalls"] }'
    )
    lines = diff.read_text(encoding="utf-8").splitlines()
    added = [x for x in lines if x.startswith("+") and not x.startswith("+++")]
    removed = [x for x in lines if x.startswith("-") and not x.startswith("---")]
    assert added == [f"+{sc.LINE}"] and removed == []


@pytest.mark.parametrize(
    ("manifest", "lock", "why"),
    [
        (MANIFEST.replace("hex", f"{sc.LINE}\nhex"), LOCK, "already names"),
        (MANIFEST + "\n[dependencies]\nx = 1\n", LOCK, "exactly one"),
        (MANIFEST, LOCK.replace("2.2.3", "2.2.4"), "doesn't pin"),
    ],
    ids=["already-there", "two-tables", "another-version"],
)
def test_refuses_when_the_change_doesnt_fit(tmp_path, capsys, manifest, lock, why) -> None:
    src = sdist(tmp_path / "src", manifest, lock)
    before = (src / sc.MANIFEST).read_text(encoding="utf-8")
    assert sc.main(["source_change.py", str(src), str(tmp_path / "d.diff")]) == 1
    assert why in capsys.readouterr().err
    assert (src / sc.MANIFEST).read_text(encoding="utf-8") == before  # untouched
    assert not (tmp_path / "d.diff").exists()
