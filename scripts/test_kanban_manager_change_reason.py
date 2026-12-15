"""Require a stated reason for kanban-manager changes.

scripts/progress-reporting.txt is appended to every coordinator prompt and
the kanban-manager workflow dispatches from .opencode/agent/kanban-manager.md,
so a change to either must open its PR with a Reason paragraph and answer
review why-questions with it.
"""

from pathlib import Path

ROOT = Path(__file__).parent.parent


def test_kanban_manager_change_requires_reason_paragraph():
    progress = (ROOT / "scripts/progress-reporting.txt").read_text(encoding="utf-8")
    manager = (ROOT / ".opencode/agent/kanban-manager.md").read_text(encoding="utf-8")
    for required in (
        "Reason:",
        "Evidence:",
        "Expected effect:",
        ".opencode/agent/kanban-manager.md",
        ".github/workflows/kanban-manager.yml",
        "Review why-questions:",
    ):
        assert required in progress, f"progress-reporting.txt must contain {required!r}"
    for required in ("Reason paragraph", "why-questions in-thread"):
        assert required in manager, f"kanban-manager.md must contain {required!r}"
