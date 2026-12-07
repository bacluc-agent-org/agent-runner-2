import react_loop
from react_loop import MAX_STEPS, fake_llm, never_answering_llm, run


def test_happy_path_trace_is_bounded_and_uses_a_tool():
    trace = run(MAX_STEPS)
    assert len(trace) <= MAX_STEPS
    assert any(step["action"] for step in trace)


def test_forced_termination_at_max_steps():
    trace = run(2, never_answering_llm)
    assert len(trace) == 2


def test_answer_terminates_the_loop():
    calls = 0

    def counting_llm(prompt: str) -> str:
        nonlocal calls
        calls += 1
        return fake_llm(prompt)

    trace = run(MAX_STEPS, counting_llm)
    assert len(trace) <= MAX_STEPS
    assert calls == 3


def test_unknown_tool_feeds_error_observation_back():
    prompts: list[str] = []

    def llm(prompt: str) -> str:
        prompts.append(prompt)
        return "Thought: I need another tool.\nAction: nonexistent[thing]"

    trace = run(2, llm)
    assert trace[0]["observation"] == react_loop.ERROR_OBSERVATION
    assert "Error: could not parse action" in prompts[1]


def test_token_counts_and_cumulative_cost():
    prompts: list[str] = []
    outputs: list[str] = []

    def llm(prompt: str) -> str:
        prompts.append(prompt)
        output = fake_llm(prompt)
        outputs.append(output)
        return output

    trace = run(MAX_STEPS, llm)
    cumulative = 0
    for step, prompt, output in zip(trace, prompts, outputs):
        cumulative += len(prompt) // 4 + len(output) // 4
        assert step["prompt_tokens"] == len(prompt) // 4
        assert step["completion_tokens"] == len(output) // 4
        assert step["cumulative_cost"] == cumulative


def test_main_prints_trace_and_returns_zero(capsys):
    assert react_loop.main() == 0
    out = capsys.readouterr().out
    assert "Step 1" in out
    assert "Action: search[weather]" in out
    assert "Action: lookup[temperature]" in out
    assert "cumulative_cost=" in out
