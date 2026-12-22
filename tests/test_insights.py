"""Check the chart, comparison table, improvement estimates and data coverage."""

import math
import re

import pandas as pd
import pytest
from test_dashboard import (  # noqa: F401 (the last one is a fixture that runs by itself)
    SEQUENCE,
    cards,
    example,
    open_page,
    shift,
    text_of,
    only_this_computer,
)

from bottleneck_agent.dashboard import BOTTLENECK_SERIES, EXAMPLES, OTHER_SERIES, build_dashboard
from bottleneck_agent.insights import ASSUMPTIONS, IDEAL_CYCLE, NO_DOWNTIME, NO_SCRAP


def dashboard_for(name):
    return build_dashboard(example(name), SEQUENCE)


def scenario(dashboard, stations, change):
    [found] = [
        item for item in dashboard.scenarios if item.stations == stations and item.change == change
    ]
    return found


def highlighted(dashboard):
    chart = dashboard.chart
    return list(chart.loc[chart[BOTTLENECK_SERIES].notna(), "Station"])


# --- Chart -------------------------------------------------------------------


def test_chart_is_sorted_and_highlights_the_bottleneck():
    dashboard = dashboard_for("Typical week")
    chart = dashboard.chart
    capacity = chart[BOTTLENECK_SERIES].fillna(chart[OTHER_SERIES])
    assert capacity.is_monotonic_increasing
    assert highlighted(dashboard) == ["Welding"]
    # Every station has exactly one bar.
    assert (chart[[BOTTLENECK_SERIES, OTHER_SERIES]].notna().sum(axis=1) == 1).all()


def test_hover_details_include_the_capacity():
    first = dashboard_for("Typical week").chart.iloc[0]
    assert (first["Capacity"], first["Downtime"]) == ("59.8 good/hr", "590 min")


def test_chart_highlights_every_tied_bottleneck():
    assert highlighted(dashboard_for("Two tied bottlenecks")) == ["Welding", "Painting"]


def test_withheld_chart_keeps_production_order_without_highlights():
    dashboard = dashboard_for("Not enough data")
    assert highlighted(dashboard) == []
    assert list(dashboard.chart["Station"]) == [
        "Cutting",
        "Welding (capacity unknown)",
        "Painting (no data)",
        "Assembly (no data)",
        "Packaging",
    ]
    unknown = dashboard.chart[OTHER_SERIES].iloc[1:4]
    assert unknown.isna().all()  # never drawn as zero


def test_nothing_is_highlighted_when_all_stations_are_equal():
    data = pd.DataFrame([shift(name) for name in SEQUENCE])
    dashboard = build_dashboard(data, SEQUENCE)
    assert highlighted(dashboard) == []
    assert dashboard.scenarios == []
    assert "Role" not in dashboard.table


# --- Table -------------------------------------------------------------------


def test_table_puts_tied_bottlenecks_together():
    table = dashboard_for("Two tied bottlenecks").table
    assert list(table["Station"][:3]) == ["Welding", "Painting", "Assembly"]
    assert list(table["Rank"][:3]) == [1, 1, 3]
    assert list(table["Role"][:3]) == ["Bottleneck (tied)", "Bottleneck (tied)", "Next constraint"]
    assert {
        "Capacity", "Cycle time", "Downtime", "Availability", "Performance", "Quality", "OEE", "Scrap",
    } <= set(table.columns)  # fmt: skip


def test_withheld_table_has_no_rank_or_role():
    table = dashboard_for("Not enough data").table
    assert list(table["Station"]) == ["Cutting", "Welding", "Packaging"]
    assert "Rank" not in table and "Role" not in table
    assert math.isnan(table["Capacity"][1])


# --- Actual output and estimated capacity ------------------------------------


def test_comparison_shows_both_rates_and_the_difference():
    dashboard = dashboard_for("Typical week")
    actual, estimate, difference = dashboard.comparison
    assert (actual.value, estimate.value, difference.value) == ("55.7", "59.8", "4.1")
    assert "below the estimate" in difference.short
    assert "Estimate" in estimate.short
    assert "does not say which" in difference.description  # no cause is claimed


def test_output_above_the_estimate_is_not_called_below():
    # Possible in real data, for example when Packaging uses up earlier stock.
    data = pd.DataFrame([shift("Welding", units=400, cycle=60), shift("Packaging", units=500)])
    difference = build_dashboard(data, ["Welding", "Packaging"]).comparison[2]
    assert "above the estimate" in difference.short


def test_different_planned_hours_are_pointed_out():
    short_day = shift("Packaging", units=200, cycle=40) | {"planned_minutes": 240}
    data = pd.DataFrame([shift("Welding"), short_day])
    difference = build_dashboard(data, ["Welding", "Packaging"]).comparison[2]
    assert "different planned hours" in difference.short


@pytest.mark.parametrize("sequence", [None, ["Welding", "Packaging", "Shipping"]])
def test_no_comparison_without_both_numbers(sequence):
    data = pd.DataFrame([shift("Welding", cycle=60), shift("Packaging")])
    assert build_dashboard(data, sequence).comparison == []


# --- Improvement scenarios ---------------------------------------------------


def test_scenarios_match_hand_calculations():
    # A 50 s cycle is 72 units per hour. Welding ran 87.5% of the time, and 95% were good.
    data = pd.DataFrame(
        [shift("Welding", scrapped=20), shift("Packaging", units=380, cycle=20, downtime=0)]
    )
    dashboard = build_dashboard(data, ["Welding", "Packaging"])
    expected = {NO_DOWNTIME: 72 * 0.95, IDEAL_CYCLE: 80 * 0.875 * 0.95, NO_SCRAP: 72 * 0.875}
    for change, capacity in expected.items():
        found = scenario(dashboard, ["Welding"], change)
        assert found.station_capacity == pytest.approx(capacity)
        assert found.line_capacity == pytest.approx(capacity)
        assert found.line_gain == pytest.approx(capacity - 72 * 0.875 * 0.95)


def test_gain_stops_at_the_next_station():
    dashboard = dashboard_for("Slow painting station")
    found = scenario(dashboard, ["Painting"], IDEAL_CYCLE)
    assert found.station_capacity > found.line_capacity
    assert found.limited_by != ["Painting"]
    assert found.line_capacity == pytest.approx(dashboard.table["Capacity"][1])


def test_improving_one_tied_bottleneck_gains_nothing():
    dashboard = dashboard_for("Two tied bottlenecks")
    single = [item for item in dashboard.scenarios if len(item.stations) == 1]
    assert len(single) == 6
    assert all(item.line_gain == 0 for item in single)

    together = dashboard.scenarios[-1]
    assert together.stations == ["Welding", "Painting"]
    assert together.line_capacity == pytest.approx(70.9, abs=0.05)
    assert together.line_gain > 0
    assert together.limited_by == ["Welding"]


def test_a_station_faster_than_ideal_is_not_made_worse():
    data = pd.DataFrame([shift("Welding", cycle=40), shift("Packaging", cycle=20)])
    dashboard = build_dashboard(data, ["Welding", "Packaging"])
    assert scenario(dashboard, ["Welding"], IDEAL_CYCLE).line_gain == 0


def test_a_station_with_no_losses_gets_no_advice():
    data = pd.DataFrame([shift("Welding", cycle=45, downtime=0), shift("Packaging", cycle=20)])
    dashboard = build_dashboard(data, ["Welding", "Packaging"])
    assert dashboard.first_checks == [
        "Welding: none of these changes raises its estimated capacity."
    ]


def test_where_to_look_first_is_not_a_confirmed_cause():
    [check] = dashboard_for("Typical week").first_checks
    assert "removing its downtime" in check
    assert "Wire feed jam (210 min)" in check
    assert "Confirm it on the shop floor" in check
    assert "root cause" not in check


# --- All downtime compared with one recorded reason ---------------------------


def reason_scenario(dashboard, station):
    [found] = [item for item in dashboard.downtime_scenarios if item.stations == [station]]
    return found


def stops(station, minutes_by_reason, **values):
    """One full shift for each reason."""
    return [
        shift(station, downtime=minutes, **values) | {"downtime_reason": reason}
        for reason, minutes in minutes_by_reason.items()
    ]


def test_one_reason_gains_less_than_all_downtime():
    # Welding: 4,800 planned min, 590 down, of which Wire feed jam is 210.
    # Only the run time changes, from 4,210 min to 4,420 (one reason) or 4,800 (all).
    dashboard = dashboard_for("Typical week")
    current = dashboard.table["Capacity"][0]
    everything = scenario(dashboard, ["Welding"], NO_DOWNTIME)
    one = reason_scenario(dashboard, "Welding")

    assert one.change == 'No downtime recorded as "Wire feed jam"'
    assert (one.removed_min, one.downtime_min) == (210, 590)
    assert (everything.removed_min, everything.downtime_min) == (590, 590)
    assert one.line_capacity == pytest.approx(current * 4420 / 4210)
    assert everything.line_capacity == pytest.approx(current * 4800 / 4210)
    assert 0 < one.line_gain < everything.line_gain


def test_a_reason_is_added_up_over_every_shift():
    # Jam stops twice for 50 min. Together that is more than the single 80 min fault.
    data = pd.DataFrame(
        [
            *stops("Welding", {"Jam": 50, "Fault": 80}),
            *stops("Welding", {"Jam": 50}),
            shift("Packaging", cycle=20),
        ]
    )
    one = reason_scenario(build_dashboard(data, ["Welding", "Packaging"]), "Welding")
    assert one.change == 'No downtime recorded as "Jam"'
    assert (one.removed_min, one.downtime_min) == (100, 180)
    # 72 units per hour at full speed, running 1,360 of 1,440 min.
    assert one.line_capacity == pytest.approx(72 * 1360 / 1440)


def test_only_the_downtime_changes():
    data = pd.DataFrame(
        [*stops("Welding", {"Jam": 96, "Fault": 48}, scrapped=40), shift("Packaging", cycle=20)]
    )
    one = reason_scenario(build_dashboard(data, ["Welding", "Packaging"]), "Welding")
    # Still a 50 s cycle (72 per hour) and 90% good. 48 of 960 min stay stopped.
    assert one.station_capacity == pytest.approx(72 * 0.90 * 0.95)


def test_removing_one_reason_is_limited_by_the_next_station():
    # Welding could reach 72 per hour, but Packaging stops the line at 60.
    data = pd.DataFrame(
        [
            *stops("Welding", {"Jam": 240}, units=280),
            shift("Packaging", units=280, cycle=60, downtime=0),
        ]
    )
    dashboard = build_dashboard(data, ["Welding", "Packaging"])
    one = reason_scenario(dashboard, "Welding")
    assert one.station_capacity == pytest.approx(72)
    assert one.line_capacity == pytest.approx(60)
    assert one.line_gain == pytest.approx(60 - 36)
    assert one.limited_by == ["Packaging"]


def test_removing_one_reason_at_one_tied_station_gains_nothing():
    dashboard = dashboard_for("Two tied bottlenecks")
    for station, other in (("Welding", "Painting"), ("Painting", "Welding")):
        one = reason_scenario(dashboard, station)
        assert one.station_capacity > one.line_capacity
        assert one.line_gain == 0
        assert one.limited_by == [other]


def test_tied_stations_improved_together():
    dashboard = dashboard_for("Two tied bottlenecks")
    current = dashboard.table["Capacity"][0]
    everything, largest = [item for item in dashboard.downtime_scenarios if len(item.stations) > 1]
    # Welding runs 900 of 960 min. Its largest reason is 30 min, and all of them are 60.
    # Painting improves more, so Welding limits the line both times.
    assert everything.line_capacity == pytest.approx(current * 960 / 900)
    assert largest.line_capacity == pytest.approx(current * 930 / 900)
    assert everything.limited_by == largest.limited_by == ["Welding"]
    assert (everything.removed_min, largest.removed_min) == (270, 140)


def test_equal_reasons_are_both_named_but_not_added_together():
    one = reason_scenario(dashboard_for("Two tied bottlenecks"), "Welding")
    assert '"Wire feed jam"' in one.change and '"Fixture changeover"' in one.change
    assert "same for" in one.change
    assert one.removed_min == 30  # one of them, not 60


def test_a_station_without_downtime_has_no_reason_to_remove():
    data = pd.DataFrame([shift("Welding", downtime=0), shift("Packaging", cycle=20)])
    dashboard = build_dashboard(data, ["Welding", "Packaging"])
    assert dashboard.downtime_scenarios == []
    assert scenario(dashboard, ["Welding"], NO_DOWNTIME).line_gain == 0


def test_a_tie_with_downtime_at_only_one_station():
    # Both make 63 per hour. Only Welding has downtime to remove.
    data = pd.DataFrame(
        [
            shift("Welding"),
            shift("Painting", cycle=3600 / 63, downtime=0),
            shift("Packaging", cycle=20),
        ]
    )
    dashboard = build_dashboard(data, ["Welding", "Painting", "Packaging"])
    assert dashboard.status == "tied"
    assert all(item.line_gain == 0 for item in dashboard.downtime_scenarios)


def test_the_advice_gives_both_gains():
    dashboard = dashboard_for("Typical week")
    [check] = dashboard.first_checks
    assert "Theoretical line gain: +8.4 if all 590 min were eliminated" in check
    assert "but +3.0 if only its largest recorded reason, Wire feed jam (210 min)" in check


def test_the_advice_when_another_station_still_limits_the_line():
    painting = dashboard_for("Two tied bottlenecks").first_checks[1]
    assert "no change, whether all 210 min or only its largest recorded reason" in painting
    assert "Nozzle blockage (110 min)" in painting
    assert "Welding would limit the line" in painting


def test_the_advice_when_one_reason_explains_all_downtime():
    [check] = dashboard_for("Night shift with no production").first_checks
    assert "if all 540 min were eliminated. All of it was recorded as Robot fault." in check


@pytest.mark.parametrize("name", [name for name in EXAMPLES if name != "File with errors"])
def test_recorded_reasons_are_never_called_causes(name):
    data = example(name)
    dashboard = build_dashboard(data, SEQUENCE)
    texts = [
        *(item.change for item in dashboard.all_scenarios),
        *dashboard.first_checks,
        *(card.short + card.description for card in cards(dashboard).values()),
    ]
    if dashboard.withheld:
        texts += dashboard.withheld["what_the_data_shows"]
    # A shift without downtime has a blank reason, which would match every text.
    reasons = [text for text in data["downtime_reason"].dropna().unique() if text.strip()]
    assert reasons
    for text in texts:
        if any(reason in text for reason in reasons):
            assert "recorded" in text
            assert not re.search(r"\bcaus|due to|because of|root|driven by", text, re.IGNORECASE)
    assert any("not confirmed root causes" in text for text in ASSUMPTIONS)


def test_all_downtime_is_listed_directly_above_one_reason():
    changes = [item.change for item in dashboard_for("Typical week").all_scenarios]
    assert changes == [NO_DOWNTIME, 'No downtime recorded as "Wire feed jam"', IDEAL_CYCLE, NO_SCRAP]


def test_page_separates_all_downtime_from_one_reason():
    shown = text_of(open_page())
    assert "Theoretical estimates" in shown
    assert "590 of 590 min" in shown and "210 of 590 min" in shown


def test_withheld_ranking_has_no_downtime_scenarios():
    assert dashboard_for("Not enough data").all_scenarios == []


# --- Coverage ----------------------------------------------------------------


@pytest.mark.parametrize("name", ["Not enough data", "Two stations missing"])
def test_partial_totals_are_labelled(name):
    dashboard = dashboard_for(name)
    assert dashboard.coverage.text == "3 of 5 stations"
    shown = cards(dashboard)
    for label in ("Scrapped units", "Cumulative station downtime", "Share of planned station time"):
        assert shown[label].partial == "Partial: 3 of 5 stations"
    assert shown["Finished good units"].partial == ""  # needs only the last station


def test_complete_data_has_no_partial_labels():
    dashboard = dashboard_for("Typical week")
    assert dashboard.coverage.text == "5 of 5 stations"
    assert all(card.partial == "" for card in cards(dashboard).values())


def test_unknown_line_is_not_called_complete():
    dashboard = build_dashboard(example("Typical week"), None)
    assert "expected number unknown" in dashboard.coverage.text
    assert cards(dashboard)["Scrapped units"].partial == "Coverage unknown"
    assert len(dashboard.warnings) == 1


def test_withheld_page_does_not_repeat_its_reasons():
    assert dashboard_for("Not enough data").warnings == []
    other_line = pd.DataFrame([shift("Molding"), shift("Trimming")])
    dashboard = build_dashboard(other_line, SEQUENCE)
    assert dashboard.warnings == []
    assert "No station in the data" in dashboard.withheld["reason"]
    assert dashboard.coverage.text == "0 of 5 stations"


def test_unexpected_station_names_are_still_reported():
    data = pd.DataFrame([shift("Welding"), shift("Weldign")])
    [warning] = build_dashboard(data, SEQUENCE).warnings
    assert "Weldign" in warning
    assert "no rows" not in warning  # the withheld explanation says this


def test_withheld_ranking_gives_no_improvement_advice():
    dashboard = dashboard_for("Not enough data")
    assert dashboard.scenarios == dashboard.comparison == dashboard.first_checks == []


# --- The page ----------------------------------------------------------------


def test_page_shows_the_new_sections():
    page = open_page()
    shown = text_of(page)
    for text in (
        "5 of 5 stations",
        "Estimated capacity by station",
        "Actual output and estimated capacity",
        "Station comparison",
        "Best-case improvement scenarios",
        "upper limits",
        "recorded reasons are not confirmed root causes",
    ):
        assert text in shown
    assert len(page.dataframe) == 1
    assert len(page.expander) == 2


def test_withheld_page_shows_coverage_but_no_scenarios():
    page = open_page()
    page.selectbox[0].select("Not enough data").run()
    shown = text_of(page)
    assert "Not ranked. Shown in production order." in shown
    assert "Partial: 3 of 5 stations" in shown
    assert "Best-case improvement scenarios" not in shown
    assert "Bottlenecks are shaded" not in shown
