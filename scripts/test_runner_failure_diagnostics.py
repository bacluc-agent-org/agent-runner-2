import os
import re
import subprocess
import time
from pathlib import Path

WORKFLOW = Path(__file__).parents[1] / ".github/workflows/opencode.yml"

RUNNER_DIAGNOSTICS_STUB = "import time\ntime.sleep(600)\n"

SILENT_OPENCODE = """#!/usr/bin/env bash
exec sleep 300
"""

PERIODIC_OPENCODE = """#!/usr/bin/env bash
for _ in 1 2 3 4 5; do
  printf 'tick\\n'
  sleep 0.2
done
"""

SILENT_WITH_CHILD_OPENCODE = """#!/usr/bin/env bash
sleep 300 &
sleep 300 &
wait
"""


def coordinator_step_script() -> str:
    contents = WORKFLOW.read_text()
    start = contents.index("      - name: Run coordinator\n")
    run_marker = contents.index("        run: |\n", start)
    end = contents.index("      - name: Fatal guard\n", run_marker)
    block = contents[run_marker + len("        run: |\n") : end]
    lines = [line[10:] if line.startswith(" " * 10) else line for line in block.splitlines()]
    return "\n".join(lines).strip("\n") + "\n"


def run_coordinator_step(tmp_path, opencode_stub, *, total_minutes, grace_minutes, poll_seconds="0.2"):
    runner_temp = tmp_path / "runner-temp"
    scripts_dir = runner_temp / "agent-runner" / "scripts"
    scripts_dir.mkdir(parents=True)
    (scripts_dir / "runner_diagnostics.py").write_text(RUNNER_DIAGNOSTICS_STUB)
    (scripts_dir / "progress-reporting.txt").write_text("Report progress on the issue.\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    opencode = bin_dir / "opencode"
    opencode.write_text(opencode_stub)
    opencode.chmod(0o755)
    github_output = tmp_path / "github-output"
    github_output.write_text("")
    script = tmp_path / "coordinator-step.sh"
    script.write_text(coordinator_step_script())
    env = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "HOME": str(tmp_path / "home"),
        "RUNNER_TEMP": str(runner_temp),
        "GITHUB_OUTPUT": str(github_output),
        "MODEL": "opencode/big-pickle",
        "PROMPT": "Work the target issue.",
        "COORDINATOR_TIMEOUT": total_minutes,
        "NO_OUTPUT_TIMEOUT": grace_minutes,
        "WATCHDOG_POLL_SECONDS": poll_seconds,
    }
    started = time.monotonic()
    result = subprocess.run(
        ["bash", "-Eeuo", "pipefail", str(script)],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        stdin=subprocess.DEVNULL,
        cwd=tmp_path,
    )
    return result, github_output.read_text(), time.monotonic() - started


def test_silent_coordinator_is_killed_for_zero_progress(tmp_path):
    result, outputs, elapsed = run_coordinator_step(tmp_path, SILENT_OPENCODE, total_minutes="2", grace_minutes="0.02")
    assert result.returncode == 124
    assert "::error::coordinator zero-progress" in result.stdout
    assert "model=opencode/big-pickle" in result.stdout
    assert "session=coordinator-run" in result.stdout
    assert "last_output_bytes=0" in result.stdout
    assert "failure_mode=zero-progress" in outputs
    assert "coordinator_status=124" in outputs
    assert re.search(r"coordinator_tee_status=\d+", outputs)
    assert "coordinator_started_at=" in outputs
    resume = re.search(r"::[0-9a-f]{64}::", result.stdout)
    assert resume is not None
    assert resume.start() < result.stdout.index("::error::coordinator zero-progress")
    assert elapsed < 60


def test_progressing_coordinator_completes_without_kill(tmp_path):
    result, outputs, elapsed = run_coordinator_step(tmp_path, PERIODIC_OPENCODE, total_minutes="2", grace_minutes="0.03")
    assert result.returncode == 0
    assert "Coordinator statuses: opencode=0 tee=0" in result.stdout
    assert "zero-progress" not in result.stdout
    assert "failure_mode" not in outputs
    assert "coordinator_status=0" in outputs
    assert "coordinator_tee_status=0" in outputs
    coordinator_out = (tmp_path / "runner-temp" / "coordinator.out").read_text()
    assert coordinator_out.count("tick") == 5


def test_silent_coordinator_with_live_child_survives_grace_until_total_timeout(tmp_path):
    result, outputs, elapsed = run_coordinator_step(tmp_path, SILENT_WITH_CHILD_OPENCODE, total_minutes="0.05", grace_minutes="0.02")
    assert result.returncode == 124
    assert "zero-progress" not in result.stdout
    assert "failure_mode=zero-progress" not in outputs
    assert "failure_mode=timeout" in outputs
    assert "coordinator_status=124" in outputs
