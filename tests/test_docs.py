"""The docs can't drift: every error message is in TROUBLESHOOTING.md, the quickstart blocks
exist and run (fresh-user CI), and relative links resolve (C)."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOCS = [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]
TROUBLESHOOTING = (ROOT / "docs" / "TROUBLESHOOTING.md").read_text(encoding="utf-8")

_spec = importlib.util.spec_from_file_location("rdc", ROOT / "scripts" / "run_doc_commands.py")
rdc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rdc)

# raise sites whose messages a user can see
RAISE = re.compile(
    r"raise (?:RealModeError|ScenarioError|ScaffoldError|RuntimeError|ValueError|"
    r"bt\.RpcConnectionError|SystemExit|DevKeysNotAllowed)\(\s*f?([\"'])(.+?)\1",
    re.S,
)
# Programmer errors no CLI path can trigger (checked here so new ones are a conscious choice).
INTERNAL = (
    "backend must be 'lite' or 'real'",
    "not enough data",  # lite/crv3.py: a short SCALE payload, always caught (the commit is skipped)
)
PRINTS = re.compile(r"\[(?:red|yellow)\]([^\[\"]{12,})")


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.replace("`", "").replace("\\n", " ")).lower()


def fragments(text: str) -> list[str]:
    """The literal parts of a message that a reader would search for (12+ characters)."""
    parts = re.split(r"\{[^}]*\}?", text)
    return [p.strip(" :;,.()") for p in parts if len(p.strip(" :;,.()")) >= 12]


def messages() -> list[tuple[str, str]]:
    out = []
    for path in sorted((ROOT / "src" / "localnet_lite").rglob("*.py")):
        if "lite/server.py" in path.as_posix():  # wire-level errors, shown via lnl-state error
            continue
        src = path.read_text(encoding="utf-8")
        for _q, msg in RAISE.findall(src):
            out += [(path.name, f) for f in fragments(msg)][:1]
        for msg in PRINTS.findall(src):
            out += [(path.name, f) for f in fragments(msg)][:1]
    return out


@pytest.mark.parametrize(("where", "fragment"), messages())
def test_every_error_message_is_in_troubleshooting(where, fragment) -> None:
    if fragment.startswith(INTERNAL):
        pytest.skip("internal programmer error, not user-facing")
    assert norm(fragment) in norm(TROUBLESHOOTING), f"{where}: {fragment!r} not documented"


def test_quickstart_has_runnable_blocks_for_both_shells() -> None:
    q = (ROOT / "docs" / "QUICKSTART.md").read_text(encoding="utf-8")
    for shell in ("powershell", "bash"):
        body = "\n".join(rdc.blocks(q, shell, "quickstart"))
        for step in ("lnl doctor", "lnl up", "reference_subnet.validator", "lnl new subnet"):
            assert step in body, (shell, step)


def test_readme_quickstart_is_three_commands() -> None:
    r = (ROOT / "README.md").read_text(encoding="utf-8")
    (block,) = rdc.blocks(r, "bash", "readme")
    assert len([ln for ln in block.splitlines() if ln.strip()]) == 3
    assert "codespaces.new/Paulo-byt/localnet-lite" in r and "LIMITATIONS.md" in r


def test_runner_clones_the_commit_under_test() -> None:
    md = "```bash quickstart\ngit clone https://github.com/Paulo-byt/localnet-lite\ncd x\n```\n"
    text = rdc.script(md, "bash", "quickstart", "/work/repo")
    assert text.startswith("set -euo pipefail")
    assert "git clone /work/repo localnet-lite" in text
    ps = rdc.script(md.replace("bash", "powershell"), "powershell", "quickstart", None)
    assert "$PSNativeCommandUseErrorActionPreference = $true" in ps


LINK = re.compile(r"\]\(([^)#\s]+)(?:#[^)]*)?\)")


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: p.name)
def test_relative_links_resolve(doc) -> None:
    if doc.name == "PROPOSAL.md":  # frozen Checkpoint 1 submission
        pytest.skip("frozen")
    for target in LINK.findall(doc.read_text(encoding="utf-8")):
        if "://" in target or target.startswith("mailto:"):
            continue
        assert (doc.parent / target).exists(), f"{doc.name}: broken link {target}"
