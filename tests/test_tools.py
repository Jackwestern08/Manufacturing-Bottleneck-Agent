"""Check the five tools, and that nothing else can be run through them."""

import json
import math

import pandas as pd
import pytest

from bottleneck_agent.tools import TOOLS, describe_tools, run_tool

APPROVED = {
    "get_station_metrics",
    "find_bottleneck",
    "get_downtime",
    "get_cycle_times",
    "get_quality",
}


def shift(station, cycle=50.0, shift="Day", downtime=60, reason="Fault", units=400, scrapped=0):
    return {
        "shift": shift,
        "station": station,
        "planned_minutes": 480,
        "downtime_minutes": downtime,
        "downtime_reason": reason,
        "ideal_cycle_time_sec": 45,
        "actual_cycle_time_sec": cycle,
        "units_produced": units,
        "units_scrapped": scrapped,
    }


def result_of(rows, name, **arguments):
    outcome = run_tool(pd.DataFrame(rows), name, arguments)
    assert outcome["ok"], outcome
    return outcome["result"]


def test_exactly_the_five_approved_tools_exist():
    assert set(TOOLS) == APPROVED
    assert {tool["name"] for tool in describe_tools()} == APPROVED


def test_approved_list_cannot_be_changed_while_running():
    with pytest.raises(TypeError):
        TOOLS["delete_everything"] = None


@pytest.mark.parametrize(
    "name",
    [
        "run_tool",  # a real function in tools.py, but not a tool
        "summarize_by_station",
        "eval",
        "os.system",
        "__import__",
        "Find_Bottleneck",
        "",
        None,
        ["find_bottleneck"],
    ],
)
def test_anything_else_is_refused(name):
    outcome = run_tool(pd.DataFrame([shift("A")]), name, {})
    assert outcome["ok"] is False
    assert "Unknown tool" in outcome["error"]


@pytest.mark.parametrize(
    "name, arguments",
    [
        ("get_downtime", {}),
        ("get_downtime", {"station": "Nowhere"}),
        ("get_downtime", {"station": ["A"]}),
        ("get_downtime", {"station": "A", "extra": 1}),
        ("get_downtime", "A"),
        ("get_downtime", None),
        ("find_bottleneck", {"station": "A"}),
    ],
)
def test_bad_arguments_give_an_error_not_a_crash(name, arguments):
    assert run_tool(pd.DataFrame([shift("A")]), name, arguments)["ok"] is False


def test_unknown_station_error_lists_the_real_ones():
    outcome = run_tool(pd.DataFrame([shift("A"), shift("B")]), "get_quality", {"station": "C"})
    assert "Stations: A, B" in outcome["error"]


def test_unexpected_failure_is_returned_as_an_error():
    broken = pd.DataFrame([shift("A")]).drop(columns="downtime_reason")
    outcome = run_tool(broken, "get_downtime", {"station": "A"})
    assert outcome == {"ok": False, "error": "get_downtime failed unexpectedly (KeyError)."}


def test_tools_do_not_change_the_data():
    data = pd.DataFrame([shift("A"), shift("B", cycle=30)])
    before = data.copy()
    for tool in describe_tools():
        assert run_tool(data, tool["name"], {name: "A" for name in tool["arguments"]})["ok"]
    pd.testing.assert_frame_equal(data, before)


def test_undefined_metrics_become_none_so_results_can_be_sent_as_json():
    rows = [shift("A"), shift("B", units=0, cycle=math.nan)]
    result = result_of(rows, "get_station_metrics")
    assert result["stations"][1]["quality"] is None
    json.dumps(result, allow_nan=False)  # raises an error if any NaN is left


@pytest.mark.parametrize(
    "rows, status, stations",
    [
        ([shift("A", 60), shift("B", 30)], "found", ["A"]),
        ([shift("A", 60), shift("B", 60), shift("C", 30)], "tied", ["A", "B"]),
        ([shift("A", 60), shift("B", 60)], "all_tied", ["A", "B"]),
        ([shift("A", 60)], "single_station", ["A"]),
    ],
)
def test_bottleneck_status(rows, status, stations):
    result = result_of(rows, "find_bottleneck")
    assert result["status"] == status
    assert result["lowest_capacity_stations"] == stations


def test_insufficient_data_is_a_result_that_names_no_bottleneck():
    result = result_of([shift("A"), shift("B", units=0)], "find_bottleneck")
    assert result["status"] == "withheld"
    assert "B" in result["reason"]
    assert "lowest_capacity_stations" not in result


def test_downtime_is_totalled_by_recorded_reason():
    rows = [
        shift("A", downtime=10, reason="Jam"),
        shift("A", downtime=50, reason="Fault"),
        shift("A", downtime=20, reason="Jam"),
        shift("A", downtime=0, reason=""),
        shift("B", downtime=99, reason="Jam"),
    ]
    result = result_of(rows, "get_downtime", station="A")
    assert result["downtime_min"] == 80
    assert result["share_of_planned_time"] == pytest.approx(80 / (4 * 480))
    assert result["recorded_reasons"] == [
        {"reason": "Fault", "minutes": 50, "shifts": 1},
        {"reason": "Jam", "minutes": 30, "shifts": 2},
    ]
    assert "not confirmed root causes" in result["note"]


def test_cycle_times_and_quality_are_split_by_shift():
    rows = [
        shift("A", cycle=50, units=300, scrapped=30),
        shift("A", cycle=60, units=100, scrapped=0, shift="Night"),
    ]
    cycles = result_of(rows, "get_cycle_times", station="A")
    assert cycles["actual_cycle_sec"] == pytest.approx((50 * 300 + 60 * 100) / 400)
    assert [item["actual_cycle_sec"] for item in cycles["by_shift"]] == [50, 60]

    quality = result_of(rows, "get_quality", station="A")
    assert quality["quality"] == pytest.approx(370 / 400)
    assert [item["quality"] for item in quality["by_shift"]] == [pytest.approx(0.9), 1]
