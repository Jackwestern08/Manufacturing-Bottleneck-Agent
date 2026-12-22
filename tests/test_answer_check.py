"""Check that wrong AI answers are caught, and correct ones are accepted."""

import json

import pandas as pd
import pytest

from bottleneck_agent.answer_check import (
    UnreadableAnswer,
    format_review,
    is_correct,
    review_answer,
    true_value,
)


def shift(station, cycle, shift="Day", downtime=60, reason="Fault", units=400, scrapped=0):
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


# Robot 7 is the bottleneck. Quality: Robot 7 is 0.95, Oven is 0.99.
DATA = pd.DataFrame(
    [
        shift("Robot 7", 60, scrapped=20, reason="Jam"),
        shift("Robot 7", 62, scrapped=20, shift="Night", downtime=30),
        shift("Oven", 40, scrapped=4),
        shift("Oven", 40, scrapped=4, shift="Night"),
    ]
)


def claim(station="Robot 7", metric="quality", value=0.95, detail="", meaning="Low."):
    return {
        "station": station,
        "metric": metric,
        "detail": detail,
        "value": value,
        "meaning": meaning,
    }


def review(*claims, stations=("Robot 7",), suggestions=(), limitations="None.", data=DATA):
    answer = {
        "bottleneck_stations": list(stations),
        "evidence": list(claims),
        "suggestions": list(suggestions),
        "limitations": limitations,
    }
    return review_answer(data, json.dumps(answer))


def problem(**changes):
    return review(claim(**changes)).claims[0].problem


# --- Each number must belong to its station and metric ----------------------


def test_correct_number_is_accepted():
    assert problem() is None


def test_number_from_another_station_is_caught():
    # 0.99 is a real quality value, but it is the Oven's.
    assert problem(station="Oven", value=0.99) is None
    assert "Python calculates 0.95" in problem(station="Robot 7", value=0.99)


def test_number_from_another_metric_is_caught():
    # 0.95 is this station's quality, not its availability.
    assert "Python calculates 0.906" in problem(metric="availability", value=0.95)


def test_shift_values_are_checked_against_that_shift():
    assert problem(metric="actual_cycle_sec", detail="Day", value=60) is None
    assert problem(metric="actual_cycle_sec", detail="Night", value=62) is None
    assert problem(metric="actual_cycle_sec", detail="Night", value=60) is not None
    assert problem(metric="actual_cycle_sec", detail="", value=61) is None


def test_downtime_reasons_are_checked():
    assert problem(metric="downtime_reason_min", detail="Jam", value=60) is None
    assert problem(metric="downtime_reason_min", detail="Fault", value=60) is not None
    assert "no such downtime reason" in problem(
        metric="downtime_reason_min", detail="Invented", value=60
    )


def test_invented_stations_shifts_and_metrics_are_caught():
    assert "no such station" in problem(station="Nowhere")
    assert "no such shift" in problem(detail="Weekend")
    assert "no such metric" in problem(metric="profit")


def test_undefined_metric_cannot_be_claimed():
    data = pd.DataFrame([shift("A", 60), shift("B", 60, units=0)])
    result = review(claim(station="B", value=1.0), stations=[], data=data)
    assert "cannot calculate" in result.claims[0].problem


@pytest.mark.parametrize(
    "claimed, true, expected",
    [
        (59.7949, 59.7949, True),
        (59.79, 59.7949, True),
        (59.8, 59.7949, True),
        (60, 59.7949, True),
        (59.7, 59.7949, False),
        (61, 59.7949, False),
        (4854, 4854, True),
        (4853, 4854, False),
        (4900, 4854, False),
        (0.95, 0.9506, True),
        (95.06, 0.9506, False),  # a percentage where a fraction is expected
        (1, 0.9506, False),  # rounded so far that it hides the difference
        (1, 1.0, True),
        (0, 0.0, True),
        (0, 0.004, False),
    ],
)
def test_rounding_rules(claimed, true, expected):
    assert is_correct(claimed, true) is expected


def test_true_value_matches_the_worked_example():
    row = shift("A", 50, units=480, scrapped=24)
    assert true_value(pd.DataFrame([row]), "A", "capacity_per_hour", "") == pytest.approx(59.85)


# --- Python decides the bottleneck ------------------------------------------


def test_matching_bottleneck():
    result = review(claim(), suggestions=["Check the fixture."])
    text = format_review(result)
    assert result.agrees
    assert "agrees with Python" in text
    assert "Check the fixture." in text


@pytest.mark.parametrize("stations", [["Oven"], [], ["Robot 7", "Oven"], ["Nowhere"]])
def test_wrong_bottleneck_is_overruled_and_suggestions_hidden(stations):
    text = format_review(review(claim(), stations=stations, suggestions=["Upgrade the oven."]))
    assert text.startswith("Python's result (this is the one to use):\n  Robot 7")
    assert "DISAGREES WITH PYTHON" in text
    assert "Upgrade the oven." not in text


def test_tied_stations_must_all_be_named():
    data = pd.DataFrame([shift("A", 60), shift("B", 60), shift("C", 30)])
    assert review(stations=["B", "A"], data=data).agrees
    assert not review(stations=["A"], data=data).agrees


@pytest.mark.parametrize(
    "rows",
    [
        [shift("A", 60), shift("B", 60)],  # all tied
        [shift("A", 60)],  # one station
        [shift("A", 60), shift("B", 30, units=0)],  # not enough data
    ],
)
def test_naming_a_bottleneck_is_wrong_when_python_names_none(rows):
    data = pd.DataFrame(rows)
    assert review(stations=[], data=data).agrees
    assert not review(stations=["A"], data=data).agrees


# --- Sentences and formatting -----------------------------------------------


def test_numbers_in_sentences_are_flagged_but_names_are_not():
    assert review(claim(meaning="Robot 7 is slow.")).loose_numbers == []
    result = review(
        claim(meaning="Lost 12.5% of time."), suggestions=["Save 3 hours."], limitations="Two days."
    )
    assert result.loose_numbers == ["12.5%", "3"]
    assert "Python cannot check them: 12.5%, 3" in format_review(result)


def test_wrong_numbers_are_clearly_marked():
    text = format_review(review(claim(), claim(value=0.5)))
    assert "(1 correct, 1 wrong)" in text
    assert "[WRONG] Robot 7 quality = 0.5" in text


@pytest.mark.parametrize(
    "answer",
    [
        "The bottleneck is Robot 7.",
        "[]",
        "{}",
        '{"bottleneck_stations": ["Robot 7"]}',
        json.dumps(
            {
                "bottleneck_stations": [],
                "evidence": [claim(value="high")],
                "suggestions": [],
                "limitations": "",
            }
        ),
    ],
)
def test_answer_that_ignores_the_form_is_refused(answer):
    with pytest.raises(UnreadableAnswer):
        review_answer(DATA, answer)
