"""Check a realistic file in which two stations tie for different reasons.

Welding is slower and scraps more; Painting is faster but stops for longer.
Both can make exactly the same number of good units per hour.
"""

import json
import sys
from fractions import Fraction
from pathlib import Path

import pytest
from test_llm_client import FAKE_KEY, FakeInternet, asks_for, reply

import main
from bottleneck_agent import llm_client
from bottleneck_agent.answer_check import ANSWER_SCHEMA, review_answer
from bottleneck_agent.bottleneck import find_bottleneck
from bottleneck_agent.comparisons import check_comparison
from bottleneck_agent.data_loader import load_production_data
from bottleneck_agent.metrics import summarize_by_station
from bottleneck_agent.tools import run_tool

TIED_FILE = Path(__file__).parent.parent / "data" / "example_tied_bottlenecks.csv"
SEQUENCE = ["Cutting", "Welding", "Painting", "Assembly", "Packaging"]
DATA = load_production_data(TIED_FILE)  # also proves that the file is valid
SUMMARY = summarize_by_station(DATA)


def test_the_tie_is_exact_not_a_rounding_effect():
    """Fractions have no decimal errors, so == really means equal."""

    def capacity(station):
        rows = DATA[DATA["station"] == station]
        [cycle] = rows["actual_cycle_time_sec"].unique()
        planned, down, units, scrapped = (
            int(rows[name].sum())
            for name in ["planned_minutes", "downtime_minutes", "units_produced", "units_scrapped"]
        )
        run_seconds = (planned - down) * 60
        return Fraction(run_seconds, int(cycle)) * Fraction(units - scrapped, units) / (planned // 60)

    assert capacity("Welding") == capacity("Painting")
    assert float(capacity("Welding")) == pytest.approx(63.7718, abs=1e-4)


def test_all_five_stations_and_the_tied_pair_differ_in_their_inputs():
    assert set(SUMMARY.index) == set(SEQUENCE)
    welding, painting = SUMMARY.loc["Welding"], SUMMARY.loc["Painting"]
    assert (welding["actual_cycle_sec"], painting["actual_cycle_sec"]) == (50, 43)
    assert (welding["downtime_min"], painting["downtime_min"]) == (60, 210)
    assert welding["oee"] == pytest.approx(0.7617, abs=1e-4)
    assert painting["oee"] == pytest.approx(0.65)


def test_tied_stations_share_rank_1_and_the_next_is_rank_3():
    result = find_bottleneck(SUMMARY)
    assert result.ranking["rank"].to_dict() == {
        "Welding": 1,
        "Painting": 1,
        "Assembly": 3,
        "Cutting": 4,
        "Packaging": 5,
    }
    assert result.bottlenecks == ["Welding", "Painting"]
    assert result.next_stations == ["Assembly"]


@pytest.mark.parametrize("options", [[], ["--investigate"]])
def test_reports_name_both_and_never_a_single_bottleneck(monkeypatch, capsys, options):
    monkeypatch.setattr(sys, "argv", ["main.py", str(TIED_FILE), *options])
    main.main()
    output = capsys.readouterr().out
    assert "Likely bottlenecks (tied): Welding" in output
    assert "Painting" in output.split("Likely bottlenecks (tied):")[1].splitlines()[0]
    assert "Likely bottleneck:" not in output  # the single-station wording


def test_find_bottleneck_tool_reports_the_tie():
    result = run_tool(DATA, "find_bottleneck", {}, SEQUENCE)["result"]
    assert result["status"] == "tied"
    assert result["lowest_capacity_stations"] == ["Welding", "Painting"]


@pytest.mark.parametrize("station, other", [("Welding", "Painting"), ("Painting", "Welding")])
def test_claims_that_one_tied_station_is_lower_are_wrong(station, other):
    def status(relation, name=""):
        return check_comparison(
            DATA, SEQUENCE, station, "capacity_per_hour", relation, name
        ).status

    assert status("lowest") == "wrong"
    assert status("lower_than", other) == "wrong"
    assert status("equal_to", other) == "ok"


# --- The real AI's answer form ----------------------------------------------


def answer(stations):
    return {
        "bottleneck_stations": stations,
        "evidence": [
            {
                "station": station,
                "metric": "capacity_per_hour",
                "detail": "",
                "value": 63.77,
                "meaning": "Limits the line.",
            }
            for station in ["Welding", "Painting"]
        ],
        "comparisons": [
            {
                "station": "Welding",
                "metric": "capacity_per_hour",
                "relation": "equal_to",
                "other_station": "Painting",
            }
        ],
        "suggestions": ["Review welding speed and paint changeovers."],
        "limitations": "",
    }


def test_answer_form_accepts_several_bottlenecks():
    field = ANSWER_SCHEMA["properties"]["bottleneck_stations"]
    assert field == {"type": "array", "items": {"type": "string"}}  # a list, with no maximum
    assert "every tied station" in llm_client.SYSTEM_PROMPT


@pytest.mark.parametrize(
    "stations, agrees",
    [
        (["Welding", "Painting"], True),
        (["Painting", "Welding"], True),
        (["Welding"], False),
        (["Painting"], False),
        (["Welding", "Painting", "Assembly"], False),
        ([], False),
    ],
)
def test_ai_must_name_exactly_the_tied_stations(stations, agrees):
    assert review_answer(DATA, json.dumps(answer(stations)), SEQUENCE).agrees is agrees


@pytest.mark.parametrize("stations, agrees", [(["Welding", "Painting"], True), (["Welding"], False)])
def test_simulated_api_run_with_a_tie(monkeypatch, capsys, stations, agrees):
    """The real client and command, with prepared replies: nine calls, both stations examined."""
    calls = [asks_for("get_station_metrics", "call_0"), asks_for("find_bottleneck", "call_1")]
    for station in ["Welding", "Painting"]:
        for tool in ["get_downtime", "get_cycle_times", "get_quality"]:
            calls.append(asks_for(tool, f"call_{len(calls)}", station=station))
    final = reply([{"type": "text", "text": json.dumps(answer(stations))}], "end_turn")
    internet = FakeInternet(*calls, final)

    real_model = llm_client.ClaudeModel
    monkeypatch.setenv(llm_client.KEY_NAME, FAKE_KEY)
    monkeypatch.setattr(
        llm_client, "ClaudeModel", lambda key: real_model(key, http_client=internet.client())
    )
    monkeypatch.setattr(sys, "argv", ["main.py", str(TIED_FILE), "--investigate", "--real-ai"])
    main.main()
    output = capsys.readouterr().out

    assert "Welding, Painting (tied), at 63.77 good units/hr" in output
    assert "API calls: 9." in output  # within the 10-step limit and the cost limit
    assert "(2 correct, 0 wrong)" in output
    assert "[ok]    Welding has the same effective capacity" in output
    if agrees:
        assert "AI's bottleneck: Welding, Painting (agrees with Python)" in output
    else:
        assert "DISAGREES WITH PYTHON" in output
        assert "Review welding speed" not in output
