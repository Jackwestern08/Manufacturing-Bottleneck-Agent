"""The five tools an AI model may ask for, and the gatekeeper that runs them.

A model never runs code. It sends a tool name and arguments as data, and
run_tool decides whether to act. Only names in the TOOLS table can run.

Every tool is read-only and returns plain Python values (text, numbers, lists
and dictionaries), because those can be sent to any AI provider later.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass
from types import MappingProxyType

import pandas as pd

from bottleneck_agent import bottleneck, comparisons, completeness, metrics

DOWNTIME_NOTE = (
    "These are the reasons recorded in the log, one per shift. "
    "They are not confirmed root causes."
)


class ToolError(ValueError):
    """A bad request, with a message that helps the model correct it."""


def plain(value):
    """Convert a pandas number to a plain one; undefined (NaN) becomes None."""
    number = float(value)
    if math.isnan(number):
        return None
    return int(number) if number.is_integer() else number


# --- The five tools ---------------------------------------------------------


def get_station_metrics(data: pd.DataFrame, sequence: list[str] | None = None) -> dict:
    values = comparisons.station_values(data)
    result = {
        "stations": [
            {"station": name, **{column: plain(value) for column, value in row.items()}}
            for name, row in values.iterrows()
        ],
    }
    # Without the whole line, "the lowest station" could be one that is not here.
    if completeness.missing_stations(sequence, data["station"]):
        return result

    rankings = comparisons.rank_all_metrics(values)
    if completeness.withheld_result(data, sequence):
        rankings = [item for item in rankings if item["metric"] != "capacity_per_hour"]
    result["rankings"] = rankings
    result["closest_to_furthest_from_ideal_cycle"] = comparisons.rank_by_ideal_gap(values)
    return result


def find_bottleneck(data: pd.DataFrame, sequence: list[str] | None = None) -> dict:
    """Report the ranking. "status" says how the result should be read."""
    withheld = completeness.withheld_result(data, sequence)
    if withheld:
        # Not a tool failure: "we cannot tell" is a real and useful answer.
        return withheld
    result = bottleneck.find_bottleneck(metrics.summarize_by_station(data))

    if len(result.ranking) == 1:
        status = "single_station"
    elif not result.next_stations:
        status = "all_tied"
    elif len(result.bottlenecks) > 1:
        status = "tied"
    else:
        status = "found"

    return {
        "status": status,
        "lowest_capacity_stations": result.bottlenecks,
        "capacity_per_hour": plain(result.capacity_per_hour),
        "next_stations": result.next_stations,
        "gap_per_hour": None if result.gap_per_hour is None else plain(result.gap_per_hour),
        "ranking": [
            {
                "rank": plain(row["rank"]),
                "station": name,
                "capacity_per_hour": plain(row["capacity_per_hour"]),
            }
            for name, row in result.ranking.iterrows()
        ],
    }


def get_downtime(data: pd.DataFrame, station: str) -> dict:
    rows = data[data["station"] == station]
    stopped = rows[rows["downtime_minutes"] > 0]
    by_reason = (
        stopped.groupby("downtime_reason")["downtime_minutes"]
        .agg(["sum", "count"])
        .sort_values("sum", ascending=False, kind="stable")
    )
    total = rows["downtime_minutes"].sum()
    return {
        "station": station,
        "downtime_min": plain(total),
        "share_of_planned_time": plain(metrics.divide(total, rows["planned_minutes"].sum())),
        "recorded_reasons": [
            {"reason": reason, "minutes": plain(row["sum"]), "shifts": plain(row["count"])}
            for reason, row in by_reason.iterrows()
        ],
        "note": DOWNTIME_NOTE,
    }


def get_cycle_times(data: pd.DataFrame, station: str) -> dict:
    return _overall_and_by_shift(
        data, station, ["ideal_cycle_sec", "actual_cycle_sec", comparisons.OVER_IDEAL]
    )


def get_quality(data: pd.DataFrame, station: str) -> dict:
    return _overall_and_by_shift(data, station, ["units", "scrapped", "quality"])


def _overall_and_by_shift(data: pd.DataFrame, station: str, columns: list[str]) -> dict:
    """Reuse the station summary for all rows, then again for each shift."""

    def pick(rows):
        summary = comparisons.station_values(rows).loc[station]
        return {column: plain(summary[column]) for column in columns}

    rows = data[data["station"] == station]
    return {
        "station": station,
        **pick(rows),
        "by_shift": [
            {"shift": shift, **pick(group)} for shift, group in rows.groupby("shift", sort=False)
        ],
    }


# --- The gatekeeper ---------------------------------------------------------


@dataclass(frozen=True)
class Tool:
    description: str  # the model reads this to decide when to use the tool
    function: Callable[..., dict]
    needs_station: bool = False
    uses_sequence: bool = False  # supplied by the app, never by the model


# The approved list. MappingProxyType makes it read-only while the app runs.
TOOLS = MappingProxyType(
    {
        "get_station_metrics": Tool(
            "All metrics for every station, and the ranking of stations for each metric.",
            get_station_metrics,
            uses_sequence=True,
        ),
        "find_bottleneck": Tool(
            "Rank stations by effective capacity and report the lowest, including ties.",
            find_bottleneck,
            uses_sequence=True,
        ),
        "get_downtime": Tool(
            "One station's downtime by recorded reason. Reasons are not confirmed root causes.",
            get_downtime,
            needs_station=True,
        ),
        "get_cycle_times": Tool(
            "One station's ideal and actual cycle times and the percentage over ideal, by shift too.",
            get_cycle_times,
            needs_station=True,
        ),
        "get_quality": Tool(
            "One station's scrap and quality, overall and by shift.",
            get_quality,
            needs_station=True,
        ),
    }
)


def describe_tools() -> list[dict]:
    """The menu shown to the model."""
    return [
        {
            "name": name,
            "description": tool.description,
            "arguments": ["station"] if tool.needs_station else [],
        }
        for name, tool in TOOLS.items()
    ]


def run_tool(
    data: pd.DataFrame, name: str, arguments: dict, sequence: list[str] | None = None
) -> dict:
    """Run one approved tool. Always returns a result or an error, never crashes.

    Success: {"ok": True, "result": {...}}    Failure: {"ok": False, "error": "..."}
    """
    try:
        tool = _check_request(data, name, arguments)
        extra = {"sequence": sequence} if tool.uses_sequence else {}
        return {"ok": True, "result": tool.function(data, **arguments, **extra)}
    except ToolError as error:
        return {"ok": False, "error": str(error)}
    except Exception as error:  # a bug in a tool should not end the investigation
        return {"ok": False, "error": f"{name} failed unexpectedly ({type(error).__name__})."}


def _check_request(data: pd.DataFrame, name: str, arguments: dict) -> Tool:
    if not isinstance(name, str) or name not in TOOLS:
        raise ToolError(f"Unknown tool {name!r}. Available tools: {', '.join(TOOLS)}.")

    tool = TOOLS[name]
    expected = {"station"} if tool.needs_station else set()
    if not isinstance(arguments, dict) or set(arguments) != expected:
        wanted = "exactly one argument, station" if tool.needs_station else "no arguments"
        raise ToolError(f"{name} takes {wanted}.")

    if tool.needs_station:
        stations = list(data["station"].unique())
        if arguments["station"] not in stations:
            raise ToolError(
                f"Unknown station {arguments['station']!r}. Stations: {', '.join(stations)}."
            )
    return tool
