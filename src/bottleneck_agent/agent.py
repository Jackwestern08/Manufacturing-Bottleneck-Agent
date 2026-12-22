"""The agent loop: ask the model, run the tool it wants, show it the result, repeat.

The loop does not know which model it is using. It needs only an object with a
next_reply(messages, tools) method, so a real AI can replace the fake one.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

import pandas as pd

from bottleneck_agent.tools import describe_tools, run_tool

MAX_STEPS = 10
QUESTION = "Which station is the likely bottleneck, and what does the data show about it?"


class ModelError(Exception):
    """The model could not continue. The message explains why to the user."""


@dataclass
class ToolCall:
    """A model's request to use a tool. It is only data; nothing has run yet."""

    name: str
    arguments: dict = field(default_factory=dict)


@dataclass
class ModelReply:
    """What a model sends back: a tool request OR a final answer."""

    tool_call: ToolCall | None = None
    answer: str | None = None


class Model(Protocol):
    """The shape any model must have. A Protocol describes; it does not run."""

    def next_reply(self, messages: list[dict], tools: list[dict]) -> ModelReply: ...


@dataclass
class Step:
    """One tool request and what came back."""

    number: int
    tool_call: ToolCall
    outcome: dict


@dataclass
class Investigation:
    answer: str | None  # None means it stopped before finishing
    steps: list[Step]
    max_steps: int
    problem: str | None = None  # set if the model failed or reached a cost limit


def run_agent(
    model: Model,
    data: pd.DataFrame,
    question: str = QUESTION,
    max_steps: int = MAX_STEPS,
    on_step: Callable[[Step], None] | None = None,
    sequence: list[str] | None = None,
) -> Investigation:
    """Run an investigation. One step is one reply from the model.

    on_step is an optional function called after each tool runs, so progress
    can be displayed as it happens. sequence is the production order, if known.
    """
    if max_steps < 1:
        raise ValueError("max_steps must be at least 1.")

    # The model has no memory between calls, so it gets the whole history each time.
    messages = [{"role": "user", "content": question}]
    steps = []

    # A "for" loop with a fixed range cannot run forever, unlike "while True".
    for number in range(1, max_steps + 1):
        try:
            reply = model.next_reply(messages, describe_tools())
        except ModelError as error:
            return Investigation(None, steps, max_steps, problem=str(error))

        if reply.tool_call is not None:
            call = reply.tool_call
            outcome = run_tool(data, call.name, call.arguments, sequence)
            messages.append({"role": "tool_request", "name": call.name, "arguments": call.arguments})
            messages.append({"role": "tool_result", "name": call.name, "content": outcome})

            step = Step(number, call, outcome)
            steps.append(step)
            if on_step:
                on_step(step)
        elif reply.answer and reply.answer.strip():
            return Investigation(reply.answer, steps, max_steps)
        else:
            messages.append(
                {"role": "user", "content": "Your reply was empty. Use a tool or give an answer."}
            )

    return Investigation(None, steps, max_steps)


# --- Turning results into text ----------------------------------------------


def format_step(step: Step) -> str:
    """Show one tool request and its result."""
    arguments = step.tool_call.arguments
    if isinstance(arguments, dict):
        arguments = ", ".join(f"{key}={value!r}" for key, value in arguments.items())
    lines = [f"Step {step.number}  Tool request: {step.tool_call.name}({arguments})"]

    if not step.outcome["ok"]:
        lines.append(f"  Tool error: {step.outcome['error']}")
        return "\n".join(lines)

    lines.append("  Result:")
    for key, value in step.outcome["result"].items():
        if isinstance(value, list) and value and isinstance(value[0], dict):
            lines.append(f"    {key}:")
            for item in value:
                lines.append("      - " + ", ".join(f"{k}={_show(v)}" for k, v in item.items()))
        else:
            lines.append(f"    {key}: {_show(value)}")
    return "\n".join(lines)


def format_ending(investigation: Investigation) -> str:
    """Show the final answer, or say plainly that there is none."""
    if investigation.problem:
        return f"Investigation incomplete: {investigation.problem}\nNo conclusion is given."
    if investigation.answer is None:
        return (
            f"Investigation incomplete: stopped at the limit of {investigation.max_steps} steps "
            "without a final answer.\nNo conclusion is given."
        )
    return f"Final answer:\n\n{investigation.answer}"


def _show(value) -> str:
    """Round for display only. The model receives the unrounded value."""
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{round(value, 3):.10g}"
    if isinstance(value, list):
        items = [_show(item) for item in value]
        sentences = all(item.endswith(".") for item in items)
        return (" " if sentences else ", ").join(items) or "none"
    return str(value).replace("\n", " ")
