"""Run AI investigations for the dashboard, and make sure nobody pays twice.

Streamlit reruns the page after every click, and stops a script that is still
running when it does. A paid investigation must not depend on that. So each one
runs in a "thread" (a second line of work inside the same program), and the page
only looks at its progress. Clicking elsewhere, or refreshing, cannot interrupt
it or start another.

Everything here is shared by all browser tabs of one running dashboard.
"""

import hashlib
import json
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime

import pandas as pd

from bottleneck_agent.agent import QUESTION, Step, format_ending, run_agent
from bottleneck_agent.answer_check import Review, UnreadableAnswer, review_answer
from bottleneck_agent.completeness import withheld_result
from bottleneck_agent.fake_model import FakeFormModel
from bottleneck_agent.sequence import describe_sequence

RUN_LIMIT_USD = 0.05  # the most one investigation may cost
LAUNCH_LIMIT_USD = 0.25  # the most all investigations may cost until the app is restarted

# The simulated AI is instant. A short pause makes its steps possible to follow.
SIMULATED_PAUSE_SEC = 0.4

STEP_NAMES = {
    "get_station_metrics": "Read the metrics of every station",
    "find_bottleneck": "Ranked the stations by capacity",
    "get_downtime": "Checked downtime",
    "get_cycle_times": "Checked cycle times",
    "get_quality": "Checked scrap and quality",
}


class Spending:
    """The running total for one launch. A lock lets only one thread change it at a time."""

    def __init__(self, limit_usd: float = LAUNCH_LIMIT_USD):
        self.limit_usd = limit_usd
        self.spent_usd = 0.0
        self.reserved_usd = 0.0  # set aside for the investigation running now
        self._lock = threading.Lock()

    def can_start(self) -> bool:
        # The tiny allowance is for rounding: 0.1 + 0.2 is not exactly 0.3 in Python.
        return self.spent_usd + RUN_LIMIT_USD <= self.limit_usd + 1e-9

    def reserve(self) -> bool:
        """Set the full cost aside BEFORE anything is sent. False means do not start."""
        with self._lock:
            if self.reserved_usd or not self.can_start():
                return False
            self.reserved_usd = RUN_LIMIT_USD
            return True

    def settle(self, cost_usd: float) -> None:
        """Replace the reservation with what the investigation really cost."""
        with self._lock:
            self.reserved_usd = 0.0
            self.spent_usd += cost_usd


@dataclass
class Usage:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    unconfirmed_usd: float = 0.0  # a failed call that may still be billed


@dataclass
class Run:
    """One investigation: its progress, and later its result."""

    number: int
    real: bool
    dataset: str
    fingerprint: str  # the exact data it belongs to
    started: datetime
    steps: list[Step] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    review: Review | None = None  # the answer, after Python's checks
    problem: str | None = None  # why there is no answer
    finished: bool = False


def fingerprint(data: pd.DataFrame, sequence: list[str] | None) -> str:
    """A short code that changes if any value or the production sequence changes."""
    content = data.to_csv(index=False) + json.dumps(sequence)
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def describe_step(step: Step) -> str:
    if not step.outcome["ok"]:
        return f"Refused a request the tools do not allow: {step.outcome['error']}"
    arguments = step.tool_call.arguments
    station = arguments.get("station") if isinstance(arguments, dict) else None
    name = STEP_NAMES.get(step.tool_call.name, step.tool_call.name)
    return f"{name}: {station}" if station else name


class Investigator:
    def __init__(self, spending: Spending | None = None):
        self.spending = spending or Spending()
        self.runs: list[Run] = []
        self._lock = threading.Lock()

    @property
    def current(self) -> Run | None:
        """The investigation that is running now, if any."""
        return next((run for run in list(self.runs) if not run.finished), None)

    def finished_for(self, code: str) -> list[Run]:
        """Results for exactly this data, newest first."""
        return [run for run in reversed(self.runs) if run.finished and run.fingerprint == code]

    def start(self, data, sequence, dataset: str, real: bool, ticket: int) -> str | None:
        """Start one investigation, or return the reason it was refused.

        ticket is the number of investigations when the button was drawn. Each
        button therefore works once: a second click brings an old ticket.
        """
        with self._lock:
            if self.current:
                return "An investigation is already running. Nothing new was started."
            if ticket != len(self.runs):
                return "This was already started, or another tab ran one. Nothing new was started."
            if withheld_result(data, sequence):
                return "Python cannot rank this data, so no AI was contacted. Cost: $0."

            if real:
                # Imported here so that a page using only the simulation never loads it.
                from bottleneck_agent import llm_client

                try:
                    key = llm_client.read_api_key()
                except llm_client.SetupError as error:
                    return str(error).splitlines()[0]
                model = llm_client.ClaudeModel(key, max_cost_usd=RUN_LIMIT_USD)
                if not self.spending.reserve():
                    return "The spending limit for this launch leaves no room for another run."
            else:
                model = FakeFormModel()

            code = fingerprint(data, sequence)
            run = Run(len(self.runs) + 1, real, dataset, code, datetime.now())
            self.runs.append(run)

        # A "daemon" thread ends with the program, so closing the app is never blocked.
        threading.Thread(target=self._work, args=(run, model, data, sequence), daemon=True).start()
        return None

    def _work(self, run: Run, model, data, sequence) -> None:
        def on_step(step: Step) -> None:
            run.steps.append(step)
            run.usage = _usage(model)
            if not run.real:
                time.sleep(SIMULATED_PAUSE_SEC)

        order = describe_sequence(sequence, data["station"])
        cost_is_known = False
        try:
            result = run_agent(
                model,
                data,
                f"{QUESTION}\nProduction sequence: {order}.",
                on_step=on_step,
                sequence=sequence,
            )
            cost_is_known = True
            if result.answer is None:
                run.problem = format_ending(result)
            else:
                run.review = review_answer(data, result.answer, sequence)
        except UnreadableAnswer as error:
            run.problem = f"{error} No conclusion is given."
        except Exception as error:
            # Show only the kind of error, because its text could contain private details.
            run.problem = f"Stopped by an unexpected error ({type(error).__name__})."
        finally:
            usage = _usage(model)
            if run.real:
                if not cost_is_known:  # assume the worst, never that it was free
                    usage.unconfirmed_usd = max(RUN_LIMIT_USD - usage.cost_usd, 0.0)
                self.spending.settle(usage.cost_usd + usage.unconfirmed_usd)
            run.usage = usage
            run.finished = True  # last, because the page waits for this


def _usage(model) -> Usage:
    if isinstance(model, FakeFormModel):
        return Usage()  # the simulation contacts nobody
    return Usage(
        model.calls,
        model.input_tokens,
        model.output_tokens,
        model.spent_usd,
        model.unconfirmed_usd,
    )


def _launch_spending() -> Spending:
    """Keep one total for as long as the program runs.

    Streamlit reloads a source file that is edited while the app is open, which
    would set an ordinary variable back to $0. The sys module is never reloaded.
    """
    return vars(sys).setdefault("_bottleneck_agent_spending", Spending())


_shared = Investigator(_launch_spending())


def shared_investigator() -> Investigator:
    """The same object for every browser tab."""
    return _shared
