"""Guard the rule that agents leave Renovate-managed values alone."""

from pathlib import Path

AGENTS = Path(__file__).resolve().parent.parent / "AGENTS.md"


def test_agents_forbid_manual_renovate_changes():
    guidance = " ".join(AGENTS.read_text().split())
    assert "NEVER manually change Renovate-managed digests or versions" in guidance
    assert "leave those updates to Renovate" in guidance
