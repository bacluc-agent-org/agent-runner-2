"""Guard the rule that agents leave Renovate-managed values alone."""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
RULE_SOURCES = ["AGENTS.md", "scripts/progress-reporting.txt"]


@pytest.mark.parametrize("source", RULE_SOURCES)
def test_agents_forbid_manual_renovate_changes(source):
    guidance = " ".join((ROOT / source).read_text().split())
    assert "NEVER manually change Renovate-managed digests or versions" in guidance
    assert "leave those updates to Renovate" in guidance
