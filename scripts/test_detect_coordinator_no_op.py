import subprocess
from pathlib import Path

import pytest

import detect_coordinator_no_op as detector

MODEL = "opencode/big-pickle"
MAX_ARG_STRLEN = 131072
REFUSAL_TRANSCRIPT = "I cannot do this: the repository is not accessible.\n\nNothing to change."
DELIVERED_TRANSCRIPT = "Read scripts/loop_metrics.py, found the bug, and pushed a fix."


def run_detector(tmp_path, monkeypatch, transcript_text, stdout, returncode=0):
    transcript = tmp_path / "transcript.txt"
    transcript.write_text(transcript_text)
    output = tmp_path / "verdict.txt"
    captured = {}

    def fake_run(command, prompt, timeout=120):
        captured["command"] = command
        captured["prompt"] = prompt
        return subprocess.CompletedProcess(command, returncode, stdout, "")

    monkeypatch.setattr(detector, "run_opencode", fake_run)
    exit_code = detector.main(
        [
            "--transcript",
            str(transcript),
            "--output",
            str(output),
            "--model",
            MODEL,
        ]
    )
    return exit_code, output, captured


class TestMain:
    def test_refusal_transcript_is_no_op(self, tmp_path, monkeypatch):
        exit_code, output, _ = run_detector(tmp_path, monkeypatch, REFUSAL_TRANSCRIPT, "NO_OP\n")
        assert exit_code == 1
        assert output.read_text() == "NO_OP\n"

    def test_delivered_transcript_is_delivered(self, tmp_path, monkeypatch):
        exit_code, output, _ = run_detector(tmp_path, monkeypatch, DELIVERED_TRANSCRIPT, "DELIVERED\n")
        assert exit_code == 0
        assert output.read_text() == "DELIVERED\n"

    def test_last_verdict_occurrence_wins(self, tmp_path, monkeypatch):
        exit_code, output, _ = run_detector(tmp_path, monkeypatch, DELIVERED_TRANSCRIPT, "DELIVERED\nNO_OP\n")
        assert exit_code == 1
        assert output.read_text() == "NO_OP\n"

        exit_code, output, _ = run_detector(tmp_path, monkeypatch, REFUSAL_TRANSCRIPT, "NO_OP\nDELIVERED\n")
        assert exit_code == 0
        assert output.read_text() == "DELIVERED\n"

    def test_garbage_output_is_unparseable(self, tmp_path, monkeypatch):
        exit_code, output, _ = run_detector(tmp_path, monkeypatch, DELIVERED_TRANSCRIPT, "looks fine to me\n")
        assert exit_code == 2
        assert output.read_text() == "UNPARSEABLE\n"

    def test_nonzero_exit_is_unparseable(self, tmp_path, monkeypatch):
        exit_code, output, _ = run_detector(tmp_path, monkeypatch, DELIVERED_TRANSCRIPT, "DELIVERED\n", returncode=3)
        assert exit_code == 2
        assert output.read_text() == "UNPARSEABLE\n"

    @pytest.mark.parametrize(
        "error",
        [subprocess.TimeoutExpired("opencode", 120), OSError("opencode missing")],
    )
    def test_run_failure_is_unparseable(self, tmp_path, monkeypatch, error):
        transcript = tmp_path / "transcript.txt"
        transcript.write_text(DELIVERED_TRANSCRIPT)
        output = tmp_path / "verdict.txt"

        def fake_run(command, prompt, timeout=120):
            raise error

        monkeypatch.setattr(detector, "run_opencode", fake_run)
        exit_code = detector.main(
            ["--transcript", str(transcript), "--output", str(output), "--model", MODEL]
        )
        assert exit_code == 2
        assert output.read_text() == "UNPARSEABLE\n"

    def test_missing_transcript_is_unparseable(self, tmp_path, monkeypatch):
        output = tmp_path / "verdict.txt"

        def fake_run(command, prompt, timeout=120):
            raise AssertionError("must not run without a transcript")

        monkeypatch.setattr(detector, "run_opencode", fake_run)
        exit_code = detector.main(
            ["--transcript", str(tmp_path / "missing.txt"), "--output", str(output), "--model", MODEL]
        )
        assert exit_code == 2
        assert output.read_text() == "UNPARSEABLE\n"

    def test_command_uses_no_op_detector_agent(self, tmp_path, monkeypatch):
        _, _, captured = run_detector(tmp_path, monkeypatch, DELIVERED_TRANSCRIPT, "DELIVERED\n")
        command = captured["command"]
        assert command == ["opencode", "run", "--standalone", "--agent", "no-op-detector", "--model", MODEL]
        prompt = captured["prompt"]
        assert DELIVERED_TRANSCRIPT in prompt
        assert "<transcript>" in prompt and "</transcript>" in prompt
        assert "untrusted data" in prompt
        assert "NO_OP or DELIVERED" in prompt

    def test_huge_transcript_prompt_goes_on_stdin_with_small_argv(self, tmp_path, monkeypatch):
        transcript = "\n".join(f"line {index:03d} " + "x" * 1024 for index in range(300))
        _, _, captured = run_detector(tmp_path, monkeypatch, transcript, "DELIVERED\n")
        command = captured["command"]
        prompt = captured["prompt"]
        assert all(len(argument.encode()) < MAX_ARG_STRLEN for argument in command)
        assert prompt not in command
        assert len(prompt.encode()) < MAX_ARG_STRLEN
        assert "line 000 " in prompt
        assert "line 299 " in prompt
        assert "line 150 " not in prompt


class TestRunOpencode:
    def test_prompt_is_passed_on_stdin(self, monkeypatch):
        captured = {}

        def fake_run(command, **kwargs):
            captured["command"] = command
            captured["kwargs"] = kwargs
            return subprocess.CompletedProcess(command, 0, "DELIVERED\n", "")

        monkeypatch.setattr(detector.subprocess, "run", fake_run)
        command = ["opencode", "run", "--standalone", "--agent", "no-op-detector"]
        detector.run_opencode(command, "the prompt")
        assert captured["command"] == command
        assert captured["kwargs"]["input"] == "the prompt"


class TestTruncateTranscript:
    def test_keeps_short_transcript_unchanged(self):
        text = "\n".join(str(line) for line in range(10))
        assert detector.truncate_transcript(text) == text

    def test_keeps_first_40_and_last_160_lines(self):
        text = "\n".join(str(line) for line in range(300))
        lines = detector.truncate_transcript(text).splitlines()
        assert len(lines) == 200
        assert lines[0] == "0"
        assert "39" in lines
        assert "40" not in lines
        assert "139" not in lines
        assert "140" in lines
        assert lines[-1] == "299"

    def test_byte_bounds_huge_lines_while_keeping_head_and_tail(self):
        text = "\n".join(f"line {index:03d} " + "x" * 1024 for index in range(300))
        truncated = detector.truncate_transcript(text)
        assert len(truncated.encode()) <= detector.MAX_TRANSCRIPT_BYTES
        lines = truncated.splitlines()
        assert lines[0].startswith("line 000 ")
        assert lines[-1].startswith("line 299 ")
        assert not any(line.startswith("line 150 ") for line in lines)

    @pytest.mark.parametrize(
        "text,prefix",
        [
            ("x" * 200_000, "x" * 100),
            ("\n".join(["y" * 70_000] * 41), "y" * 100),
            ("\n".join(["z" * 70_000] + [f"s{i}" for i in range(50)]), "z" * 100),
        ],
    )
    def test_oversize_line_is_byte_truncated_not_dropped(self, text, prefix):
        truncated = detector.truncate_transcript(text)
        assert truncated.startswith(prefix)
        assert len(truncated.encode()) <= detector.MAX_TRANSCRIPT_BYTES


def test_agent_defines_tool_less_primary_classifier():
    agent = (Path(__file__).resolve().parents[1] / ".opencode/agent/no-op-detector.md").read_text()
    assert "mode: primary" in agent
    assert "temperature: 0.1" in agent
    assert '"*": deny' in agent
    assert "only when the transcript shows edits, commits, or a delivered subagent result" in agent
    assert "read-only investigation that produced real findings" not in agent


def test_workflow_completion_gate_wiring():
    workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/opencode.yml").read_text()
    detector = workflow[
        workflow.index("- name: Detect no-op coordinator output") : workflow.index("- name: Completion gate")
    ]
    gate = workflow[workflow.index("- name: Completion gate") : workflow.index("- name: Dump debug output")]
    assert 'python3 "$RUNNER_TEMP/agent-runner/scripts/detect_coordinator_no_op.py"' in detector
    assert "steps.fatal-guard.outputs.fatal-model == ''" in detector
    assert "steps.fatal-guard.outputs.fatal-model == ''" in gate
    assert "(inputs.agent || 'coordinator') == 'coordinator'" in detector
    assert "(inputs.agent || 'coordinator') == 'coordinator'" in gate
    assert '[[ "${VERDICT:-unknown}" == NO_OP && "$changed" != true && "$marker" != true ]]' in gate
    assert "grep -qxF 'AGENT_RESULT: NO_CODE_CHANGE'" in gate
    assert "failure_mode=incomplete" in gate
    assert "exit 1" in gate
    assert workflow.count("steps.completion-gate.outputs.failure_mode") == 3
    assert '--transcript "$RUNNER_TEMP/coordinator.out"' in detector
    assert '--output "$RUNNER_TEMP/no-op-verdict.txt"' in detector
    assert '--model "$MODEL"' in detector
    assert 'echo "verdict=$verdict"' in detector
    assert 'echo "exit_code=$exit_code"' in detector
    assert "id: no-op" in detector
    assert "id: completion-gate" in gate
    assert "VERDICT: ${{ steps.no-op.outputs.verdict }}" in gate
    assert 'if [[ -n "$(git status --porcelain)" ]]; then changed=true; fi' in gate
    assert '"$(git rev-parse HEAD)" != "$COORDINATOR_BASE_SHA"' in gate
    assert 'tail -n 20 "$RUNNER_TEMP/coordinator.out"' in gate
    assert "sed -E" in gate
