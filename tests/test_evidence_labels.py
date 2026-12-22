"""Check that "longest" and "lowest" appear only where they are true."""

from pathlib import Path

import pandas as pd
import pytest

from bottleneck_agent.bottleneck import explain_bottleneck, find_bottleneck
from bottleneck_agent.data_loader import load_production_data
from bottleneck_agent.metrics import summarize_by_station

DATA = Path(__file__).parent.parent / "data"


def explain(**stations):
    """Explain a line given station=(cycle time, availability, quality)."""
    rows = {
        name: {
            "actual_cycle_sec": cycle,
            "availability": availability,
            "quality": quality,
            "oee": 0.5,
            "capacity_per_hour": 3600 / cycle * availability * quality,
        }
        for name, (cycle, availability, quality) in stations.items()
    }
    return explain_bottleneck(find_bottleneck(pd.DataFrame.from_dict(rows, orient="index")))


def label(text, station, metric):
    """The words after the arrow for one evidence line, or "" if there is no arrow."""
    [line] = [line for line in text.splitlines() if line.startswith(f"- {station} {metric}:")]
    return line.partition(" <- ")[2]


def test_tied_example_labels_only_the_true_extremes():
    """The mistake: both tied stations were labelled longest and lowest."""
    data = load_production_data(DATA / "example_tied_bottlenecks.csv")
    text = explain_bottleneck(find_bottleneck(summarize_by_station(data)))
    assert label(text, "Welding", "actual cycle time") == "longest"
    assert label(text, "Painting", "actual cycle time") == ""
    assert label(text, "Welding", "availability") == ""
    assert label(text, "Painting", "availability") == "lowest"
    assert label(text, "Welding", "quality") == "lowest"
    assert label(text, "Painting", "quality") == ""
    # The range includes the other tied station.
    assert "Painting actual cycle time: 43.0 s/unit (other stations: 26.5 to 50.0)" in text
    assert "Welding availability: 93.8% (other stations: 78.1% to 97.4%)" in text


@pytest.mark.parametrize(
    "metric, a, b, word",
    [
        # In each case A and B share one extreme and have the same capacity.
        ("actual cycle time", (60, 0.8, 0.9), (60, 0.9, 0.8), "longest"),
        ("availability", (60, 0.8, 0.9), (50, 0.8, 0.75), "lowest"),
        ("quality", (60, 0.9, 0.8), (50, 0.75, 0.8), "lowest"),
    ],
)
def test_shared_extreme_between_tied_bottlenecks(metric, a, b, word):
    text = explain(A=a, B=b, C=(30, 0.95, 0.99))
    assert label(text, "A", metric) == f"{word} (tied with B)"
    assert label(text, "B", metric) == f"{word} (tied with A)"


def test_extreme_shared_with_a_station_that_is_not_a_bottleneck():
    text = explain(A=(60, 0.8, 0.9), B=(30, 0.8, 0.99), C=(30, 0.95, 0.9))
    assert label(text, "A", "actual cycle time") == "longest"
    assert label(text, "A", "availability") == "lowest (tied with B)"
    assert label(text, "A", "quality") == "lowest (tied with C)"


def test_three_stations_sharing_an_extreme():
    text = explain(A=(60, 0.8, 0.9), B=(30, 0.8, 0.99), C=(30, 0.8, 0.99), D=(30, 0.9, 0.99))
    assert label(text, "A", "availability") == "lowest (tied with B and C)"


def test_bottleneck_without_any_extreme_has_no_labels():
    text = explain(A=(50, 0.6, 0.9), B=(55, 0.9, 0.95), C=(30, 0.55, 0.97), D=(30, 0.95, 0.85))
    assert "Likely bottleneck: A" in text
    for metric in ["actual cycle time", "availability", "quality"]:
        assert label(text, "A", metric) == ""


def test_equal_values_everywhere_are_not_called_lowest():
    text = explain(A=(60, 0.9, 1.0), B=(30, 0.95, 1.0))
    assert label(text, "A", "quality") == "same at every station"


def test_close_values_are_not_tied_but_decimal_errors_are():
    close = explain(A=(60, 0.8, 0.9), B=(30, 0.80001, 0.99), C=(30, 0.95, 0.99))
    assert label(close, "A", "availability") == "lowest"  # both are shown as 80.0%
    noisy = explain(A=(60, 0.1 + 0.2, 0.9), B=(30, 0.3, 0.99), C=(30, 0.95, 0.99))
    assert label(noisy, "A", "availability") == "lowest (tied with B)"


def test_shared_lowest_oee_is_called_a_tie():
    text = explain(A=(60, 0.8, 0.9), B=(30, 0.9, 0.99))  # the helper gives both an OEE of 0.5
    assert "A has the lowest OEE (50.0%, tied with B)" in text
    assert "B has the lowest OEE (50.0%, tied with A)" in text
