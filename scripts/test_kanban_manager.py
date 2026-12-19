from pathlib import Path


ROOT = Path(__file__).parents[1]
AGENT = (ROOT / ".opencode/agent/kanban-manager.md").read_text(encoding="utf-8")
WORKFLOW = (ROOT / ".github/workflows/opencode.yml").read_text(encoding="utf-8")


def test_manager_fails_closed_on_project_discovery_errors_and_partial_data():
    required = (
        "Project discovery is a prerequisite",
        "stop without mutating the project or dispatching workflows",
        "rate limited",
        "quota exhaustion",
        "malformed JSON",
        "truncated",
        "Do not substitute REST issue, pull-request, or status data",
        "never operate on a partial listing",
    )
    for phrase in required:
        assert phrase in AGENT


def test_manager_limits_project_statuses_and_mutations():
    assert "exactly these statuses" in AGENT
    for status in ("backlog", "prioritized", "refined", "in progress", "agent review", "human review"):
        assert f"`{status}`" in AGENT
    for phrase in (
        "Only transition an existing project item",
        "Never edit other fields, item content, project settings, or project membership",
        "Do not create, delete, rename, or infer projects",
        "Add only the discovered issue or pull-request URLs",
    ):
        assert phrase in AGENT


def test_manager_requires_absolute_validated_evidence():
    for phrase in (
        "absolute GitHub URLs",
        "Evidence must be an absolute GitHub URL",
        "validated repository",
        "refuse to report or act on relative, guessed, or user-supplied URLs",
    ):
        assert phrase in AGENT


def test_opencode_workflow_can_mutate_organization_projects():
    permissions = WORKFLOW.split("permissions:", 1)[1].split("jobs:", 1)[0]
    assert "repository-projects: write" in permissions
