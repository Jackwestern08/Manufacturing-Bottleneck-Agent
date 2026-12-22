"""Check the ranking and explanation using small made-up lines.

With no downtime and no scrap, capacity is simply 3600 / cycle time:
    60 s -> 60 per hour,  40 s -> 90 per hour,  30 s -> 120 per hour
"""

import pandas as pd
import pytest

from bottleneck_agent.bottleneck import explain_bottleneck, find_bottleneck, rank_stations
from bottleneck_agent.metrics import summarize_by_station


def make_summary(cycle_times, **changes_by_station):
    """Build a line from {station: cycle time}, then calculate its metrics."""
    rows = []
    for station, cycle_sec in cycle_times.items():
        row = {
            "station": station,
            "planned_minutes": 480,
            "downtime_minutes": 0,
            "ideal_cycle_time_sec": cycle_sec,
            "actual_cycle_time_sec": cycle_sec,
            "units_produced": 200,
            "units_scrapped": 0,
        }
        row.update(changes_by_station.get(station, {}))
        rows.append(row)
    return summarize_by_station(pd.DataFrame(rows))


def test_ranks_from_lowest_to_highest_capacity():
    ranking = rank_stations(make_summary({"A": 30, "B": 60, "C": 40}))
    assert list(ranking.index) == ["B", "C", "A"]
    assert list(ranking["rank"]) == [1, 2, 3]
    assert list(ranking["capacity_per_hour"]) == pytest.approx([60, 90, 120])


@pytest.mark.parametrize(
    "cycle_times, expected_order",
    [
        ({"A": 60, "B": 40, "C": 30}, ["A", "B", "C"]),
        ({"A": 30, "B": 60, "C": 40}, ["B", "C", "A"]),
        ({"A": 40, "B": 30, "C": 60}, ["C", "A", "B"]),
        ({"Robot 7": 30, "Oven": 60}, ["Oven", "Robot 7"]),
    ],
)
def test_ranking_changes_when_cycle_times_change(cycle_times, expected_order):
    result = find_bottleneck(make_summary(cycle_times))
    assert list(result.ranking.index) == expected_order
    assert result.bottlenecks == [expected_order[0]]


def test_more_downtime_can_move_the_bottleneck():
    cycle_times = {"A": 60, "B": 40}
    assert find_bottleneck(make_summary(cycle_times)).bottlenecks == ["A"]
    # B loses half its time: 90 -> 45 per hour, now below A's 60.
    changed = make_summary(cycle_times, B={"downtime_minutes": 240})
    assert find_bottleneck(changed).bottlenecks == ["B"]


def test_more_scrap_can_move_the_bottleneck():
    # Half of B's units are bad: 90 -> 45 good units per hour.
    changed = make_summary({"A": 60, "B": 40}, B={"units_scrapped": 100})
    assert find_bottleneck(changed).bottlenecks == ["B"]


def test_gap_to_next_station():
    result = find_bottleneck(make_summary({"A": 30, "B": 60, "C": 40}))
    assert result.next_stations == ["C"]
    assert result.gap_per_hour == pytest.approx(30)


def test_uses_unrounded_values():
    # Both print as 60.0 per hour, but A is very slightly slower.
    result = find_bottleneck(make_summary({"B": 60.0, "A": 60.001}))
    assert result.bottlenecks == ["A"]
    assert result.gap_per_hour == pytest.approx(60 - 3600 / 60.001)


def test_tied_stations_are_both_reported():
    # A is slow; B is fast but stopped half the time. Both make 60 per hour.
    summary = make_summary({"A": 60, "B": 30, "C": 40}, B={"downtime_minutes": 240})
    result = find_bottleneck(summary)
    assert result.bottlenecks == ["A", "B"]
    assert list(result.ranking["rank"]) == [1, 1, 3]
    assert result.next_stations == ["C"]
    assert result.gap_per_hour == pytest.approx(30)
    assert "tied" in explain_bottleneck(result)


def test_tiny_decimal_errors_still_count_as_a_tie():
    summary = pd.DataFrame(
        {"capacity_per_hour": [0.1 + 0.2, 0.3], "oee": [0.5, 0.6]}, index=["A", "B"]
    )
    assert find_bottleneck(summary).bottlenecks == ["A", "B"]


def test_all_stations_tied():
    result = find_bottleneck(make_summary({"A": 60, "B": 60}))
    assert result.gap_per_hour is None
    assert "No single bottleneck" in explain_bottleneck(result)


def test_single_station_has_nothing_to_compare():
    result = find_bottleneck(make_summary({"A": 60}))
    assert result.gap_per_hour is None
    assert "Only one station" in explain_bottleneck(result)


def test_lowest_oee_is_not_automatically_the_bottleneck():
    # B is twice as fast but made few units, so its OEE is lower.
    result = find_bottleneck(make_summary({"A": 60, "B": 30}, A={"units_produced": 400}))
    assert result.bottlenecks == ["A"]
    assert result.lowest_oee_stations == ["B"]
    assert "B has the lowest OEE" in explain_bottleneck(result)


def test_explanation_quotes_the_numbers_and_makes_no_root_cause_claim():
    text = explain_bottleneck(find_bottleneck(make_summary({"A": 30, "B": 60, "C": 40})))
    assert "Likely bottleneck: B" in text
    assert "60.00 good units/hr" in text
    assert "difference of 30.00 good units/hr (50.0% higher)" in text
    assert "not why" in text


def test_station_without_a_valid_capacity_is_reported():
    # Zero units makes quality 0 / 0, so there is no capacity to rank.
    with pytest.raises(ValueError, match="B"):
        find_bottleneck(make_summary({"A": 60, "B": 40}, B={"units_produced": 0}))
