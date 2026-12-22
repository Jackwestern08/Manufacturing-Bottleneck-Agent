"""Decide what the dashboard shows. This file knows nothing about Streamlit.

Keeping the decisions here and the drawing in app.py means they can be tested
without opening a browser. Every number comes from the existing modules.
"""

import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from bottleneck_agent.completeness import sequence_warnings
from bottleneck_agent.data_loader import load_production_data
from bottleneck_agent.metrics import summarize_by_station
from bottleneck_agent.tools import find_bottleneck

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


@dataclass
class Card:
    label: str
    value: str
    description: str  # always visible, so nobody has to know the terms already
    unit: str = ""
    highlight: bool = False


@dataclass
class Section:
    title: str
    subtitle: str
    cards: list[Card]


@dataclass
class Dashboard:
    status: str  # "found", "tied", "all_tied", "single_station" or "withheld"
    summary: list[Card]  # empty if the ranking is withheld
    sections: list[Section]
    warnings: list[str] = field(default_factory=list)
    withheld: dict | None = None  # Python's reasons and next steps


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

    sections = [_actual_production(stations, sequence, bool(withheld)), _downtime(stations)]
    if found["status"] in ("found", "tied"):
        sections += [_station_health(stations, name) for name in found["lowest_capacity_stations"]]
    return Dashboard(
        status=found["status"],
        summary=[] if withheld else _summary(found),
        sections=sections,
        warnings=sequence_warnings(data, sequence),
        withheld=withheld,
    )


def _summary(found: dict) -> list[Card]:
    capacity = Card(
        "Estimated effective capacity",
        f"{found['capacity_per_hour']:.1f}",
        "The most the bottleneck could make if it never had to wait. This is an estimate, "
        "not what was actually produced.",
        unit="good units per planned hour",
    )
    if found["status"] == "single_station":
        name = found["lowest_capacity_stations"][0]
        capacity.description = f"What {name} could make if it never had to wait. An estimate."
        text = "There is only one station, so there is nothing to compare it with."
        return [Card("Likely bottleneck", "None named", text), capacity]
    if found["status"] == "all_tied":
        capacity.description = "What every station could make if it never had to wait. An estimate."
        text = "Every station has the same estimated capacity."
        return [Card("Likely bottleneck", "No single bottleneck", text), capacity]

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
        Card(label, " and ".join(names), text, highlight=True),
        capacity,
        Card(
            "Next constraint" if len(following) == 1 else "Next constraints (tied)",
            " and ".join(following),
            f"Would limit the line next, at an estimated {next_capacity:.1f} good units per planned "
            f"hour. That is {found['gap_per_hour']:.1f} more than the bottleneck.",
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
        )
        about_rate = f"Finished good units divided by {final}'s planned hours."
        if not withheld:  # otherwise there is no capacity on the page to compare with
            about_rate += " Compare it with the estimated effective capacity, which uses the same unit."
        rate = Card(
            "Actual output rate",
            f"{good / (row['planned_min'] / 60):.1f}",
            about_rate,
            unit="good units per planned hour",
        )
    else:
        if final is None:
            reason = "The last station is unknown, because no production sequence is configured."
        else:
            reason = f"The data has no rows for {final}, the last station in the production sequence."
        finished = Card("Finished good units", NOT_AVAILABLE, reason)
        rate = Card("Actual output rate", NOT_AVAILABLE, reason)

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
            ),
            Card(
                "Share of planned station time",
                f"{down / planned:.1%}",
                "Cumulative station downtime divided by all stations' planned time.",
            ),
            Card(
                "Production-line downtime",
                "Not recorded",
                "How long the whole line was stopped. The data says how long each station stopped, "
                "but not when, so this cannot be calculated.",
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
            ),
            Card(
                "Availability",
                f"{row['availability']:.1%}",
                "Share of planned time the station was able to run.",
            ),
            Card("Quality", f"{row['quality']:.1%}", "Share of its units that were good."),
            Card(
                "OEE",
                f"{row['oee']:.1%}",
                "Overall equipment effectiveness: availability x performance (output compared with "
                "the ideal pace) x quality. Waiting lowers it, so it does not decide the bottleneck.",
            ),
        ],
    )
