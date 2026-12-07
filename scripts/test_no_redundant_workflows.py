"""Enforce the redundant-workflow policy (agent-todo#515).

AGENTS.md forbids workflows that just execute a single test suite:
scripts/completion-check already collects every scripts/ test_* file, so a
trimmed test-only workflow duplicates ci.yml. The deleted workflow must stay
deleted, and the guidance surfaces must keep telling agents to remove
redundant workflows wholesale.
"""

from pathlib import Path

ROOT = Path(__file__).parents[1]

DELETED_WORKFLOW = ROOT / ".github/workflows/test-issue-reference-rewrite.yml"
RULE = (
    "When a workflow is redundant, delete the entire workflow file instead of "
    "trimming it; never leave a test-only workflow that duplicates ci.yml or a "
    "single test suite. When a reviewer says you can remove the whole "
    "workflow, delete the whole file."
)


def contains_rule(text):
    return " ".join(RULE.split()) in " ".join(text.split())


def test_redundant_workflow_stays_deleted():
    assert not DELETED_WORKFLOW.exists()


def test_rule_is_appended_to_progress_reporting():
    assert contains_rule((ROOT / "scripts/progress-reporting.txt").read_text())


def test_rule_is_inside_issue_selector_review_feedback_section():
    agent = (ROOT / ".opencode/agent/issue-selector.md").read_text()
    section = agent.split("## Handling Review Feedback", 1)[1].split("\n## ", 1)[0]
    assert contains_rule(section)
