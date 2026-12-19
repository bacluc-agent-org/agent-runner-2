import os
import subprocess
import textwrap
from pathlib import Path

import pytest


def test_workflows_can_choose_verified_openai_oauth_models():
    root = Path(__file__).parents[1]

    content = (root / ".github/workflows/refine-issues.yml").read_text()
    assert "OPENAI_REFRESH_TOKEN: ${{ secrets.CHATGPT_REFRESH_TOKEN }}" in content
    assert "mapfile -t openai_models < <(grep -E '^openai/'" in content
    assert '"${openai_models[@]}"' in content
    assert "openai/*)" in content
    assert '[[ -z "${OPENAI_PROXY_URL:-}" || -z "${OPENAI_PROXY_CALLER_KEY:-}" ]]' in content
    assert "No refinement model is available" in content
    assert 'configure_openai_model "$selection_model"' in content
    assert "standalone_args=(--standalone)" in content
    assert 'opencode run "${standalone_args[@]}" --agent' in content

    opencode = (root / ".github/workflows/opencode.yml").read_text()
    assert "OPENAI_REFRESH_TOKEN: ${{ secrets.CHATGPT_REFRESH_TOKEN }}" in opencode
    assert "mapfile -t openai_models < <(grep -E '^openai/'" in opencode
    assert '"${openai_models[@]}"' in opencode
    assert "openai/*)" in opencode
    assert "--agent model-discovery" in opencode
    assert 'configure_openai_model "$fallback_model"' in opencode
    assert 'configure_openai_model "$model"' in opencode
    assert 'opencode run "${discovery_standalone_args[@]}" --agent model-discovery' in opencode
    assert "discovery_standalone_args=(--standalone)" in opencode
    assert 'opencode run "${coordinator_standalone_args[@]}" --agent "$AGENT"' in opencode
    assert "coordinator_standalone_args=(--standalone)" in opencode
    assert "export OPENCODE_DB=" not in opencode
    assert "unset OPENAI_ACCESS_TOKEN OPENAI_REFRESH_TOKEN OPENCODE_AUTH_CONTENT" in opencode
    assert "baseURL:$baseURL,apiKey:$apiKey" in opencode
    oauth_selection = opencode[opencode.index('if [[ "$model" == openai/* ]] && [[ -n') :]
    assert oauth_selection.index('configure_openai_model "$model"') < oauth_selection.index(
        "exit 0"
    )
    assert oauth_selection.index("OPENCODE_CONFIG_CONTENT=%s") < oauth_selection.index(
        "exit 0"
    )


def test_setup_opencode_pins_cli_version_verified_with_chatgpt_oauth():
    root = Path(__file__).parents[1]
    setup = (root / ".github/actions/setup-opencode/action.yml").read_text()
    assert "npm install --global @opencode/cli@2.2.5" in setup
    assert "Materialize OpenCode auth" not in setup


FREE = "opencode/big-pickle"
GO = "opencode-go-openai/qwen3.8-flash"
GPT = "openai/gpt-test"
DENIED = "openai/gpt-6-luna"


@pytest.mark.parametrize("workflow", ["opencode", "refine-issues"])
@pytest.mark.parametrize(
    "models,authenticated,expected",
    [
        ([FREE, GO, GPT, "openai/another"], True, GPT),
        ([GPT, FREE, GO], False, None),
        ([DENIED, FREE, GO], True, None),
        ([FREE, GO], True, None),
        ([GPT, "other/model"], False, "other/model"),
        ([GPT], False, ""),
        ([DENIED], True, ""),
    ],
)
def test_automatic_selection(tmp_path, workflow, models, authenticated, expected):
    if expected is None:
        expected = FREE if workflow == "opencode" else GO
    run_selection(tmp_path, workflow, models, authenticated, expected)


@pytest.mark.parametrize("requested", [FREE, DENIED, "opencode/missing-free"])
def test_explicit_selection(tmp_path, requested):
    run_selection(
        tmp_path,
        "opencode",
        [FREE, GPT, DENIED],
        True,
        FREE if requested == FREE else "",
        requested,
    )


def run_selection(tmp_path, workflow, models, authenticated, expected, requested=""):
    root = Path(__file__).parents[1]
    (tmp_path / "agent-runner").symlink_to(root)
    output = tmp_path / "output"
    fake = tmp_path / "opencode"
    fake.write_text('#!/bin/sh\necho "CARRIERS: coordinator: opencode/big-pickle"\n')
    fake.chmod(0o755)
    source = (root / f".github/workflows/{workflow}.yml").read_text()
    if workflow == "opencode":
        step = source.split("id: select-model", 1)[1].split("run: |\n", 1)[1]
        script = textwrap.dedent(step.split("\n      - name:", 1)[0])
    else:
        start = source.index("          available_models_file=")
        script = "set -Eeuo pipefail\n" + textwrap.dedent(
            source[start : source.index("          refined=0", start)]
        )
        script += 'echo "model=$selection_model" >> "$GITHUB_OUTPUT"\n'
    result = subprocess.run(
        ["bash", "-c", script],
        cwd=root,
        capture_output=True,
        text=True,
        env={
            "HOME": str(tmp_path),
            "RUNNER_TEMP": str(tmp_path),
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "GITHUB_OUTPUT": str(output),
            "GITHUB_ENV": str(tmp_path / "env"),
            "GITHUB_TOKEN": "",
            "PROMPT": "task",
            "OPENCODE_GO_API_KEY": "fake",
            "OPENCODE_GO_2_API_KEY": "",
            "OPENCODE_AUTH_CONTENT": "",
            "OPENROUTER_API_KEY": "",
            "DISCOVERY_TIMEOUT": "1",
            "OPENAI_PROXY_URL": "http://localhost",
            "OPENAI_PROXY_CALLER_KEY": "fake" if authenticated else "",
            "AVAILABLE_MODELS": "\n".join(models),
            "MODEL_TEXT": requested,
        },
    )
    assert result.returncode == (0 if expected else 1), result.stderr
    if expected:
        assert output.read_text().strip() == f"model={expected}"
    else:
        assert not output.exists()
        assert "not dispatching" in result.stderr or "refusing to" in result.stderr
