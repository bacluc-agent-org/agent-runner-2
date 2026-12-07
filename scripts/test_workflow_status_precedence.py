import json
import os
import subprocess
from pathlib import Path

WORKFLOW = Path(__file__).parents[1] / ".github/workflows/opencode.yml"


def run_shell(fragment, env):
    return subprocess.run(["bash", "-c", fragment], env=env, text=True, capture_output=True)


def test_run_coordinator_statuses(tmp_path):
    workflow = WORKFLOW.read_text()
    start = workflow.index("          set +e", workflow.index("id: coordinator"))
    end = workflow.index("\n\n      - name: Fatal guard", start)
    fragment = workflow[start:end]
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "timeout").write_text('#!/bin/bash\nprintf "%s" "${FAKE_COMMAND_OUTPUT:-}"\nexit "$FAKE_COMMAND_STATUS"\n')
    (bindir / "tee").write_text('#!/bin/bash\ncat > "${!#}"\nexit "$FAKE_TEE_STATUS"\n')
    for tool in bindir.iterdir(): tool.chmod(0o755)
    for command, tee in [(0, 0), (124, 0), (7, 0), (0, 9), (124, 9), (7, 9)]:
        runner = tmp_path / f"runner-{command}-{tee}"; runner.mkdir()
        env = os.environ | {"PATH": f"{bindir}:{os.environ['PATH']}", "RUNNER_TEMP": str(runner), "GITHUB_OUTPUT": str(runner / "output"), "COORDINATOR_TIMEOUT": "10", "stop_token": "stop", "coordinator_session_title": "coordinator", "AGENT": "coordinator", "MODEL": "model", "PROMPT": "prompt", "FAKE_COMMAND_STATUS": str(command), "FAKE_TEE_STATUS": str(tee)}
        result = run_shell('coordinator_standalone_args=(--standalone)\n' + fragment, env)
        assert result.returncode == (command if command else tee)
        assert f"opencode={command} tee={tee}" in result.stdout
        output = (runner / "output").read_text()
        assert f"coordinator_status={command}" in output and f"coordinator_tee_status={tee}" in output
        assert ("failure_mode=timeout" in output) == (command == 124)


def test_fatal_guard_precedence(tmp_path):
    workflow = WORKFLOW.read_text()
    start = workflow.index("      - name: Fatal guard")
    start = workflow.index("        run: |\n", start) + len("        run: |\n")
    end = workflow.index("\n      - name:", start)
    fragment = "\n".join(line[10:] if line.startswith("          ") else line for line in workflow[start:end].splitlines())
    for reason, expected in [("zero_progress", "timeout"), ("auth", "error")]:
        runner = tmp_path / reason; runner.mkdir()
        (runner / "opencode-fatal.json").write_text(json.dumps({"reason": reason, "model": "opencode/model", "provider": "opencode", "sessionID": "s", "message": "stalled", "stage": "coordinator", "at": "now"}))
        env = os.environ | {"RUNNER_TEMP": str(runner), "GITHUB_OUTPUT": str(runner / "output")}
        result = run_shell(fragment, env)
        assert result.returncode == 0
        output = (runner / "output").read_text()
        assert f"failure_mode={expected}" in output
        opposite = "error" if expected == "timeout" else "timeout"
        assert f"failure_mode={opposite}" not in output
        assert f"fatal-reason={reason}" in output
        assert ("::error::coordinator zero-progress" in result.stdout) == (reason == "zero_progress")
        assert ("::error::fatal provider error" in result.stdout) == (reason == "auth")


def test_zero_progress_status_label():
    workflow = WORKFLOW.read_text()
    start = workflow.index("          # Determine status")
    end = workflow.index("\n\n          # Check for an existing PR", start)
    fragment = "\n".join(line[10:] if line.startswith("          ") else line for line in workflow[start:end].splitlines())
    stalled = run_shell(fragment + '\nprintf "%s" "$STATUS"', os.environ | {"FATAL_REASON": "zero_progress"})
    assert stalled.returncode == 0
    assert "⏱️ coordinator stalled (zero progress)" in stalled.stdout
    other = run_shell(fragment + '\nprintf "%s" "$STATUS"', os.environ | {"FATAL_REASON": "auth", "RECONCILED_STATUS": "completed"})
    assert other.returncode == 0
    assert "coordinator stalled" not in other.stdout
    assert "❌ fatal error: auth" in other.stdout


def test_zero_progress_skips_model_cache_update():
    workflow = WORKFLOW.read_text()
    start = workflow.index("      - name: Update cache on coordinator failure")
    end = workflow.index("\n      - name:", start)
    assert "steps.fatal-guard.outputs.fatal-reason != 'zero_progress'" in workflow[start:end]


def test_timeout_input_is_only_coordinator_scoped():
    workflow = WORKFLOW.read_text()
    assert workflow.count("no_output_timeout_minutes:") == 2
    coordinator = workflow[workflow.index("      - name: Run coordinator"):workflow.index("      - name: Fatal guard")]
    assert "NO_OUTPUT_TIMEOUT_MINUTES: ${{ inputs.no_output_timeout_minutes || 15 }}" in coordinator
    assert workflow.count("NO_OUTPUT_TIMEOUT_MINUTES") == 1
