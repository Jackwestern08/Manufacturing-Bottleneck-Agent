"""Compare actual output with estimated capacity, and estimate improvements.

Every result here is an ESTIMATE. An improvement changes one thing at one
station and assumes that everything else stays exactly the same, so it shows
the most that could be gained, not what will happen.
"""

from dataclasses import dataclass

import pandas as pd

from bottleneck_agent.bottleneck import is_tied
from bottleneck_agent.metrics import MINUTES_PER_HOUR, effective_capacity_per_hour

ASSUMPTIONS = [
    "Each scenario changes one thing completely, such as removing every minute of downtime. "
    "Real improvements are smaller, so treat the results as upper limits.",
    "Everything else stays the same, at every station.",
    "Every station is scheduled for the same hours.",
    "Each shift record names one main downtime reason, so all of that record's downtime is "
    "counted under it. The time really saved could be smaller.",
    "Recorded reasons are what someone logged. They are not confirmed root causes.",
    "Every unit passes through every station once, so the line can go no faster than its "
    "slowest station.",
    "More capacity does not guarantee more output: orders, staff and materials can also limit it.",
]

NO_DOWNTIME, IDEAL_CYCLE, NO_SCRAP = "No downtime at all", "Ideal cycle time", "No scrap"


@dataclass
class OutputComparison:
    """Actual output and estimated capacity, both in good units per planned hour."""

    actual: float
    capacity: float
    same_hours: bool  # False if the two stations were scheduled for different times

    @property
    def difference(self) -> float:
        return self.actual - self.capacity  # negative: less was made than estimated possible


@dataclass
class Scenario:
    stations: list[str]
    change: str
    station_capacity: float | None  # None when several stations change together
    line_capacity: float
    line_gain: float
    limited_by: list[str]  # the stations that would limit the line afterwards
    removed_min: float = 0  # downtime taken away by this change
    downtime_min: float = 0  # all recorded downtime at these stations

    @property
    def gain_text(self) -> str:
        if self.line_gain == 0:
            return "No change"
        return "Under +0.1" if self.line_gain < 0.05 else f"+{self.line_gain:.1f}"


@dataclass
class DowntimeReason:
    """The largest recorded reason at one station."""

    names: list[str]  # more than one if several reasons have equal minutes
    minutes: float  # for one reason, not all of them added together


def compare_output(
    stations: pd.DataFrame, final_station: str, bottlenecks: list[str]
) -> OutputComparison:
    final = stations.loc[final_station]
    limit = stations.loc[bottlenecks]
    return OutputComparison(
        actual=(final["units"] - final["scrapped"]) / (final["planned_min"] / MINUTES_PER_HOUR),
        capacity=float(limit["capacity_per_hour"].min()),
        same_hours=bool((limit["planned_min"] == final["planned_min"]).all()),
    )


def improvement_scenarios(stations: pd.DataFrame, bottlenecks: list[str]) -> list[Scenario]:
    """Best cases for each bottleneck, and for all of them together if tied."""
    scenarios = []
    best = {}
    removed = 0
    for name in bottlenecks:
        options = _improved_capacities(stations.loc[name])
        best[name] = max(options.values())
        down = stations.loc[name, "downtime_min"]
        if is_tied(best[name], options[NO_DOWNTIME]):
            removed += down
        for change, capacity in options.items():
            minutes = down if change == NO_DOWNTIME else 0
            scenarios.append(_scenario([name], change, stations, {name: capacity}, minutes))

    if len(bottlenecks) > 1:
        change = "Each station's largest single improvement, together"
        scenarios.append(_scenario(bottlenecks, change, stations, best, removed))
    return scenarios


def downtime_scenarios(
    stations: pd.DataFrame, bottlenecks: list[str], largest: dict[str, DowntimeReason]
) -> list[Scenario]:
    """Remove only the largest recorded reason, leaving all other downtime in place.

    If stations are tied, also compare removing all downtime with removing each
    station's largest reason, at every tied station together.
    """
    scenarios = []
    partly, fully = {}, {}
    for name in bottlenecks:
        station = stations.loc[name]
        fully[name] = _capacity_with_downtime(station, 0)
        if name not in largest:
            continue  # no downtime was recorded here
        reason = largest[name]
        partly[name] = _capacity_with_downtime(station, station["downtime_min"] - reason.minutes)
        first, *equal = [f'"{text}"' for text in reason.names]
        change = f"No downtime recorded as {first}"
        if equal:
            change += f" (same for {' or '.join(equal)})"
        scenarios.append(
            _scenario([name], change, stations, {name: partly[name]}, reason.minutes)
        )

    if len(bottlenecks) > 1 and largest:
        everything = stations.loc[bottlenecks, "downtime_min"].sum()
        minutes = sum(largest[name].minutes for name in partly)
        change = "No downtime at all, at every tied station"
        scenarios.append(_scenario(bottlenecks, change, stations, fully, everything))
        change = "No downtime from each station's largest recorded reason"
        scenarios.append(_scenario(bottlenecks, change, stations, partly, minutes))
    return scenarios


def _capacity_with_downtime(station: pd.Series, downtime_min: float) -> float:
    """The station's capacity if only its downtime were different."""
    return effective_capacity_per_hour(
        station["planned_min"], downtime_min, station["actual_cycle_sec"], station["quality"]
    )


def _improved_capacities(station: pd.Series) -> dict[str, float]:
    """Recalculate one station's capacity three times, changing one input each time."""
    planned, down = station["planned_min"], station["downtime_min"]
    cycle, quality = station["actual_cycle_sec"], station["quality"]
    # A station can already be faster than its ideal. That is not made worse.
    ideal = min(cycle, station["ideal_cycle_sec"])
    return {
        NO_DOWNTIME: _capacity_with_downtime(station, 0),
        IDEAL_CYCLE: effective_capacity_per_hour(planned, down, ideal, quality),
        NO_SCRAP: effective_capacity_per_hour(planned, down, cycle, 1.0),
    }


def _scenario(names, change, stations, improved, removed_min) -> Scenario:
    """The line's new limit is the lowest capacity after the change.

    improved holds the new capacity of each changed station. All others keep theirs.
    """
    capacities = stations["capacity_per_hour"]
    after = capacities.copy()
    for name, capacity in improved.items():
        after[name] = capacity
    line = float(after.min())
    gain = line - float(capacities.min())
    return Scenario(
        stations=list(names),
        change=change,
        station_capacity=improved[names[0]] if len(names) == 1 else None,
        line_capacity=line,
        line_gain=0.0 if is_tied(line, float(capacities.min())) else gain,
        limited_by=[name for name, value in after.items() if is_tied(value, line)],
        removed_min=float(removed_min),
        downtime_min=float(stations.loc[names, "downtime_min"].sum()),
    )


def largest_improvements(scenarios: list[Scenario], station: str, current: float) -> list[str]:
    """The change or changes that raise one station's own capacity the most.

    Empty if nothing raises it, such as for a station with no losses left.
    """
    options = [item for item in scenarios if item.stations == [station]]
    best = max(item.station_capacity for item in options)
    if is_tied(best, current):
        return []
    return [item.change for item in options if is_tied(item.station_capacity, best)]
