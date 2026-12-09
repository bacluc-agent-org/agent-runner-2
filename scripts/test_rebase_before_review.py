"""Require the rebase-before-review rule in the mandatory progress-reporting block."""

from pathlib import Path

POLICY = Path(__file__).parent / "progress-reporting.txt"


def test_progress_reporting_requires_rebase_before_review():
    rules = POLICY.read_text(encoding="utf-8").split("\n\n", 1)[0].lower()
    assert "before requesting review" in rules
    assert "rebase" in rules
    assert "current base" in rules
    assert "no longer needed" in rules
