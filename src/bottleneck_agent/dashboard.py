"""Decide what the dashboard shows. This file knows nothing about Streamlit.

Keeping the decisions here and the drawing in app.py means they can be tested
without opening a browser. Every number comes from the existing modules.
"""

import math
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from bottleneck_agent.bottleneck import is_tied, stations_without_capacity
from bottleneck_agent.completeness import (
    missing_stations,
    sequence_warnings,
)
from bottleneck_agent.data_loader import load_production_data
from bottleneck_agent.insights import (
    IDEAL_CYCLE,
    NO_DOWNTIME,
    NO_SCRAP,
    DowntimeReason,
    Scenario,
    compare_output,
    downtime_scenarios,
    improvement_scenarios,
    largest_improvements,
)
from bottleneck_agent.metrics import summarize_by_station
from bottleneck_agent.tools import find_bottleneck, get_downtime

# What the user sees in the dropdown, and the file behind it.
EXAMPLES = {
    "Typical week": "sample_production.csv",
    "Slow painting station": "example_painting_bottleneck.csv",
    "Two tied bottlenecks": "example_tied_bottlenecks.csv",
    "Night shift with no production": "example_zero_production_full_line.csv",
    "Two stations missing": "example_zero_production.csv",
    "Not enough data": "example_insufficient.csv",
    "File with errors": "example_invalid.csv",
}

NOT_AVAILABLE = "Not available"

# Cards that add several stations together, so missing stations make them incomplete.
TOTALS = {"Scrapped units", "Cumulative station downtime", "Share of planned station time"}

BOTTLENECK_SERIES = "Likely bottleneck"
OTHER_SERIES = "Other stations"

# Table heading -> column calculated in metrics.py
TABLE_COLUMNS = {
    "Capacity": "capacity_per_hour",
    "Cycle time": "actual_cycle_sec",
    "Ideal cycle": "ideal_cycle_sec",
    "Downtime": "downtime_min",
    "Availability": "availability",
    "Performance": "performance",
    "Quality": "quality",
    "OEE": "oee",
    "Scrap": "scrapped",
}

CHECKS = {
    NO_DOWNTIME: "removing its downtime",
    IDEAL_CYCLE: "reaching its ideal cycle time",
    NO_SCRAP: "removing its scrap",
}


@dataclass
class Card:
    label: str
    value: str
    description: str  # the full explanation, shown in the help section
    unit: str = ""
    highlight: bool = False
    short: str = ""  # a few words, always visible on the card
    partial: str = ""  # a label for a total that does not cover every station


@dataclass
class Section:
    title: str
    subtitle: str
    cards: list[Card]


@dataclass
class Recommendation:
    """Something to check on the shop floor, with the numbers that point to it."""

    station: str
    action: str
    basis: str
    gain: str  # theoretical


@dataclass
class Coverage:
    """How much of the configured line the data covers."""

    present: int  # configured stations that have data
    expected: int | None  # None if no sequence is configured
    missing: list[str]
    without_capacity: list[str]

    @property
    def text(self) -> str:
        if self.expected is None:
            count = f"{self.present} station{'' if self.present == 1 else 's'}"
            return f"{count} (expected number unknown)"
        return f"{self.present} of {self.expected} stations"

    @property
    def is_partial(self) -> bool:
        return self.expected is None or self.present < self.expected


@dataclass
class Dashboard:
    status: str  # "found", "tied", "all_tied", "single_station" or "withheld"
    summary: list[Card]  # empty if the ranking is withheld
    sections: list[Section]
    warnings: list[str] = field(default_factory=list)
    withheld: dict | None = None  # Python's reasons and next steps
    coverage: Coverage | None = None
    chart: pd.DataFrame | None = None  # one row per bar, from top to bottom
    table: pd.DataFrame | None = None  # one row per station, in the same order
    comparison: list[Card] = field(default_factory=list)  # actual, estimate, difference
    scenarios: list[Scenario] = field(default_factory=list)
    downtime_scenarios: list[Scenario] = field(default_factory=list)  # one reason, not all
    first_checks: list[str] = field(default_factory=list)
    recommendations: list[Recommendation] = field(default_factory=list)

    @property
    def all_scenarios(self) -> list[Scenario]:
        """Every scenario, with "all downtime" directly above "one reason"."""
        every = [*self.scenarios, *self.downtime_scenarios]
        single = [item for item in every if len(item.stations) == 1]
        names = list(dict.fromkeys(item.stations[0] for item in single))
        single.sort(key=lambda item: (names.index(item.stations[0]), item.removed_min == 0))
        together = [item for item in every if len(item.stations) > 1]
        return [*single, *together[1:], *together[:1]]  # the largest improvement comes last


def load_upload(content: bytes) -> pd.DataFrame:
    """Validate an uploaded file with the same loader the command line uses.

    The loader reads from disk, so the content is saved to a private temporary
    folder that is deleted straight afterwards.
    """
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "upload.csv"
        path.write_bytes(content)
        return load_production_data(path)


def build_dashboard(data: pd.DataFrame, sequence: list[str] | None) -> Dashboard:
    found = find_bottleneck(data, sequence)
    stations = summarize_by_station(data)
    withheld = found if found["status"] == "withheld" else None

    coverage = _coverage(data, sequence, stations)
    named = found["lowest_capacity_stations"] if found["status"] in ("found", "tied") else []
    following = found["next_stations"] if named else []

    sections = [
        _actual_production(stations, sequence, bool(withheld)),
        _downtime(stations),
        *(_station_health(stations, name) for name in named),
    ]
    if coverage.is_partial:
        _label_partial_totals(sections, coverage)

    order = _display_order(found, stations, sequence)
    scenarios = improvement_scenarios(stations, named) if named else []
    largest = _largest_reasons(data, named)
    by_reason = downtime_scenarios(stations, named, largest)
    return Dashboard(
        status=found["status"],
        summary=[] if withheld else _summary(found),
        sections=sections,
        warnings=_warnings(data, sequence, withheld),
        withheld=withheld,
        coverage=coverage,
        chart=_chart_rows(stations, order, named),
        table=_table_rows(stations, order, found, named, following),
        comparison=_comparison(stations, sequence, named, sections[0]),
        scenarios=scenarios,
        downtime_scenarios=by_reason,
        first_checks=[
            _first_check(stations, scenarios, by_reason, largest, name) for name in named
        ],
        recommendations=[
            item
            for name in named
            for item in _recommendations(stations.loc[name], scenarios, by_reason, largest, name)
        ],
    )


# --- Coverage and order ------------------------------------------------------


def _coverage(data, sequence, stations) -> Coverage:
    missing = missing_stations(sequence, data["station"])
    return Coverage(
        present=len(stations) if sequence is None else len(sequence) - len(missing),
        expected=None if sequence is None else len(sequence),
        missing=missing,
        without_capacity=stations_without_capacity(stations),
    )


def _label_partial_totals(sections: list[Section], coverage: Coverage) -> None:
    """Mark totals that add stations together. One station's own numbers are complete."""
    label = "Coverage unknown" if coverage.expected is None else f"Partial: {coverage.text}"
    for section in sections:
        for card in section.cards:
            if card.label in TOTALS:
                card.partial = label


def _warnings(data, sequence, withheld) -> list[str]:
    """Leave out warnings that the withheld explanation already gives."""
    if withheld is None or sequence is None:
        return sequence_warnings(data, sequence)
    # Compare only with the stations found, so just unexpected names are reported.
    found = [name for name in sequence if name in set(data["station"])]
    return sequence_warnings(data, found) if found else []


def _display_order(found: dict, stations: pd.DataFrame, sequence: list[str] | None) -> list[str]:
    """Lowest capacity first, or production order if nothing can be ranked.

    Production order includes missing stations, so gaps in the data are visible.
    """
    if found["status"] != "withheld":
        return [row["station"] for row in found["ranking"]]
    return [*(sequence or []), *(name for name in stations.index if name not in (sequence or []))]


# --- Chart and table ---------------------------------------------------------


def _percent(value: float) -> str:
    return "n/a" if pd.isna(value) else f"{value:.1%}"


def _chart_rows(stations: pd.DataFrame, order: list[str], named: list[str]) -> pd.DataFrame:
    """Two capacity columns, so that bottlenecks can have their own color and legend entry.

    An unknown capacity stays empty. It is never drawn as zero.
    """
    rows = []
    for name in order:
        row = stations.loc[name] if name in stations.index else None
        capacity = math.nan if row is None else row["capacity_per_hour"]
        if row is None:
            label = f"{name} (no data)"
        elif math.isnan(capacity):
            label = f"{name} (capacity unknown)"
        else:
            label = name
        rows.append(
            {
                "Station": label,
                BOTTLENECK_SERIES: capacity if name in named else math.nan,
                OTHER_SERIES: math.nan if name in named else capacity,
                "Capacity": "n/a" if math.isnan(capacity) else f"{capacity:.1f} good/hr",
                "Cycle time": "n/a"
                if row is None or math.isnan(row["actual_cycle_sec"])
                else f"{row['actual_cycle_sec']:.1f} s/unit",
                "Downtime": "n/a" if row is None else f"{row['downtime_min']:,.0f} min",
                "Availability": "n/a" if row is None else _percent(row["availability"]),
                "Quality": "n/a" if row is None else _percent(row["quality"]),
                "OEE": "n/a" if row is None else _percent(row["oee"]),
            }
        )
    return pd.DataFrame(rows)


def _table_rows(stations, order, found, named, following) -> pd.DataFrame:
    """Unrounded values, so that sorting on the page is exact. app.py formats them."""
    present = stations.loc[[name for name in order if name in stations.index]]
    table = pd.DataFrame({"Station": present.index})
    if named:
        ranks = {row["station"]: row["rank"] for row in found["ranking"]}
        roles = {name: "Bottleneck" for name in named} | {name: "Next constraint" for name in following}
        if len(named) > 1:
            roles |= {name: "Bottleneck (tied)" for name in named}
        table["Rank"] = [ranks[name] for name in present.index]
        table["Role"] = [roles.get(name, "") for name in present.index]
    for column, source in TABLE_COLUMNS.items():
        table[column] = present[source].to_numpy()
    return table


# --- Insights ----------------------------------------------------------------


def _comparison(stations, sequence, named: list[str], production: Section) -> list[Card]:
    """Actual output beside estimated capacity. Empty if either one is unknown."""
    final = sequence[-1] if sequence else None
    if not named or final not in stations.index:
        return []
    result = compare_output(stations, final, named)
    [actual] = [card for card in production.cards if card.label == "Actual output rate"]

    if is_tied(result.actual, result.capacity):
        size, direction = "0.0", "Actual output matches the estimate"
    else:
        size = f"{abs(result.difference):.1f}"
        side = "below" if result.difference < 0 else "above"
        share = abs(result.difference) / result.capacity if result.capacity else None
        direction = f"Actual output is {'' if share is None else f'{share:.1%} '}{side} the estimate"
    note = (
        ""
        if result.same_hours
        else f" {final} and the bottleneck had different planned hours, so compare with care."
    )
    return [
        actual,
        Card(
            "Estimated line capacity",
            f"{result.capacity:.1f}",
            "The lowest estimated capacity of any station. The line cannot keep going faster "
            "than this.",
            unit="good units per planned hour",
            short=f"Estimate, limited by {' and '.join(named)}",
        ),
        Card(
            "Difference",
            size,
            "Actual output rate minus estimated line capacity. It can include time the bottleneck "
            "spent waiting and scrap at later stations. The data does not say which." + note,
            unit="good units per planned hour",
            short=direction + ("." + note if note else ""),
        ),
    ]


def _largest_reasons(data: pd.DataFrame, named: list[str]) -> dict[str, DowntimeReason]:
    """Leave out stations without downtime, because they have no reason to remove."""
    largest = {}
    for name in named:
        reasons = get_downtime(data, name)["recorded_reasons"]
        if reasons:
            most = reasons[0]["minutes"]
            names = [item["reason"] for item in reasons if item["minutes"] == most]
            largest[name] = DowntimeReason(names, most)
    return largest


def _first_check(stations, scenarios, by_reason, largest, name: str) -> str:
    """Point to the largest estimated gain. This is where to look, not a root cause."""
    changes = largest_improvements(scenarios, name, stations.loc[name, "capacity_per_hour"])
    if not changes:
        return f"{name}: none of these changes raises its estimated capacity."
    options = " or ".join(CHECKS[item] for item in changes)
    text = f"{name}: its largest best-case gain is from {options}."
    if NO_DOWNTIME in changes:
        text += f" {_compare_gains(scenarios, by_reason, largest[name], name)}"
        text += " Confirm it on the shop floor."
    elif IDEAL_CYCLE in changes:
        text += " Watch the process and compare it with how the ideal time was set."
    else:
        text += " Review the types of defect found."
    return text


def _compare_gains(scenarios, by_reason, reason: DowntimeReason, name: str) -> str:
    """Keep the gain from all downtime apart from the gain from one recorded reason."""
    [everything] = [
        item for item in scenarios if item.stations == [name] and item.change == NO_DOWNTIME
    ]
    [one] = [item for item in by_reason if item.stations == [name]]
    total, part = f"{everything.removed_min:,.0f} min", f"{one.removed_min:,.0f} min"
    names = " or ".join(reason.names)
    gain = f"Theoretical line gain: {everything.gain_text.lower()}"
    if is_tied(one.removed_min, everything.removed_min):
        return f"{gain} if all {total} were eliminated. All of it was recorded as {names}."
    if is_tied(one.line_capacity, everything.line_capacity):
        return (
            f"{gain}, whether all {total} or only its largest recorded reason, {names} ({part}), "
            f"were eliminated. {' and '.join(one.limited_by)} would limit the line."
        )
    return (
        f"{gain} if all {total} were eliminated, but {one.gain_text.lower()} if only its largest "
        f"recorded reason, {names} ({part}), were eliminated."
    )


def _recommendations(station, scenarios, by_reason, largest, name) -> list[Recommendation]:
    """Checks for one bottleneck, starting with the largest theoretical gain."""
    options = [
        item
        for item in scenarios
        if item.stations == [name]
        and not is_tied(item.station_capacity, station["capacity_per_hour"])
    ]
    options.sort(key=lambda item: item.station_capacity, reverse=True)
    return [_recommend(station, item, by_reason, largest.get(name), name) for item in options]


def _recommend(station, option: Scenario, by_reason, reason, name: str) -> Recommendation:
    def gain(text: str) -> str:
        # Only a tie gives no gain: another station is just as slow.
        return text if option.line_gain else "None unless every tied station improves"

    if option.change == NO_DOWNTIME:
        [one] = [item for item in by_reason if item.stations == [name]]
        names = " or ".join(f'"{text}"' for text in reason.names)
        return Recommendation(
            name,
            f"Start with stops recorded as {names}. Check the maintenance log, and watch the "
            "next one to find out what really happens.",
            f"{option.removed_min:,.0f} min of downtime, of which {one.removed_min:,.0f} min were "
            f"recorded as {names}",
            gain(
                f"{option.gain_text} without any downtime, {one.gain_text.lower()} without the "
                "stops recorded this way"
            ),
        )
    if option.change == IDEAL_CYCLE:
        return Recommendation(
            name,
            "Time several cycles, note where the time goes, and check how the ideal time was set.",
            f"{station['actual_cycle_sec']:.1f} s per unit, with an ideal of "
            f"{station['ideal_cycle_sec']:.1f} s",
            gain(f"{option.gain_text} at the ideal cycle time"),
        )
    return Recommendation(
        name,
        "Sort the scrapped units by type of defect, and look at the most frequent type first.",
        f"{station['scrapped']:,.0f} units scrapped",
        gain(f"{option.gain_text} without any scrap"),
    )


# --- Cards -------------------------------------------------------------------


def _summary(found: dict) -> list[Card]:
    capacity = Card(
        "Estimated effective capacity",
        f"{found['capacity_per_hour']:.1f}",
        "The most the bottleneck could make if it never had to wait. This is an estimate, "
        "not what was actually produced.",
        unit="good units per planned hour",
        short="Estimate, if it never had to wait",
    )
    if found["status"] == "single_station":
        name = found["lowest_capacity_stations"][0]
        capacity.description = f"What {name} could make if it never had to wait. An estimate."
        text = "There is only one station, so there is nothing to compare it with."
        return [Card("Likely bottleneck", "None named", text, short="Only one station"), capacity]
    if found["status"] == "all_tied":
        capacity.description = "What every station could make if it never had to wait. An estimate."
        text = "Every station has the same estimated capacity."
        short = "All capacities are equal"
        return [Card("Likely bottleneck", "No single bottleneck", text, short=short), capacity]

    names = found["lowest_capacity_stations"]
    if len(names) == 1:
        label = "Likely bottleneck"
        text = "The station with the lowest estimated capacity, so it limits the whole line."
    else:
        label = "Likely bottlenecks (tied)"
        text = (
            "These stations share the lowest estimated capacity. Improving only one of them would "
            f"leave the line limited by the other{'' if len(names) == 2 else 's'}."
        )
        capacity.description = (
            "The most each tied bottleneck could make if it never had to wait. This is an "
            "estimate, not what was actually produced."
        )

    following = found["next_stations"]
    next_capacity = found["capacity_per_hour"] + found["gap_per_hour"]
    return [
        Card(
            label,
            " and ".join(names),
            text,
            highlight=True,
            short="Lowest estimated capacity" if len(names) == 1 else "Equal lowest estimated capacity",
        ),
        capacity,
        Card(
            "Next constraint" if len(following) == 1 else "Next constraints (tied)",
            " and ".join(following),
            f"Would limit the line next, at an estimated {next_capacity:.1f} good units per planned "
            f"hour. That is {found['gap_per_hour']:.1f} more than the bottleneck.",
            short=f"{next_capacity:.1f} per hour, {found['gap_per_hour']:.1f} above the bottleneck",
        ),
    ]


def _actual_production(
    stations: pd.DataFrame, sequence: list[str] | None, withheld: bool
) -> Section:
    """What was really made, as opposed to what could have been made."""
    final = sequence[-1] if sequence else None
    if final in stations.index:
        row = stations.loc[final]
        good = row["units"] - row["scrapped"]
        finished = Card(
            "Finished good units",
            f"{good:,.0f}",
            f"Good units that left {final}, the last station on the line.",
            unit="units",
            short=f"Left {final}, the last station",
        )
        about_rate = f"Finished good units divided by {final}'s planned hours."
        if not withheld:  # otherwise there is no capacity on the page to compare with
            about_rate += " Compare it with the estimated effective capacity, which uses the same unit."
        rate = Card(
            "Actual output rate",
            f"{good / (row['planned_min'] / 60):.1f}",
            about_rate,
            unit="good units per planned hour",
            short="Measured: what was really produced",
        )
    else:
        if final is None:
            reason = "The last station is unknown, because no production sequence is configured."
        else:
            reason = f"The data has no rows for {final}, the last station in the production sequence."
        short = "Last station unknown" if final is None else f"No data for {final}"
        finished = Card("Finished good units", NOT_AVAILABLE, reason, short=short)
        rate = Card("Actual output rate", NOT_AVAILABLE, reason, short=short)

    return Section(
        "Actual production",
        "Counted from the production records.",
        [
            finished,
            rate,
            Card(
                "Scrapped units",
                f"{stations['scrapped'].sum():,.0f}",
                "Units rejected at any station in the data, added together.",
                unit="units",
                short="All stations added together",
            ),
        ],
    )


def _downtime(stations: pd.DataFrame) -> Section:
    down = stations["downtime_min"].sum()
    planned = stations["planned_min"].sum()
    return Section(
        "Downtime",
        "Time stations were stopped during planned production.",
        [
            Card(
                "Cumulative station downtime",
                f"{down:,.0f}",
                "Every station's stopped time added together. If two stations stop for the same "
                "10 minutes, this counts 20. It is not how long the line was stopped.",
                unit="station-minutes",
                short="Stops added up; overlaps count twice",
            ),
            Card(
                "Share of planned station time",
                f"{down / planned:.1%}",
                "Cumulative station downtime divided by all stations' planned time.",
                short="Station downtime / planned time",
            ),
            Card(
                "Production-line downtime",
                "Not recorded",
                "How long the whole line was stopped. The data says how long each station stopped, "
                "but not when, so this cannot be calculated.",
                short="Stop times are not in the data",
            ),
        ],
    )


def _station_health(stations: pd.DataFrame, name: str) -> Section:
    row = stations.loc[name]
    over_ideal = row["actual_cycle_sec"] / row["ideal_cycle_sec"] - 1
    if abs(over_ideal) < 0.0005:
        pace = "This matches the ideal"
    else:
        pace = f"This is {abs(over_ideal):.1%} {'longer' if over_ideal > 0 else 'shorter'} than the ideal"
    return Section(
        f"Bottleneck health: {name}",
        "The first three determine its estimated capacity.",
        [
            Card(
                "Cycle time",
                f"{row['actual_cycle_sec']:.1f}",
                f"Average time to process one unit. {pace} of {row['ideal_cycle_sec']:.1f} seconds.",
                unit="seconds per unit",
                short=f"Ideal: {row['ideal_cycle_sec']:.1f}",
            ),
            Card(
                "Availability",
                f"{row['availability']:.1%}",
                "Share of planned time the station was able to run.",
                short=f"{row['downtime_min']:,.0f} min down",
            ),
            Card(
                "Quality",
                f"{row['quality']:.1%}",
                "Share of its units that were good.",
                short=f"{row['scrapped']:,.0f} scrapped",
            ),
            Card(
                "OEE",
                f"{row['oee']:.1%}",
                "Overall equipment effectiveness: availability x performance (output compared with "
                "the ideal pace) x quality. Waiting lowers it, so it does not decide the bottleneck.",
                short=f"Performance: {row['performance']:.1%}",
            ),
        ],
    )
