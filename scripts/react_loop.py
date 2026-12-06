#!/usr/bin/env python3
"""Bounded ReAct loop demo — an offline reference model, not the agent harness.

Stdlib-only model of the ReAct control loop (Thought → Action → Observation,
arXiv:2210.03629): a scripted `fake_llm`, stub tools, a hard `max_steps` cap,
regex action parsing with error-observation recovery, and approximate token
costs (`len(text) // 4`). The real harness in this repo is the OpenCode CLI
(`.github/actions/setup-opencode/action.yml`, `.github/workflows/opencode.yml`);
this script is not imported by the harness and needs no API keys.
"""
import re
import sys
from collections.abc import Callable

INITIAL_PROMPT = "Question: What is the weather in Zurich?"
MAX_STEPS = 3
ERROR_OBSERVATION = "Error: could not parse action"

ACTION_RE = re.compile(r"Action:\s*(\w+)\[(.*?)\]", re.DOTALL)
THOUGHT_RE = re.compile(r"Thought:\s*(.+)")


def _search(*args: str) -> str:
    return "search('weather') -> 'sunny'"


def _lookup(*args: str) -> str:
    return "lookup('temperature') -> '21°C'"


TOOLS: dict[str, Callable[..., str]] = {"search": _search, "lookup": _lookup}


def fake_llm(prompt: str) -> str:
    if "lookup('temperature') -> '21°C'" in prompt:
        return "Thought: I have the final reading.\nAnswer: It is sunny and 21°C in Zurich."
    if "search('weather') -> 'sunny'" in prompt:
        return "Thought: The weather is sunny; now check the temperature.\nAction: lookup[temperature]"
    return "Thought: I need to check the weather first.\nAction: search[weather]"


def never_answering_llm(prompt: str) -> str:
    return "Thought: I still need more information.\nAction: search[weather]"


def _parse_action(text: str) -> tuple[str | None, str | None, list[str]]:
    """Return (tool_name, call, args); tool_name is None when unparseable."""
    match = ACTION_RE.search(text)
    if match is None:
        return None, None, []
    tool_name, raw_args = match.group(1), match.group(2)
    args = [arg.strip() for arg in raw_args.split(",") if arg.strip()]
    if tool_name not in TOOLS:
        return None, None, []
    return tool_name, f"{tool_name}[{','.join(args)}]", args


def run(max_steps: int, llm: Callable[[str], str] = fake_llm) -> list[dict]:
    trace: list[dict] = []
    prompt = INITIAL_PROMPT
    step_count = 0
    cumulative_cost = 0
    while True:
        if step_count >= max_steps:
            break
        model_output = llm(prompt)
        if "Answer:" in model_output:
            break
        thought_match = THOUGHT_RE.search(model_output)
        thought = thought_match.group(1).strip() if thought_match else ""
        tool_name, action, args = _parse_action(model_output)
        observation = TOOLS[tool_name](*args) if tool_name is not None else ERROR_OBSERVATION
        prompt_tokens = len(prompt) // 4
        completion_tokens = len(model_output) // 4
        cumulative_cost += prompt_tokens + completion_tokens
        trace.append(
            {
                "step": step_count + 1,
                "thought": thought,
                "action": action,
                "observation": observation,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "cumulative_cost": cumulative_cost,
            }
        )
        step_count += 1
        prompt = f"{prompt}\nObservation: {observation}\n"
    return trace


def main() -> int:
    trace = run(MAX_STEPS)
    for step in trace:
        print(f"Step {step['step']}")
        print(f"  Thought: {step['thought']}")
        print(f"  Action: {step['action']}")
        print(f"  Observation: {step['observation']}")
        print(
            f"  Tokens: prompt={step['prompt_tokens']} completion={step['completion_tokens']} "
            f"cumulative_cost={step['cumulative_cost']}"
        )
    assert len(trace) <= MAX_STEPS
    assert any(step["action"] for step in trace)
    trace_forced = run(2, never_answering_llm)
    assert len(trace_forced) == 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
