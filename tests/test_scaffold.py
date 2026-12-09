"""`lnl new subnet`: the scaffold is the reference subnet, renders cleanly, and its own
tests pass (B)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from localnet_lite.cli import app
from localnet_lite.scaffold import MODULES, ScaffoldError, new_subnet, package_name

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "src" / "localnet_lite" / "templates" / "subnet"
runner = CliRunner()


@pytest.mark.parametrize("module", [m for m in MODULES if m != "__init__.py"])
def test_template_modules_are_the_reference_subnet(module) -> None:
    """No drift: the scaffold ships exactly the code CI runs as the reference subnet."""
    ours = (TEMPLATE / "package" / module).read_text(encoding="utf-8")
    ref = (ROOT / "examples" / "reference_subnet" / module).read_text(encoding="utf-8")
    assert ours.replace("\r\n", "\n") == ref.replace("\r\n", "\n")


def test_package_names() -> None:
    assert package_name("My-Subnet") == "my_subnet"
    assert package_name("sn9") == "sn9"
    for bad in ("9lives", "has space", "", "a" * 65, "class", "bittensor", "tests"):
        with pytest.raises(ScaffoldError):
            package_name(bad)


def test_new_subnet_renders_a_complete_project(tmp_path) -> None:
    root = new_subnet("my-subnet", tmp_path)
    files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    assert files == [
        "README.md",
        "my_subnet/__init__.py",
        "my_subnet/chain.py",
        "my_subnet/miner.py",
        "my_subnet/owner.py",
        "my_subnet/protocol.py",
        "my_subnet/validator.py",
        "pyproject.toml",
        "scenario.yaml",
        "tests/test_miner.py",
        "tests/test_on_chain.py",
        "tests/test_protocol.py",
    ]
    for f in root.rglob("*"):
        if f.is_file():
            text = f.read_text(encoding="utf-8")
            assert "__PACKAGE__" not in text and "__NAME__" not in text, f
            assert "examples.reference_subnet" not in text, f
    assert "python -m my_subnet.miner" in (root / "my_subnet" / "miner.py").read_text()
    from localnet_lite.scenario import load

    assert load(root / "scenario.yaml").name == "my-subnet"


def test_refuses_an_existing_non_empty_folder(tmp_path) -> None:
    (tmp_path / "taken").mkdir()
    (tmp_path / "taken" / "keep.txt").write_text("mine")
    with pytest.raises(ScaffoldError, match="isn't empty"):
        new_subnet("taken", tmp_path)
    assert (tmp_path / "taken" / "keep.txt").read_text() == "mine"


def test_cli(tmp_path) -> None:
    r = runner.invoke(app, ["new", "subnet", "sn-demo", "--dir", str(tmp_path)])
    assert r.exit_code == 0, r.output
    assert "python -m sn_demo.owner" in r.output and (tmp_path / "sn-demo").is_dir()
    r = runner.invoke(app, ["new", "subnet", "9bad", "--dir", str(tmp_path)])
    assert r.exit_code == 2 and "invalid subnet name" in r.output


def test_the_generated_project_passes_its_own_tests(tmp_path) -> None:
    """Offline, no edits: the scaffold's tests run as written (the HTTP ones skip without
    the SDK)."""
    root = new_subnet("offline-check", tmp_path)
    p = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
        cwd=root,
        capture_output=True,
        encoding="utf-8",
        timeout=300,
    )
    assert p.returncode == 0, p.stdout + p.stderr
    assert "passed" in p.stdout
