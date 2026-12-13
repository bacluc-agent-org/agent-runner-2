"""Tests for update_progress_comment: gh is faked, real process spawning is forbidden."""

import json
import re

import pytest

import update_progress_comment as upc

REPO = "bacluc-agent/agent-todo"
HEADINGS = (
    "### Management summary",
    "### Design decisions",
    "### Open PR",
    "### Verification evidence",
    "### Action runs",
)
OLD_URL = "https://github.com/bacluc-agent/agent-runner/actions/runs/100"
RUN_URL = "https://github.com/bacluc-agent/agent-runner/actions/runs/200"
PR_URL = "https://github.com/bacluc-agent/agent-runner/pull/7"
FORK_PR_URL = "https://github.com/bacluc-agent/paratest/pull/1"


def _comment(comment_id, body, login="bacluc-agent", created_at="2026-09-26T20:00:00Z"):
    return {
        "id": comment_id,
        "html_url": f"https://github.com/{REPO}/issues/287#issuecomment-{comment_id}",
        "body": body,
        "user": {"login": login},
        "created_at": created_at,
    }


def _is_data_row(line):
    return line.startswith("| ") and not line.startswith("| Run") and not set(line) <= set("| -")


def _rows(body):
    return [line for line in body.split("\n") if _is_data_row(line)]


def _cells(row):
    """The five cells of a row; the empty last cell renders as '|  |'."""
    return [cell.strip() for cell in row.split("|")[1:-1]]


def _without_rows(body):
    return "\n".join(line for line in body.split("\n") if not _is_data_row(line))


def _body_with_rows(*rows):
    lines = upc.TEMPLATE.read_text(encoding="utf-8").split("\n")
    header = next(i for i, line in enumerate(lines) if line.startswith("| Run"))
    lines[header + 2 : header + 2] = list(rows)
    return "\n".join(lines)


def _no_subprocess(*args, **kwargs):
    raise AssertionError("test must not shell out")


class FakeGh:
    """Answers only the endpoints update_progress_comment uses; records every call."""

    def __init__(self, comments=(), login="bacluc-agent"):
        self.comments = list(comments)
        self.login = login
        self.calls = []
        self.written = []

    def __call__(self, *args):
        self.calls.append(args)
        if args[:2] == ("api", "user"):
            return self.login + "\n"
        if args[0] == "api" and args[1] == "--paginate" and args[2].startswith("repos/"):
            return json.dumps(self.comments) + "\n"
        if args[:3] == ("api", "-X", "POST") and args[3].endswith("/comments"):
            body = self._body(args)
            comment = _comment(max([c["id"] for c in self.comments] + [0]) + 1, body)
            self.comments.append(comment)
            self.written.append(body)
            return json.dumps(comment) + "\n"
        if args[:3] == ("api", "-X", "PATCH") and "/issues/comments/" in args[3]:
            comment = next(c for c in self.comments if str(c["id"]) in args[3])
            body = self._body(args)
            comment["body"] = body
            self.written.append(body)
            return json.dumps(comment) + "\n"
        raise AssertionError(f"unexpected gh call: {args}")

    def _body(self, args):
        field = next(arg for arg in args if arg.startswith("body=@"))
        with open(field.removeprefix("body=@"), encoding="utf-8") as handle:
            return handle.read()

    @property
    def mutating_calls(self):
        return [call for call in self.calls if call[0] == "api" and call[1] == "-X"]

    @property
    def list_calls(self):
        return [call for call in self.calls if call[1:2] == ("--paginate",)]


@pytest.fixture
def fake_gh(monkeypatch):
    def install(comments=(), login="bacluc-agent"):
        gh = FakeGh(comments, login)
        monkeypatch.setattr(upc, "run_gh", gh)
        monkeypatch.setattr(upc.subprocess, "run", _no_subprocess)
        monkeypatch.delenv("GH_TOKEN", raising=False)
        monkeypatch.delenv("GITHUB_TOKEN", raising=False)
        return gh

    return install


def _argv(*extra):
    return [
        "--issue",
        "287",
        "--repo",
        REPO,
        "--model",
        "opencode/big-pickle",
        "--run-url",
        RUN_URL,
        *extra,
    ]


class TestTemplate:
    def test_structure(self):
        lines = upc.TEMPLATE.read_text(encoding="utf-8").split("\n")
        assert lines[0] == "<!-- agent-progress -->"
        for heading in HEADINGS:
            assert lines.count(heading) == 1, heading
        positions = [lines.index(heading) for heading in HEADINGS]
        assert positions == sorted(positions)
        header = lines.index("| Run | Model | What happened | Result | Failure reason |")
        # Padding-agnostic: prettier pads the separator to the header column widths.
        assert re.match(r"^\|\s*-+(\s*\|\s*-+){4}\s*\|$", lines[header + 1]), lines[header + 1]
        details = lines.index("<details><summary>Context for subsequent runs</summary>")
        assert details > header and lines.index("</details>") > details

    def test_placeholders_cannot_pass_as_the_marker(self):
        for line in upc.TEMPLATE.read_text(encoding="utf-8").split("\n"):
            if line.startswith("<!-- agent-progress:"):
                assert "<!-- agent-progress -->" not in line


class TestFinish:
    def test_replaces_pending_row_and_keeps_everything_else(self, fake_gh, tmp_path):
        existing = _comment(
            333,
            _body_with_rows(
                f"| {OLD_URL} | opencode/big-pickle | no branch | ✅ completed |  |",
                f"| {RUN_URL} | opencode/big-pickle | run started | pending |  |",
            ),
        )
        gh = fake_gh([existing])
        output = tmp_path / "github-output.txt"

        assert (
            upc.main(
                _argv(
                    "--run-summary",
                    "second dispatch",
                    "--result",
                    "✅ completed",
                    "--mode",
                    "finish",
                    "--github-output",
                    str(output),
                )
            )
            == 0
        )

        assert [call[:4] for call in gh.mutating_calls] == [
            ("api", "-X", "PATCH", f"repos/{REPO}/issues/comments/333")
        ]
        assert len(gh.list_calls) == 1
        body = gh.written[0]
        assert body.count(RUN_URL) == 1
        assert _without_rows(body) == _without_rows(existing["body"])
        rows = _rows(body)
        assert [row.split("|")[1].strip() for row in rows] == [OLD_URL, RUN_URL]
        assert all(row.count("|") == 6 for row in rows)
        assert _cells(rows[1]) == [
            RUN_URL,
            "opencode/big-pickle",
            "second dispatch",
            "✅ completed",
            "",
        ]
        assert "comment_id=333" in output.read_text()

    def test_sets_open_pr_section_for_every_pr(self, fake_gh):
        gh = fake_gh([_comment(333, upc.TEMPLATE.read_text(encoding="utf-8"))])

        assert (
            upc.main(
                _argv(
                    "--result",
                    "✅ completed",
                    "--pr-url",
                    f"{FORK_PR_URL} {PR_URL}",
                    "--mode",
                    "finish",
                )
            )
            == 0
        )

        body = gh.written[0]
        section = body.split("### Open PR\n")[1].split("\n### ")[0]
        assert section.strip().split("\n") == [FORK_PR_URL, PR_URL]
        assert "the workflow replaces this line" not in body

    def test_keeps_placeholder_when_no_pr_url(self, fake_gh):
        gh = fake_gh([_comment(333, upc.TEMPLATE.read_text(encoding="utf-8"))])

        assert upc.main(_argv("--result", "✅ completed", "--pr-url", "", "--mode", "finish")) == 0

        body = gh.written[0]
        assert (
            "the workflow replaces this line"
            in body.split("### Open PR\n")[1].split("\n### ")[0]
        )

    def test_creates_comment_when_missing(self, fake_gh):
        gh = fake_gh(
            [_comment(999, "unrelated", login="someone-else", created_at="2026-09-27T00:00:00Z")]
        )

        assert (
            upc.main(_argv("--result", "⚠️ failed (coordinator exit failure)", "--mode", "finish"))
            == 0
        )

        body = gh.written[0]
        assert body.split("\n")[0] == "<!-- agent-progress -->"
        assert [_cells(row) for row in _rows(body)] == [
            [
                RUN_URL,
                "opencode/big-pickle",
                "run started",
                "⚠️ failed (coordinator exit failure)",
                "",
            ]
        ]


class TestEnsure:
    def test_ensure_and_finish_reuse_owned_marker_despite_newer_foreign_comments(self, fake_gh):
        mine = _comment(333, upc.TEMPLATE.read_text(encoding="utf-8"))
        gh = fake_gh([mine])

        assert upc.main(_argv("--mode", "ensure")) == 0
        gh.comments.extend(
            [
                _comment(444, upc.MARKER, login="someone-else", created_at="2026-09-27T00:00:00Z"),
                _comment(555, "status without marker", created_at="2026-09-28T00:00:00Z"),
            ]
        )
        assert upc.main(_argv("--mode", "finish", "--result", "completed")) == 0

        assert [call[:4] for call in gh.mutating_calls] == [
            ("api", "-X", "PATCH", f"repos/{REPO}/issues/comments/333")
        ]
        assert len(_rows(mine["body"])) == 1

    def test_never_duplicates_an_existing_marker_comment(self, fake_gh, tmp_path):
        mine = _comment(333, upc.TEMPLATE.read_text(encoding="utf-8"))
        foreign = _comment(
            111,
            "<!-- agent-progress -->\n\nnot mine",
            login="someone-else",
            created_at="2026-09-26T23:00:00Z",
        )
        human = _comment(
            222, "please also update the readme", login="BacLuc", created_at="2026-09-26T22:00:00Z"
        )
        gh = fake_gh([mine, foreign, human])
        output = tmp_path / "github-output.txt"

        assert upc.main(_argv("--mode", "ensure", "--github-output", str(output))) == 0

        assert gh.written == []
        assert len(gh.list_calls) == 1
        assert output.read_text() == f"comment_id=333\ncomment_url={mine['html_url']}\n"

    def test_creates_from_template_when_no_marker_comment(self, fake_gh, tmp_path):
        gh = fake_gh([_comment(999, "unrelated", login="someone-else")])
        output = tmp_path / "github-output.txt"

        assert upc.main(_argv("--mode", "ensure", "--github-output", str(output))) == 0

        assert len(gh.mutating_calls) == 1
        assert gh.mutating_calls[0][:3] == ("api", "-X", "POST")
        assert [_cells(row) for row in _rows(gh.written[0])] == [
            [RUN_URL, "opencode/big-pickle", "run started", "pending", ""]
        ]
        assert "comment_id=1000" in output.read_text()


class TestErrors:
    def test_missing_repo_exits_1(self, fake_gh, monkeypatch):
        fake_gh()
        monkeypatch.delenv("ISSUE_REPOSITORY", raising=False)

        assert upc.main(["--issue", "287", "--run-url", RUN_URL, "--mode", "ensure"]) == 1

    def test_gh_failure_exits_1(self, monkeypatch):
        def boom(*args):
            raise upc.subprocess.CalledProcessError(1, ["gh", *args])

        monkeypatch.setattr(upc, "run_gh", boom)

        assert upc.main(_argv("--mode", "ensure")) == 1


def test_coordinator_and_subagents_receive_canonical_progress_policy():
    root = upc.TEMPLATE.parent.parent
    workflow = (root / '.github/workflows/opencode.yml').read_text(encoding='utf-8')
    policy = (root / 'scripts/progress-reporting.txt').read_text(encoding='utf-8')
    assert '$(cat "$RUNNER_TEMP/agent-runner/scripts/progress-reporting.txt")' in workflow
    assert "ref: ${{ github.sha }}" in workflow
    assert "token: ${{ github.token }}" in workflow
    assert 'newest issue comment authored by the authenticated user' in policy
    assert 'Never create another marked or unmarked progress or status comment' in policy
    assert 'including per run, per step, per milestone, or by a subagent' in policy
    assert 'Post a separate comment ONLY as a short reply to a human comment' in policy
    assert 'Pass these rules verbatim into every subagent prompt' in policy


def test_human_feedback_is_checked_before_finishing_progress():
    workflow = (upc.TEMPLATE.parent.parent / '.github/workflows/opencode.yml').read_text(encoding='utf-8')
    result = workflow.split('- name: Post run-result comment', 1)[1]
    assert result.index('last_human_comment=$(gh issue view') < result.index('--mode finish')
    assert result.index('--mode finish') < result.index('gh issue comment "$ISSUE_NUMBER"')
    assert 'actor=$(gh api user --jq .login)' in result
    assert result.count('.author.login != \\\"$actor\\\"') == 3


def test_human_feedback_is_requeried_against_pre_update_baseline():
    workflow = (upc.TEMPLATE.parent.parent / '.github/workflows/opencode.yml').read_text(encoding='utf-8')
    result = workflow.split('- name: Post run-result comment', 1)[1]
    assert 'progress_baseline=' in result
    assert result.index('progress_baseline=') < result.index('--mode finish')
    assert result.index('--mode finish') < result.rindex('last_human_comment=$(gh issue view')
    assert '[[ "$last_human_comment" > "$progress_baseline" ]]' in result


def test_retry_captures_pipeline_statuses_before_fence_and_guards_tee():
    workflow = (upc.TEMPLATE.parent.parent / '.github/workflows/opencode.yml').read_text(encoding='utf-8')
    retry = workflow.split('- name: Retry coordinator on balance fatal (single retry)', 1)[1].split('\n      - name:', 1)[0]
    pipeline = retry.index('| tee "$RUNNER_TEMP/coordinator-retry.out"')
    capture = retry.index('retry_statuses=("${PIPESTATUS[@]}")')
    fence = retry.index("printf '::%s::\\n' \"$stop_token\"")
    rc = retry.index('rc=${retry_statuses[0]}')
    assert pipeline < capture < fence < rc
    assert 'rc=${PIPESTATUS[0]}' not in retry
    assert 'coordinator_tee_status=${retry_statuses[1]}' in retry
    guard = retry.index('if ((coordinator_tee_status != 0)); then exit "$coordinator_tee_status"; fi')
    assert guard < retry.index('echo "failure_mode=completed" >> "$GITHUB_OUTPUT"')


def test_post_result_clears_failure_reason_when_retry_completed():
    workflow = (upc.TEMPLATE.parent.parent / '.github/workflows/opencode.yml').read_text(encoding='utf-8')
    result = workflow.split('- name: Post run-result comment', 1)[1]
    gating = result.index('REPORTED_FAILURE_REASON="${FATAL_REASON:-}"')
    assert gating < result.index('--failure-reason "$REPORTED_FAILURE_REASON"')
    assert 'if [[ "${RETRY_FAILURE_MODE:-}" == "completed" ]]; then REPORTED_FAILURE_REASON=""; fi' in result
    assert '--failure-reason "${FATAL_REASON:-}"' not in result


def test_balance_retry_requires_coordinator_failure():
    workflow = (upc.TEMPLATE.parent.parent / '.github/workflows/opencode.yml').read_text(encoding='utf-8')
    retry = workflow.split('- name: Retry coordinator on balance fatal (single retry)', 1)[1].split('\n      - name:', 1)[0]
    condition = next(line for line in retry.splitlines() if line.strip().startswith('if:'))
    assert "steps.coordinator.outcome == 'failure'" in condition


def test_balance_retry_fails_without_coordinator_prompt_base():
    workflow = (upc.TEMPLATE.parent.parent / '.github/workflows/opencode.yml').read_text(encoding='utf-8')
    retry = workflow.split('- name: Retry coordinator on balance fatal (single retry)', 1)[1].split('\n      - name:', 1)[0]
    assert 'if [[ ! -f "$RUNNER_TEMP/coordinator_prompt_base.txt" ]]; then' in retry
    assert 'cannot retry without the user task' in retry
    assert retry.count('PROMPT_RETRY=$(printf') == 1


def test_fatal_guard_ignores_non_coordinator_stage():
    workflow = (upc.TEMPLATE.parent.parent / '.github/workflows/opencode.yml').read_text(encoding='utf-8')
    guard = workflow.split('- name: Fatal guard', 1)[1].split('\n      - name:', 1)[0]
    assert "fatal_stage=$(jq -r '.stage // \"unknown\"' \"$RUNNER_TEMP/opencode-fatal.json\")" in guard
    stage_check = guard.index('if [[ "$fatal_stage" != "coordinator" ]]; then')
    assert stage_check < guard.index('echo "fatal-model=')
    assert 'Ignoring fatal marker from stage' in guard


def test_balance_retry_timeout_sets_timeout_failure_mode():
    workflow = (upc.TEMPLATE.parent.parent / '.github/workflows/opencode.yml').read_text(encoding='utf-8')
    retry = workflow.split('- name: Retry coordinator on balance fatal (single retry)', 1)[1].split('\n      - name:', 1)[0]
    timeout = retry.index('if ((rc == 124)); then')
    assert 'echo "failure_mode=timeout" >> "$GITHUB_OUTPUT"' in retry[timeout:]
    assert timeout < retry.index('if ((rc != 0)); then')
    assert 'export MODEL="$retry_model"' in retry
    assert retry.index('export MODEL="$retry_model"') < retry.index('timeout "${COORDINATOR_TIMEOUT}m" opencode run')


def test_post_result_reports_retry_timeout_before_fatal_reason():
    workflow = (upc.TEMPLATE.parent.parent / '.github/workflows/opencode.yml').read_text(encoding='utf-8')
    result = workflow.split('- name: Post run-result comment', 1)[1].split('run: |', 1)[1]
    timeout = result.index('if [[ "${RETRY_FAILURE_MODE:-}" == "timeout" ]]; then')
    assert timeout < result.index('if [[ -n "${FATAL_REASON:-}"')
    assert 'STATUS="⚠️ timeout (retry exit ${COORDINATOR_STATUS:-124})"' in result
    assert 'REPORTED_FAILURE_REASON="timeout"' in result


def test_post_result_ignores_skipped_retry_outcome():
    workflow = (upc.TEMPLATE.parent.parent / '.github/workflows/opencode.yml').read_text(encoding='utf-8')
    line = next(line for line in workflow.splitlines() if 'COORDINATOR_OUTCOME:' in line)
    assert "steps.retry-coordinator.outcome != 'skipped'" in line


def test_loop_metrics_prefers_retry_failure_mode():
    workflow = (upc.TEMPLATE.parent.parent / '.github/workflows/opencode.yml').read_text(encoding='utf-8')
    line = next(line for line in workflow.splitlines() if 'LOOP_FAILURE_MODE:' in line)
    assert line.index('steps.retry-coordinator.outputs.failure_mode') < line.index('steps.fatal-guard.outputs.failure_mode')


def test_run_stays_green_when_single_balance_retry_succeeds():
    workflow = (upc.TEMPLATE.parent.parent / '.github/workflows/opencode.yml').read_text(encoding='utf-8')
    coordinator = workflow.split('- name: Run coordinator', 1)[1].split('\n      - name:', 1)[0]
    assert 'continue-on-error: true' in coordinator
    gate = workflow.split('- name: Verify coordinator outcome', 1)[1].split('\n      - name:', 1)[0]
    assert 'if: always()' in gate
    assert "steps.coordinator.outcome == 'success' || steps.retry-coordinator.outcome == 'success'" in gate
    assert '::error::' in gate
    assert 'exit 1' in gate
