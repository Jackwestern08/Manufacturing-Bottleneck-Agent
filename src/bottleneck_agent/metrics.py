"""Manufacturing calculations.

UNITS
-----
The CSV records shift time in MINUTES and cycle time in SECONDS PER UNIT.
Every name below ends in its unit (_min, _sec, _per_hour), and minutes are
converted to seconds before being combined with a cycle time.

Ratios are fractions from 0 to 1. They become percentages only when printed.

Each small function works on single numbers (as in the tests) and also on
whole pandas columns (as in summarize_by_station).

UNDEFINED RESULTS
-----------------
If nothing was produced, quality is 0 / 0, which has no answer. Such results
are NaN ("not a number"). They are never replaced with 0% or 100%.
"""

import math

import pandas as pd

SECONDS_PER_MINUTE = 60
MINUTES_PER_HOUR = 60


def divide(top, bottom):
    """Divide, giving NaN instead of an error or infinity when bottom is 0."""
    if isinstance(bottom, pd.Series):
        return top / bottom.where(bottom != 0)  # where() turns the zeros into NaN
    return math.nan if bottom == 0 else top / bottom


def run_time_min(planned_min, downtime_min):
    """Minutes the station was available to run."""
    return planned_min - downtime_min


def availability(planned_min, downtime_min):
    """Share of planned time that was not lost to downtime."""
    return divide(run_time_min(planned_min, downtime_min), planned_min)


def performance(ideal_cycle_sec, units, run_min):
    """Ideal processing time for the units made, as a share of run time.

    Both slow cycles AND waiting for other stations reduce this number.
    """
    return divide(ideal_cycle_sec * units, run_min * SECONDS_PER_MINUTE)


def quality(units, scrapped):
    """Share of units that were good."""
    return divide(units - scrapped, units)


def oee(availability_ratio, performance_ratio, quality_ratio):
    """Overall Equipment Effectiveness: the three ratios multiplied."""
    return availability_ratio * performance_ratio * quality_ratio


def effective_capacity_per_hour(planned_min, downtime_min, actual_cycle_sec, quality_ratio):
    """Good units per PLANNED hour the station could make if it never waited.

    It uses the actual cycle time, which excludes waiting. That separates
    "this station is slow" from "this station had nothing to work on".
    """
    run_sec = run_time_min(planned_min, downtime_min) * SECONDS_PER_MINUTE
    possible_units = divide(run_sec, actual_cycle_sec)
    possible_good_units = possible_units * quality_ratio
    planned_hours = planned_min / MINUTES_PER_HOUR
    return divide(possible_good_units, planned_hours)


def summarize_by_station(data: pd.DataFrame) -> pd.DataFrame:
    """Combine all shifts into one row of metrics per station.

    We add up the raw minutes and units first, then calculate the ratios.
    Averaging each shift's percentages would give a short shift as much
    influence as a long one.

    A shift that made nothing still counts: its planned time and downtime are
    in the totals, but it has no effect on cycle time or quality.
    """
    # Seconds of processing in each row. Dividing the totals by total units
    # later gives an average cycle time weighted by units produced.
    rows = data.assign(
        ideal_sec=data["ideal_cycle_time_sec"] * data["units_produced"],
        actual_sec=data["actual_cycle_time_sec"] * data["units_produced"],
    )

    # sort=False keeps stations in the order they appear in the CSV.
    totals = rows.groupby("station", sort=False)[
        [
            "planned_minutes",
            "downtime_minutes",
            "units_produced",
            "units_scrapped",
            "ideal_sec",
            "actual_sec",
        ]
    ].sum()

    planned = totals["planned_minutes"]
    downtime = totals["downtime_minutes"]
    units = totals["units_produced"]
    ideal_cycle = divide(totals["ideal_sec"], units)
    actual_cycle = divide(totals["actual_sec"], units)

    summary = pd.DataFrame(index=totals.index)
    summary["planned_min"] = planned
    summary["downtime_min"] = downtime
    summary["units"] = units
    summary["scrapped"] = totals["units_scrapped"]
    summary["ideal_cycle_sec"] = ideal_cycle
    summary["actual_cycle_sec"] = actual_cycle
    summary["availability"] = availability(planned, downtime)
    # ideal_sec is already "ideal cycle x units", so units is 1 here. This gives a
    # true 0% for a station that could have run but made nothing.
    summary["performance"] = performance(totals["ideal_sec"], 1, run_time_min(planned, downtime))
    summary["quality"] = quality(units, totals["units_scrapped"])
    summary["oee"] = oee(summary["availability"], summary["performance"], summary["quality"])
    summary["capacity_per_hour"] = effective_capacity_per_hour(
        planned, downtime, actual_cycle, summary["quality"]
    )
    return summary
