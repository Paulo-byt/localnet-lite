"""The GitHub workflows load the way GitHub loads them: no duplicate keys (PyYAML keeps the
last one silently, GitHub rejects the whole file) and no step fused onto the line before."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))


class StrictLoader(yaml.SafeLoader):
    pass


def _no_duplicates(loader, node, deep=False):
    seen = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in seen:
            raise yaml.constructor.ConstructorError(
                None, None, f"duplicate key {key!r}", key_node.start_mark
            )
        seen.add(key)
    return loader.construct_mapping(node, deep)


StrictLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _no_duplicates)


def test_there_are_workflows() -> None:
    assert len(WORKFLOWS) >= 5


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_workflow_has_no_duplicate_keys(path) -> None:
    doc = yaml.load(path.read_text(encoding="utf-8"), Loader=StrictLoader)
    assert "jobs" in doc
    for name, job in doc["jobs"].items():
        for step in job.get("steps", []):
            assert "uses" in step or "run" in step, (name, step)


def load(path: Path) -> dict:
    return yaml.load(path.read_text(encoding="utf-8"), Loader=StrictLoader)


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_every_action_is_pinned_to_a_full_sha_with_its_version(path) -> None:
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if re.match(r"\s*(- )?uses: \./(\.github/(workflows/[\w-]+\.yml|actions/[\w-]+))?$", line):
            continue  # this repository's own workflow or action, pinned by the commit itself
        if path.name == "action-release.yml" and re.fullmatch(
            r"\s*uses: Paulo-byt/localnet-lite@v\d+\.\d+\.\d+", line
        ):
            continue  # our own released action by its tag: what that workflow checks
        if re.match(r"\s*(- )?uses:", line):
            assert re.search(r"uses: [\w.-]+/[\w./-]+@[0-9a-f]{40} # v\d+(\.\d+)*$", line), (
                f"{path.name}:{n}: {line.strip()}"
            )


def test_the_action_pins_every_action_and_ships_its_scripts() -> None:
    """action.yml (the GitHub Action, docs/ACTION.md): pinned like the workflows, and every
    script it runs is in the repository and executable."""
    action = ROOT / "action.yml"
    text = action.read_text(encoding="utf-8")
    uses = [line for line in text.splitlines() if re.match(r"\s*(- )?uses:", line)]
    assert uses
    for line in uses:
        assert re.search(r"uses: [\w.-]+/[\w./-]+@[0-9a-f]{40} # v\d+(\.\d+)*$", line), line
    doc = load(action)
    assert doc["runs"]["using"] == "composite"
    scripts = re.findall(r"\$GITHUB_ACTION_PATH/(action/[\w.]+\.sh)", text)
    assert len(scripts) == 3
    for s in scripts:
        assert (ROOT / s).is_file(), s
    # executable in git, so the Action can run them on Linux and macOS
    import subprocess

    modes = subprocess.run(
        ["git", "ls-files", "-s", "action"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout
    for s in scripts:
        if s in modes:
            assert "100755 " in next(m for m in modes.splitlines() if m.endswith(s)), s


# Write scopes are allowed only on the jobs that need them.
WRITE_SCOPES = {
    ("pages.yml", "deploy"): {"pages", "id-token"},
    ("publish-pypi.yml", "publish"): {"id-token"},
    ("windows-wheel.yml", "build"): {"id-token", "attestations"},
    ("windows-wheel.yml", "release"): {"contents"},
    ("rerun-no-runner.yml", "rerun"): {"actions"},
    ("publish-pypi.yml", "tag"): {"contents"},
    ("upstream-watch.yml", "report"): {"issues"},
}


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_permissions_are_minimal(path) -> None:
    doc = load(path)
    top = doc.get("permissions")
    assert top is not None, f"{path.name}: no top-level permissions"
    assert all(v in ("read", "none") for v in (top or {}).values()), (path.name, top)
    for name, job in doc["jobs"].items():
        writes = {k for k, v in (job.get("permissions") or {}).items() if v == "write"}
        assert writes <= WRITE_SCOPES.get((path.name, name), set()), (path.name, name, writes)


def test_publish_runs_only_by_hand_and_defaults_to_testpypi() -> None:
    doc = load(Path(WORKFLOWS[0]).parent / "publish-pypi.yml")
    on = doc[True]  # YAML 1.1 reads the key `on` as True
    assert list(on) == ["workflow_dispatch"]
    assert on["workflow_dispatch"]["inputs"]["index"]["default"] == "testpypi"
    assert doc["jobs"]["publish"]["needs"] == "build"
    assert doc["jobs"]["publish"]["environment"]["name"] == "${{ inputs.index }}"


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_no_step_fused_onto_a_previous_line(path) -> None:
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        assert not re.search(r"\S\s+- (name|run|uses):", line), f"{path.name}:{n}: {line}"
