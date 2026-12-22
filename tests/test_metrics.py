"""Check the calculations against answers worked out by hand.

Worked example (one station, one shift):
    planned 480 min, downtime 60 min, ideal cycle 45 s, actual cycle 50 s,
    480 units produced, 24 scrapped

    run time      480 - 60                    = 420 min = 25,200 s
    availability  420 / 480                   = 0.875
    performance   (45 x 480) / 25,200         = 0.857142...
    quality       (480 - 24) / 480            = 0.95
    OEE           (45 x 456) / (480 x 60)     = 0.7125
    capacity      (25,200 / 50) x 0.95 / 8 h  = 59.85 good units per hour

pytest.approx allows for tiny rounding differences in decimal numbers.
"""

import pandas as pd
import pytest

from bottleneck_agent import metrics


def make_row(**changes):
    """The worked example as a CSV row, with any values you want changed."""
    row = {
        "station": "Welding",
        "planned_minutes": 480,
        "downtime_minutes": 60,
        "ideal_cycle_time_sec": 45,
        "actual_cycle_time_sec": 50,
        "units_produced": 480,
        "units_scrapped": 24,
    }
    row.update(changes)
    return row


def test_run_time():
    assert metrics.run_time_min(480, 60) == 420


def test_availability():
    assert metrics.availability(480, 60) == pytest.approx(0.875)


def test_performance_converts_minutes_to_seconds():
    assert metrics.performance(45, 480, 420) == pytest.approx(21_600 / 25_200)


def test_quality():
    assert metrics.quality(480, 24) == pytest.approx(0.95)


def test_oee():
    assert metrics.oee(0.875, 21_600 / 25_200, 0.95) == pytest.approx(0.7125)


def test_effective_capacity():
    assert metrics.effective_capacity_per_hour(480, 60, 50, 0.95) == pytest.approx(59.85)


def test_capacity_is_a_rate_so_shift_length_does_not_change_it():
    # Half the planned time and half the downtime gives the same hourly rate.
    assert metrics.effective_capacity_per_hour(240, 30, 50, 0.95) == pytest.approx(59.85)


def test_waiting_lowers_oee_but_not_capacity():
    # The same station makes half the units because it is short of parts.
    summary = metrics.summarize_by_station(
        pd.DataFrame(
            [
                make_row(station="Busy"),
                make_row(station="Waiting", units_produced=240, units_scrapped=12),
            ]
        )
    )
    assert summary.loc["Waiting", "oee"] == pytest.approx(0.7125 / 2)
    assert summary.loc["Waiting", "capacity_per_hour"] == pytest.approx(59.85)


def test_summary_adds_up_shifts_before_calculating_ratios():
    # Availability: a full shift at 0.875 plus a short shift at 0.5.
    # Correct: (420 + 60) / (480 + 120) = 0.8. A plain average gives 0.6875.
    summary = metrics.summarize_by_station(
        pd.DataFrame(
            [
                make_row(),
                make_row(
                    planned_minutes=120,
                    downtime_minutes=60,
                    actual_cycle_time_sec=60,
                    units_produced=60,
                    units_scrapped=3,
                ),
            ]
        )
    )
    welding = summary.loc["Welding"]
    assert welding["availability"] == pytest.approx(0.8)
    # Weighted by units: (50 x 480 + 60 x 60) / 540, not (50 + 60) / 2.
    assert welding["actual_cycle_sec"] == pytest.approx(27_600 / 540)
