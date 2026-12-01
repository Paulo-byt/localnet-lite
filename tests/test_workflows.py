"""The GitHub workflows load the way GitHub loads them: no duplicate keys (PyYAML keeps the
last one silently, GitHub rejects the whole file) and no step fused onto the line before."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

WORKFLOWS = sorted((Path(__file__).resolve().parents[1] / ".github" / "workflows").glob("*.yml"))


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


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_no_step_fused_onto_a_previous_line(path) -> None:
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        assert not re.search(r"\S\s+- (name|run|uses):", line), f"{path.name}:{n}: {line}"
