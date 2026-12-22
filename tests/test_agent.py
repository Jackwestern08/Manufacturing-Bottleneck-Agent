"""Check the agent loop, the fake model and the --investigate option."""

import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

from bottleneck_agent.agent import (
    ModelReply,
    ToolCall,
    format_ending,
    format_step,
    run_agent,
)
from bottleneck_agent.data_loader import load_production_data
from bottleneck_agent.fake_model import FakeModel

PROJECT = Path(__file__).parent.parent


class ScriptedModel:
    """Gives prepared replies in order, then repeats the last one forever."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.seen = []  # a copy of the messages received at each call

    def next_reply(self, messages, tools):
        self.seen.append(list(messages))
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]


def call(name, **arguments):
    return ModelReply(tool_call=ToolCall(name, arguments))


def line(cycle_times, **changes_by_station):
    """Build a line from {station: cycle time}."""
    rows = []
    for station, cycle in cycle_times.items():
        row = {
            "shift": "Day",
            "station": station,
            "planned_minutes": 480,
            "downtime_minutes": 0,
            "downtime_reason": "",
            "ideal_cycle_time_sec": cycle,
            "actual_cycle_time_sec": cycle,
            "units_produced": 200,
            "units_scrapped": 0,
        }
        rows.append({**row, **changes_by_station.get(station, {})})
    return pd.DataFrame(rows)


DATA = line({"A": 60, "B": 40, "C": 30})


# --- The loop ---------------------------------------------------------------


def test_tool_result_is_sent_back_to_the_model():
    model = ScriptedModel(call("find_bottleneck"), ModelReply(answer="Done"))
    result = run_agent(model, DATA)
    assert result.answer == "Done"
    assert [message["role"] for message in model.seen[1]] == ["user", "tool_request", "tool_result"]
    assert model.seen[1][-1]["content"]["result"]["lowest_capacity_stations"] == ["A"]


def test_endless_requests_stop_at_ten_steps():
    model = ScriptedModel(call("find_bottleneck"))
    result = run_agent(model, DATA)
    assert len(model.seen) == 10
    assert len(result.steps) == 10
    assert result.answer is None
    assert "No conclusion is given" in format_ending(result)


def test_answer_on_the_last_allowed_step_is_accepted():
    replies = [call("find_bottleneck")] * 9 + [ModelReply(answer="Just in time")]
    assert run_agent(ScriptedModel(*replies), DATA).answer == "Just in time"


def test_empty_replies_also_count_towards_the_limit():
    model = ScriptedModel(ModelReply())
    assert run_agent(model, DATA).answer is None
    assert len(model.seen) == 10


def test_step_limit_must_be_positive():
    with pytest.raises(ValueError):
        run_agent(ScriptedModel(ModelReply(answer="Hi")), DATA, max_steps=0)


def test_model_can_recover_from_tool_errors():
    model = ScriptedModel(
        call("delete_files"),
        call("get_quality", station="Nowhere"),
        call("get_quality", station="A"),
        ModelReply(answer="Recovered"),
    )
    result = run_agent(model, DATA)
    assert [step.outcome["ok"] for step in result.steps] == [False, False, True]
    assert result.answer == "Recovered"


def test_every_request_and_result_is_displayed():
    shown = []
    model = ScriptedModel(
        call("get_quality", station="A"), call("delete_files"), ModelReply(answer="Done")
    )
    run_agent(model, DATA, on_step=lambda step: shown.append(format_step(step)))
    assert "Step 1  Tool request: get_quality(station='A')" in shown[0]
    assert "quality: 1" in shown[0]
    assert "Step 2  Tool request: delete_files()" in shown[1]
    assert "Tool error: Unknown tool" in shown[1]


# --- The fake model ---------------------------------------------------------


def requests(result):
    return [(step.tool_call.name, step.tool_call.arguments.get("station")) for step in result.steps]


@pytest.mark.parametrize("cycle_times, slowest", [({"A": 60, "B": 30}, "A"), ({"A": 30, "B": 60}, "B")])
def test_fake_investigates_whichever_station_the_data_points_to(cycle_times, slowest):
    result = run_agent(FakeModel(), line(cycle_times))
    assert requests(result) == [
        ("get_station_metrics", None),
        ("find_bottleneck", None),
        ("get_downtime", slowest),
        ("get_cycle_times", slowest),
        ("get_quality", slowest),
    ]
    assert f"Likely bottleneck: {slowest}, at 60.00 good units/hr" in result.answer


def test_two_tied_stations_are_both_investigated():
    result = run_agent(FakeModel(), line({"A": 60, "B": 60, "C": 30}))
    assert "Likely bottlenecks (tied): A, B" in result.answer
    assert "What the data shows for A" in result.answer
    assert "What the data shows for B" in result.answer


def test_many_tied_stations_finish_and_say_what_was_skipped():
    result = run_agent(FakeModel(), line({"A": 60, "B": 60, "C": 60, "D": 60, "E": 30}))
    assert "Likely bottlenecks (tied): A, B, C, D" in result.answer
    assert "not examined in detail: C, D" in result.answer


def test_all_tied_and_single_station_name_no_bottleneck():
    assert "no single bottleneck" in run_agent(FakeModel(), line({"A": 60, "B": 60})).answer
    assert "nothing to compare" in run_agent(FakeModel(), line({"A": 60})).answer


def test_insufficient_data_names_no_bottleneck():
    data = line({"A": 60, "B": 30}, B={"units_produced": 0})
    answer = run_agent(FakeModel(), data).answer
    assert "No bottleneck is named" in answer
    assert "Likely bottleneck" not in answer


def test_recorded_reasons_are_not_presented_as_root_causes():
    data = line({"A": 60, "B": 30}, A={"downtime_minutes": 60, "downtime_reason": "Robot fault"})
    answer = run_agent(FakeModel(), data).answer
    assert "Most-recorded reason by minutes: Robot fault (60 min)" in answer
    assert "Root cause: not confirmed" in answer


def test_answer_reports_a_failed_tool_instead_of_guessing():
    # Without this column get_downtime fails, but the other tools still work.
    data = line({"A": 60, "B": 30}).drop(columns="downtime_reason")
    answer = run_agent(FakeModel(), data).answer
    assert "get_downtime is unavailable" in answer
    assert "Quality: 100.0% good" in answer


def test_every_answer_is_labelled_as_simulated():
    for data in [DATA, line({"A": 60}), line({"A": 60, "B": 60})]:
        assert run_agent(FakeModel(), data).answer.startswith("[Simulated AI answer]")


def test_sample_data_finds_the_planted_bottleneck():
    data = load_production_data(PROJECT / "data" / "sample_production.csv")
    result = run_agent(FakeModel(), data)
    assert "Likely bottleneck: Welding, at 59.79 good units/hr" in result.answer


# --- The command line -------------------------------------------------------


def run_script(*arguments):
    return subprocess.run([sys.executable, *arguments], capture_output=True, text=True, cwd=PROJECT)


def test_investigate_option():
    result = run_script("main.py", "data/example_painting_bottleneck.csv", "--investigate")
    assert result.returncode == 0
    assert "SIMULATED AI" in result.stdout
    assert "Tool request: get_downtime(station='Painting')" in result.stdout
    assert "Likely bottleneck: Painting" in result.stdout


def test_investigate_still_rejects_invalid_files():
    result = run_script("main.py", "data/example_invalid.csv", "--investigate")
    assert result.returncode == 1
    assert "The file was rejected" in result.stderr
    assert result.stdout == ""


def test_step_limit_demo():
    result = run_script("examples/step_limit_demo.py")
    assert result.returncode == 0
    assert "Step 10 " in result.stdout
    assert "Step 11 " not in result.stdout
    assert "Investigation incomplete" in result.stdout
