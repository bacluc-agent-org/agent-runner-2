from pathlib import Path


def test_workflows_use_shared_selector_cli_and_preserve_oauth_wiring():
    root = Path(__file__).parents[1]
    refine = (root / ".github/workflows/refine-issues.yml").read_text()
    opencode = (root / ".github/workflows/opencode.yml").read_text()

    assert "OPENAI_REFRESH_TOKEN: ${{ secrets.CHATGPT_REFRESH_TOKEN }}" in refine
    assert "SELECT_MODEL_MODE=refiner" in refine
    assert "node src/cli/select-model.ts" in refine
    assert "AVAILABLE_MODELS: ${{ steps.model-availability.outputs.available-models }}" in refine
    assert "OPENROUTER_API_KEY: ${{ secrets.OPENROUTER_API_KEY }}" in refine
    assert 'configure_openai_model "$selection_model"' in refine
    assert "standalone_args=(--standalone)" in refine
    assert 'opencode run "${standalone_args[@]}" --agent' in refine

    assert "OPENAI_REFRESH_TOKEN: ${{ secrets.CHATGPT_REFRESH_TOKEN }}" in opencode
    assert "SELECT_MODEL_MODE=coordinator" in opencode
    assert 'node "$RUNNER_TEMP/agent-runner/src/cli/select-model.ts"' in opencode
    assert "MODEL_DENY_LIST_PATH=\"$RUNNER_TEMP/agent-runner/scripts/model-deny-list.txt\"" in opencode
    assert "REQUESTED_MODEL=\"$discovered\" IS_EXPLICIT_REQUEST=false" in opencode
    assert "--agent model-discovery" in opencode
    assert 'configure_openai_model "$fallback_model"' in opencode
    assert 'configure_openai_model "$model"' in opencode
    assert "opencode run --standalone --agent model-discovery" in opencode
    assert 'opencode run "${coordinator_standalone_args[@]}" --agent "$AGENT"' in opencode
    assert "unset OPENAI_ACCESS_TOKEN OPENAI_REFRESH_TOKEN OPENCODE_AUTH_CONTENT" in opencode
    assert "baseURL:$baseURL,apiKey:$apiKey" in opencode
    assert "deny_re" not in opencode
    assert "resolve_model()" not in opencode


def test_setup_opencode_pins_cli_version_verified_with_chatgpt_oauth():
    root = Path(__file__).parents[1]
    setup = (root / ".github/actions/setup-opencode/action.yml").read_text()
    assert "npm install --global @opencode/cli@2.2.5" in setup
    assert "Materialize OpenCode auth" not in setup
