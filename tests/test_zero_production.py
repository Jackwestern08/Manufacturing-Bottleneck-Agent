"""Check shifts that made nothing: real time is kept, and no result is invented."""

import math

import pandas as pd
import pytest

from bottleneck_agent import metrics
from bottleneck_agent.bottleneck import InsufficientDataError, find_bottleneck


def shift(station, units, downtime=60, cycle=50.0):
    return {
        "station": station,
        "planned_minutes": 480,
        "downtime_minutes": downtime,
        "ideal_cycle_time_sec": 45,
        "actual_cycle_time_sec": cycle,
        "units_produced": units,
        "units_scrapped": 0,
    }


def summarize(*shifts):
    return metrics.summarize_by_station(pd.DataFrame(shifts))


def test_dividing_by_zero_is_undefined_not_an_error():
    assert math.isnan(metrics.quality(0, 0))
    assert math.isnan(metrics.availability(0, 0))
    assert math.isnan(metrics.performance(45, 0, 0))
    assert math.isnan(metrics.effective_capacity_per_hour(480, 60, 0, 1))


def test_zero_shift_keeps_its_time_but_not_its_cycle_time():
    row = summarize(shift("A", 400), shift("A", 0, downtime=480, cycle=math.nan)).loc["A"]
    assert row["planned_min"] == 960
    assert row["downtime_min"] == 540
    assert row["availability"] == pytest.approx(420 / 960)
    assert row["actual_cycle_sec"] == pytest.approx(50)
    assert row["quality"] == pytest.approx(1)
    # 420 min of run time at 50 s per unit, spread over 16 planned hours.
    assert row["capacity_per_hour"] == pytest.approx(420 * 60 / 50 / 16)


def test_station_that_never_produced_has_undefined_metrics():
    row = summarize(shift("A", 0, cycle=math.nan)).loc["A"]
    assert row["availability"] == pytest.approx(0.875)  # still known
    assert row["performance"] == 0  # it had run time and made nothing
    for name in ["actual_cycle_sec", "quality", "oee", "capacity_per_hour"]:
        assert math.isnan(row[name])


def test_station_down_the_whole_time_has_undefined_performance():
    row = summarize(shift("A", 0, downtime=480, cycle=math.nan)).loc["A"]
    assert row["availability"] == 0
    assert math.isnan(row["performance"])


def test_ranking_is_withheld_if_any_station_has_no_capacity():
    summary = summarize(shift("A", 400), shift("B", 0), shift("C", 300))
    with pytest.raises(InsufficientDataError, match="for: B"):
        find_bottleneck(summary)


def test_ranking_works_if_every_station_produced_at_some_point():
    summary = summarize(shift("A", 400), shift("A", 0, downtime=480), shift("B", 400))
    assert find_bottleneck(summary).bottlenecks == ["A"]
