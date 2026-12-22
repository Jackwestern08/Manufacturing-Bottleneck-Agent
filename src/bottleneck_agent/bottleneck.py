"""Rank stations by effective capacity and explain the likely bottleneck.

This file makes decisions from the numbers calculated in metrics.py. It never
mentions a specific station by name: names always come from the data.

All comparisons use unrounded numbers. Rounding happens only in the text.
"""

import math
from dataclasses import dataclass

import pandas as pd

# Computers store decimals with tiny errors (0.1 + 0.2 gives
# 0.30000000000000004). Capacities within one part in a billion count as tied.
TIE_TOLERANCE = 1e-9


class InsufficientDataError(ValueError):
    """Raised when the stations cannot be compared fairly."""


@dataclass
class BottleneckResult:
    """The answer, kept as data so that a report, a test or an AI can use it."""

    ranking: pd.DataFrame  # every station, lowest capacity first
    bottlenecks: list[str]  # usually one station; more if they are tied
    capacity_per_hour: float
    next_stations: list[str]  # next lowest capacity; empty if there is none
    gap_per_hour: float | None  # None if there is no higher station
    lowest_oee_stations: list[str]


def is_tied(first: float, second: float) -> bool:
    return math.isclose(first, second, rel_tol=TIE_TOLERANCE)


def stations_without_capacity(summary: pd.DataFrame) -> list[str]:
    return [
        name for name, value in summary["capacity_per_hour"].items() if not math.isfinite(value)
    ]


def rank_stations(summary: pd.DataFrame) -> pd.DataFrame:
    """Sort stations by capacity, lowest first, and add a rank column.

    Tied stations share a rank, as in sport: 1, 1, 3.
    """
    if summary.empty:
        raise InsufficientDataError("There are no stations to rank.")

    unusable = stations_without_capacity(summary)
    if unusable:
        raise InsufficientDataError(
            f"Capacity could not be calculated for: {', '.join(unusable)}.\n"
            "A station needs at least one shift with production to estimate its capacity.\n"
            "Any station left out could be the real bottleneck, so none are ranked."
        )

    ranking = summary.sort_values("capacity_per_hour")

    ranks = []
    group_capacity = None  # capacity of the first station in the current tie group
    for position, capacity in enumerate(ranking["capacity_per_hour"], start=1):
        if group_capacity is not None and is_tied(capacity, group_capacity):
            ranks.append(ranks[-1])
        else:
            ranks.append(position)
            group_capacity = capacity

    ranking.insert(0, "rank", ranks)

    # Go back to the original order, then sort by rank. A "stable" sort keeps
    # tied stations in that original order, so tiny errors cannot shuffle them.
    return ranking.loc[summary.index].sort_values("rank", kind="stable")


def find_bottleneck(summary: pd.DataFrame) -> BottleneckResult:
    """Pick the station (or tied stations) with the lowest capacity."""
    ranking = rank_stations(summary)
    lowest = ranking[ranking["rank"] == 1]
    others = ranking[ranking["rank"] > 1]
    capacity = float(lowest["capacity_per_hour"].iloc[0])

    next_stations = []
    gap = None
    if not others.empty:
        next_group = others[others["rank"] == others["rank"].min()]
        next_stations = list(next_group.index)
        gap = float(next_group["capacity_per_hour"].iloc[0]) - capacity

    lowest_oee = ranking["oee"].min()
    return BottleneckResult(
        ranking=ranking,
        bottlenecks=list(lowest.index),
        capacity_per_hour=capacity,
        next_stations=next_stations,
        gap_per_hour=gap,
        lowest_oee_stations=[
            name for name, value in ranking["oee"].items() if is_tied(value, lowest_oee)
        ],
    )


def explain_bottleneck(result: BottleneckResult) -> str:
    """Describe the result in plain English, using only calculated numbers."""
    sections = [
        _describe_selection(result),
        _describe_evidence(result),
        _describe_oee(result),
        "What this does not show: these numbers say where the line is limited, not why.\n"
        "Finding a root cause needs more evidence, such as downtime logs or observation.\n"
        "The result is also an average, so the bottleneck may differ between shifts.",
    ]
    return "\n\n".join(section for section in sections if section)


# The leading underscore marks a helper meant for use only inside this file.


def _describe_selection(result: BottleneckResult) -> str:
    names = " and ".join(result.bottlenecks)
    capacity = f"{result.capacity_per_hour:.2f} good units/hr"

    if len(result.ranking) == 1:
        return f"Only one station in the data: {names} ({capacity}). There is nothing to compare."
    if not result.next_stations:
        return f"No single bottleneck: all stations are tied at {capacity}."

    if len(result.bottlenecks) == 1:
        lines = [
            f"Likely bottleneck: {names}",
            f"It has the lowest effective capacity: {capacity}.",
        ]
    else:
        lines = [
            f"Likely bottlenecks (tied): {names}",
            f"They share the lowest effective capacity: {capacity}. "
            "The difference between them is 0.",
        ]

    next_capacity = result.capacity_per_hour + result.gap_per_hour
    line = (
        f"Next lowest: {' and '.join(result.next_stations)} at {next_capacity:.2f}, "
        f"a difference of {result.gap_per_hour:.2f} good units/hr"
    )
    if result.capacity_per_hour > 0:
        line += f" ({result.gap_per_hour / result.capacity_per_hour:.1%} higher)"
    lines.append(line + ".")
    return "\n".join(lines)


def _describe_evidence(result: BottleneckResult) -> str:
    """Compare the three inputs to capacity with every other station.

    That includes other tied bottlenecks: two stations can share the lowest
    capacity for different reasons, so each label must be earned separately.
    """
    if not result.next_stations:  # one station, or all stations tied
        return ""

    lines = ["Evidence (the three inputs to effective capacity):"]
    for name in result.bottlenecks:
        for column, label, extreme, text in [
            ("actual_cycle_sec", "actual cycle time", "longest", "{:.1f}"),
            ("availability", "availability", "lowest", "{:.1%}"),
            ("quality", "quality", "lowest", "{:.1%}"),
        ]:
            values = result.ranking[column]
            others = values.drop(name)
            unit = " s/unit" if column == "actual_cycle_sec" else ""
            lines.append(
                f"- {name} {label}: {text.format(values[name])}{unit} "
                f"(other stations: {text.format(others.min())} to {text.format(others.max())})"
                + _extreme_label(values, name, extreme)
            )
    return "\n".join(lines)


def _extreme_label(values: pd.Series, name: str, extreme: str) -> str:
    """Label a station only if no other station is more extreme."""
    most_extreme = values.max() if extreme == "longest" else values.min()
    holders = [station for station, value in values.items() if is_tied(value, most_extreme)]
    if name not in holders:
        return ""
    if len(holders) == len(values):
        return " <- same at every station"
    if len(holders) == 1:
        return f" <- {extreme}"
    sharing = " and ".join(station for station in holders if station != name)
    return f" <- {extreme} (tied with {sharing})"


def _describe_oee(result: BottleneckResult) -> str:
    if len(result.ranking) == 1:
        return ""

    lines = ["Why not just pick the lowest OEE?"]
    for name in result.lowest_oee_stations:
        station = result.ranking.loc[name]
        sharing = [other for other in result.lowest_oee_stations if other != name]
        tied = f", tied with {' and '.join(sharing)}" if sharing else ""
        line = f"{name} has the lowest OEE ({station['oee']:.1%}{tied})"
        if name in result.bottlenecks:
            line += " and is also a likely bottleneck here, but the two do not always match."
        else:
            line += (
                f", yet it could make {station['capacity_per_hour']:.2f} good units/hr, "
                f"more than the {result.capacity_per_hour:.2f} at the bottleneck."
            )
        lines.append(line)
    lines.append(
        "OEE counts what a station actually made, so it also falls when a station waits\n"
        "for others. Effective capacity estimates what it could make without waiting."
    )
    return "\n".join(lines)
