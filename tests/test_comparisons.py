"""Regression tests for wrong comparisons made by the real AI, plus special cases.

A regression test recreates a mistake that really happened, so that it cannot
quietly come back. The three sentences below are exact quotes from live runs.
"""

import json
import math
import sys
from pathlib import Path

import pandas as pd
import pytest

import main
from bottleneck_agent import llm_client
from bottleneck_agent.agent import ModelError
from bottleneck_agent.answer_check import ANSWER_SCHEMA, format_review, review_answer
from bottleneck_agent.comparisons import check_comparison, rank_by_ideal_gap, station_values
from bottleneck_agent.data_loader import load_production_data
from bottleneck_agent.sequence import SequenceError, load_sequence
from bottleneck_agent.tools import TOOLS, run_tool

PROJECT = Path(__file__).parent.parent
SEQUENCE = ["Cutting", "Welding", "Painting", "Assembly", "Packaging"]
WELDING_FILE = PROJECT / "data" / "sample_production.csv"
PAINTING_FILE = PROJECT / "data" / "example_painting_bottleneck.csv"
WELDING_DATA = load_production_data(WELDING_FILE)
PAINTING_DATA = load_production_data(PAINTING_FILE)

QUOTE_1 = (
    "Welding runs closer to its ideal speed than the other stations, so its problem is mainly "
    "time lost to stoppages rather than slow running."
)
QUOTE_2 = (
    "Overall equipment effectiveness is below the other stations except Cutting and Packaging, "
    "driven mainly by speed loss."
)
QUOTE_3 = (
    "Output for the period is the lowest of the stations downstream of the first, which is "
    "consistent with the constraint."
)


def evidence(station, metric, value, meaning, detail=""):
    return {
        "station": station,
        "metric": metric,
        "detail": detail,
        "value": value,
        "meaning": meaning,
    }


def comparison(station, metric, relation, other_station=""):
    return {
        "station": station,
        "metric": metric,
        "relation": relation,
        "other_station": other_station,
    }


def report(data, bottleneck, evidence=(), comparisons=(), sequence=SEQUENCE, **texts):
    form = {
        "bottleneck_stations": [bottleneck],
        "evidence": list(evidence),
        "comparisons": list(comparisons),
        "suggestions": texts.get("suggestions", []),
        "limitations": texts.get("limitations", ""),
    }
    return format_review(review_answer(data, json.dumps(form), sequence))


def split_report(text):
    """Return the checked part and the unverified part of a report."""
    checked, unverified = text.split("AI INTERPRETATION - NOT VERIFIED")
    return checked, unverified


# --- The three real mistakes ------------------------------------------------

# Each entry: data, bottleneck, a correct number that came with the sentence,
# the sentence, the claim it makes, and the truth.
MISTAKES = [
    pytest.param(
        WELDING_DATA,
        "Welding",
        ("Welding", "actual_cycle_sec", 50.19),
        QUOTE_1,
        ("Welding", "cycle_over_ideal_pct", "closest_to_ideal", ""),
        "Cutting is closest to the ideal cycle time (+6.64%). Welding: +11.54%.",
        id="1-welding-closest-to-ideal",
    ),
    pytest.param(
        PAINTING_DATA,
        "Painting",
        ("Painting", "oee", 0.575),
        QUOTE_2,
        ("Painting", "oee", "lower_than", "Assembly"),
        "Painting has a higher OEE than Assembly (57.50% against 54.03%).",
        id="2-painting-oee-below-assembly",
    ),
    pytest.param(
        PAINTING_DATA,
        "Painting",
        ("Painting", "units", 845),
        QUOTE_3,
        ("Painting", "units", "lowest_downstream_of", "Cutting"),
        "Packaging has the lowest number of units produced downstream of Cutting (819). "
        "Painting: 845.",
        id="3-painting-fewest-downstream",
    ),
]


@pytest.mark.parametrize("data, bottleneck, number, quote, claim, truth", MISTAKES)
def test_mistake_entered_as_a_comparison_is_marked_wrong(
    data, bottleneck, number, quote, claim, truth
):
    finding = check_comparison(data, SEQUENCE, *claim)
    assert finding.status == "wrong"
    assert finding.fact == truth

    checked, _ = split_report(report(data, bottleneck, comparisons=[comparison(*claim)]))
    assert "[WRONG]" in checked
    assert truth in checked


@pytest.mark.parametrize("data, bottleneck, number, quote, claim, truth", MISTAKES)
def test_exact_sentence_is_never_shown_as_verified(data, bottleneck, number, quote, claim, truth):
    # The number is right, exactly as in the live run, but the sentence is not.
    station, metric, value = number
    text = report(data, bottleneck, evidence=[evidence(station, metric, value, quote)])
    checked, unverified = split_report(text)

    assert "[ok]" in checked
    assert quote not in checked
    assert quote in unverified
    line = next(line for line in unverified.splitlines() if quote in line)
    assert "[unchecked comparison]" in line
    assert "[unchecked cause]" in line


@pytest.mark.parametrize(
    "data, claim",
    [
        (WELDING_DATA, ("Welding", "cycle_over_ideal_pct", "furthest_from_ideal", "")),
        (WELDING_DATA, ("Cutting", "cycle_over_ideal_pct", "closest_to_ideal", "")),
        (PAINTING_DATA, ("Painting", "oee", "higher_than", "Assembly")),
        (PAINTING_DATA, ("Painting", "oee", "lower_than", "Welding")),
        (PAINTING_DATA, ("Packaging", "units", "lowest_downstream_of", "Cutting")),
        (PAINTING_DATA, ("Welding", "units", "highest_downstream_of", "Cutting")),
    ],
)
def test_correct_versions_are_accepted(data, claim):
    assert check_comparison(data, SEQUENCE, *claim).status == "ok"


def test_cause_stays_unverified_even_when_its_comparison_is_correct():
    cause = "Units are lowest here because of label jams."
    text = report(
        PAINTING_DATA,
        "Painting",
        evidence=[evidence("Packaging", "units", 819, cause)],
        comparisons=[comparison("Packaging", "units", "lowest_downstream_of", "Cutting")],
    )
    checked, unverified = split_report(text)
    assert "[WRONG]" not in checked
    assert cause not in checked
    assert f"[unchecked cause] {cause}" in unverified


# --- The production sequence ------------------------------------------------


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_shuffled_rows_do_not_change_downstream_results(tmp_path, seed):
    header, *rows = PAINTING_FILE.read_text(encoding="utf-8").splitlines()
    shuffled = pd.Series(rows).sample(frac=1, random_state=seed).tolist()
    assert shuffled != rows
    path = tmp_path / "shuffled.csv"
    path.write_text("\n".join([header, *shuffled]), encoding="utf-8")
    data = load_production_data(path)
    assert list(data["station"].unique()) != SEQUENCE  # the CSV order really is different

    for station in SEQUENCE:
        for relation in ["lowest_downstream_of", "highest_downstream_of"]:
            for other in SEQUENCE:
                claim = (station, "units", relation, other)
                assert check_comparison(data, SEQUENCE, *claim) == check_comparison(
                    PAINTING_DATA, SEQUENCE, *claim
                )


def test_reversing_the_sequence_changes_what_is_downstream():
    claim = ("Cutting", "units", "highest_downstream_of", "Packaging")
    assert check_comparison(PAINTING_DATA, SEQUENCE, *claim).status == "wrong"
    assert check_comparison(PAINTING_DATA, SEQUENCE[::-1], *claim).status == "ok"


@pytest.mark.parametrize(
    "sequence", [None, ["Cutting", "Welding", "Painting", "Assembly"], ["Other", "Line"]]
)
def test_downstream_cannot_be_verified_without_a_complete_sequence(sequence):
    claim = ("Packaging", "units", "lowest_downstream_of", "Cutting")
    finding = check_comparison(PAINTING_DATA, sequence, *claim)
    assert finding.status == "cannot verify"
    assert "sequence is unknown" in finding.fact

    text = report(
        PAINTING_DATA, "Painting", comparisons=[comparison(*claim)], sequence=sequence
    )
    if sequence == ["Other", "Line"]:  # nothing matches: no ranking, so no AI claims are shown
        assert "ranking withheld" in text
        assert "Packaging has the lowest" not in text
    else:
        assert "[CANNOT VERIFY] Packaging has the lowest" in text


def test_other_comparisons_do_not_need_a_sequence():
    assert check_comparison(PAINTING_DATA, None, "Packaging", "units", "lowest").status == "ok"


def test_station_that_is_not_downstream():
    finding = check_comparison(
        PAINTING_DATA, SEQUENCE, "Cutting", "units", "highest_downstream_of", "Cutting"
    )
    assert finding.status == "wrong"
    assert "not downstream" in finding.fact


def test_project_sequence_file():
    assert load_sequence(main.SEQUENCE_FILE) == SEQUENCE


def test_missing_sequence_file_means_unknown(tmp_path):
    assert load_sequence(tmp_path / "none.json") is None


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        "[]",
        "{}",
        '{"sequence": "Cutting"}',
        '{"sequence": [1]}',
        '{"sequence": ["A", "A"]}',
        '{"sequence": [" "]}',
    ],
)
def test_broken_sequence_file_is_reported(tmp_path, text):
    path = tmp_path / "sequence.json"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(SequenceError):
        load_sequence(path)


# --- Ties, missing values and other special cases ---------------------------


def line(**units_and_cycles):
    """Build a line from station=(units, actual cycle time); the ideal is always 50 s."""
    return pd.DataFrame(
        {
            "shift": "Day",
            "station": station,
            "planned_minutes": 480,
            "downtime_minutes": 60,
            "downtime_reason": "Fault",
            "ideal_cycle_time_sec": 50,
            "actual_cycle_time_sec": cycle,
            "units_produced": units,
            "units_scrapped": 0,
        }
        for station, (units, cycle) in units_and_cycles.items()
    )


def test_tied_station_is_not_the_lowest_on_its_own():
    data = line(A=(100, 55), B=(100, 55), C=(200, 55))
    finding = check_comparison(data, None, "A", "units", "lowest")
    assert finding.status == "wrong"
    assert "A and B are tied for the lowest" in finding.fact
    assert check_comparison(data, None, "A", "units", "equal_to", "B").status == "ok"
    assert check_comparison(data, None, "A", "units", "lower_than", "B").status == "wrong"


def test_undefined_metric_cannot_be_compared():
    data = line(A=(100, 55), B=(0, math.nan), C=(200, 55))
    for claim in [("A", "quality", "lowest", ""), ("A", "quality", "higher_than", "B")]:
        finding = check_comparison(data, None, *claim)
        assert finding.status == "cannot verify"
        assert "B" in finding.fact


def test_closest_to_ideal_works_in_both_directions():
    # A is 4% under ideal, B is 10% over and C is 20% under.
    data = line(A=(100, 48), B=(100, 55), C=(100, 40))
    assert rank_by_ideal_gap(station_values(data)) == ["A", "B", "C"]
    assert check_comparison(data, None, "A", "oee", "closest_to_ideal").status == "ok"
    assert check_comparison(data, None, "C", "oee", "furthest_from_ideal").status == "ok"


def test_comparisons_use_unrounded_values():
    data = line(A=(100, 55.0001), B=(100, 55))
    finding = check_comparison(data, None, "A", "actual_cycle_sec", "higher_than", "B")
    assert finding.status == "ok"


def test_invented_names_are_wrong():
    assert check_comparison(WELDING_DATA, SEQUENCE, "Oven", "oee", "lowest").status == "wrong"
    assert check_comparison(WELDING_DATA, SEQUENCE, "Welding", "profit", "lowest").status == "wrong"
    missing = check_comparison(WELDING_DATA, SEQUENCE, "Welding", "oee", "higher_than", "")
    assert missing.status == "wrong"


def test_one_station_has_nothing_to_compare():
    assert check_comparison(line(A=(1, 55)), None, "A", "units", "lowest").status == "cannot verify"


# --- Percentage over ideal, tools, form and report --------------------------


def test_percentage_over_ideal_is_calculated_and_checked():
    values = station_values(WELDING_DATA)["cycle_over_ideal_pct"]
    assert values["Welding"] == pytest.approx((50.19489 / 45 - 1) * 100, abs=1e-3)
    for value, mark in [(11.54, "[ok]"), (11.5, "[ok]"), (86.5, "[WRONG]")]:
        item = evidence("Welding", "cycle_over_ideal_pct", value, "Slow.")
        assert mark in split_report(report(WELDING_DATA, "Welding", evidence=[item]))[0]


def test_tools_return_rankings_and_percentages():
    result = run_tool(PAINTING_DATA, "get_station_metrics", {})["result"]
    rankings = {item["metric"]: item["lowest_to_highest"] for item in result["rankings"]}
    assert rankings["units"] == ["Packaging", "Assembly", "Painting", "Welding", "Cutting"]
    assert rankings["oee"] == ["Packaging", "Cutting", "Assembly", "Painting", "Welding"]
    assert result["closest_to_furthest_from_ideal_cycle"][-1] == "Painting"

    cycles = run_tool(PAINTING_DATA, "get_cycle_times", {"station": "Painting"})["result"]
    assert cycles["cycle_over_ideal_pct"] == pytest.approx(56.2278, abs=1e-3)
    assert len(TOOLS) == 5


def test_rankings_show_ties_and_missing_values():
    data = line(A=(100, 55), B=(100, 55), C=(0, math.nan))
    result = run_tool(data, "get_station_metrics", {})["result"]
    quality = next(item for item in result["rankings"] if item["metric"] == "quality")
    assert quality["lowest_to_highest"] == ["A and B (tied)"]
    assert quality["cannot_be_compared"] == ["C"]
    json.dumps(result, allow_nan=False)


def test_api_form_requires_comparisons():
    assert "comparisons" in ANSWER_SCHEMA["required"]


def test_plain_interpretation_has_no_flag_but_is_still_unverified():
    text = report(WELDING_DATA, "Welding", suggestions=["Inspect the wire feed rollers."])
    checked, unverified = split_report(text)
    assert "Inspect the wire feed rollers." not in checked
    assert "- Inspect the wire feed rollers." in unverified
    assert "[unchecked" not in unverified


@pytest.mark.parametrize("path, sequence_text", [(WELDING_FILE, "Cutting -> Welding"), (None, "unknown")])
def test_real_ai_is_told_the_sequence(monkeypatch, capsys, tmp_path, path, sequence_text):
    """Run the real-AI command with a stand-in model that records its question."""
    seen = []

    class RecordingModel:
        def __init__(self, key):
            pass

        def next_reply(self, messages, tools):
            seen.append(messages[0]["content"])
            raise ModelError("stopped by the test.")

        def usage_summary(self):
            return ""

    if path is None:  # a full line, plus a station that is not in the sequence file
        path = tmp_path / "other.csv"
        text = WELDING_FILE.read_text(encoding="utf-8")
        extra = [row.replace("Cutting", "Sawing") for row in text.splitlines() if "Cutting" in row]
        path.write_text("\n".join([text.rstrip("\n"), *extra]), encoding="utf-8")
    monkeypatch.setenv(llm_client.KEY_NAME, "sk-ant-not-a-real-key")
    monkeypatch.setattr(llm_client, "ClaudeModel", RecordingModel)
    monkeypatch.setattr(sys, "argv", ["main.py", str(path), "--investigate", "--real-ai"])
    main.main()
    assert f"Production sequence: {sequence_text}" in seen[0]
    assert f"Production sequence: {sequence_text}" in capsys.readouterr().out
