"""Decide whether the data is complete enough to rank the line, and if not, say why.

Every sentence here is written by Python from the data. When a ranking is
withheld, this is the only conclusion the app shows: no AI is involved.

Lost production time and unknown capacity are different things. A station that
was down all day has certainly lost time, but that says nothing about how much
it can make while it is running.
"""

import pandas as pd

from bottleneck_agent.bottleneck import stations_without_capacity
from bottleneck_agent.metrics import summarize_by_station


def missing_stations(sequence: list[str] | None, stations) -> list[str]:
    """Stations that are in the production sequence but have no data."""
    present = set(stations)
    return [name for name in sequence or [] if name not in present]


def matches_no_station(sequence: list[str] | None, stations) -> bool:
    """True if a sequence is configured but shares no station name with the data."""
    return sequence is not None and not set(sequence) & set(stations)


def extra_stations(sequence: list[str] | None, stations) -> list[str]:
    """Stations that have data but are not in the production sequence."""
    if sequence is None:
        return []
    return [str(name) for name in pd.unique(pd.Series(list(stations))) if name not in sequence]


def sequence_warnings(data: pd.DataFrame, sequence: list[str] | None) -> list[str]:
    """Differences between the data and the configured line, for the user."""
    if sequence is None:
        return [
            "Warning: no production sequence is configured, so the app cannot check "
            "whether any station is missing from the data."
        ]
    if matches_no_station(sequence, data["station"]):
        return ["Warning: no station in the data matches the configured production sequence."]
    warnings = []
    missing = missing_stations(sequence, data["station"])
    if missing:
        warnings.append(f"Warning: the data has no rows for {', '.join(missing)}.")
    extra = extra_stations(sequence, data["station"])
    if extra:
        warnings.append(
            f"Warning: not in the configured production sequence: {', '.join(extra)}. "
            "Check for a misspelled name or a different line."
        )
    return warnings


def withheld_result(data: pd.DataFrame, sequence: list[str] | None = None) -> dict | None:
    """Explain why the ranking must be withheld, or return None if it can be made.

    This is the single place that makes the decision, so every report and tool
    gives the same answer.
    """
    missing = missing_stations(sequence, data["station"])
    summary = summarize_by_station(data)
    unknown = stations_without_capacity(summary)
    if not missing and not unknown:
        return None

    reasons = []
    facts = []
    steps = []
    if matches_no_station(sequence, data["station"]):
        reasons += [
            f"No station in the data ({', '.join(data['station'].unique())}) matches the "
            f"configured production sequence ({', '.join(sequence)}).",
            "The data may belong to a different production line, or use different station names.",
            "Without a matching sequence, the app cannot tell whether every station is present.",
        ]
        facts.append(
            "Each station's own metrics are still valid. They do not show which station "
            "limits the line."
        )
        steps += [
            "If this is a different line, put its stations in config/production_sequence.json, "
            "in production order.",
            "If it is the same line, make the station names in the data match that file exactly, "
            "including capital letters.",
        ]
    elif missing:
        names = ", ".join(missing)
        reasons.append(f"The data has no rows for {names}, which the production sequence includes.")
        facts.append(f"No data for {names}: both downtime and capacity are unknown.")
        steps.append(f"Add shift records for {names}.")
        if extra_stations(sequence, data["station"]):
            steps.append(
                "Check for misspelled station names. If this is a different line, update "
                "config/production_sequence.json."
            )
    if unknown:
        names = ", ".join(unknown)
        reasons.append(f"Capacity cannot be calculated for {names}, because no units were made.")
        facts += [_describe_no_production(data, summary, name) for name in unknown]
        steps.append(f"Add at least one shift with production for: {names}.")
    reasons.append("Any station without a known capacity could be the real bottleneck.")
    steps.append("Run the analysis again before choosing a station to improve.")

    return {
        "status": "withheld",
        "reason": "\n".join(reasons),
        "what_the_data_shows": facts,
        "next_steps": steps,
    }


def _describe_no_production(data: pd.DataFrame, summary: pd.DataFrame, station: str) -> str:
    """Keep the time that was lost apart from the capacity that is unknown."""
    planned = summary.loc[station, "planned_min"]
    down = summary.loc[station, "downtime_min"]
    unknown = "Its capacity is unknown, not zero."

    if down == 0:
        return (
            f"{station} had {planned:g} planned minutes and no recorded downtime, but made "
            f"0 units. The data does not say why. {unknown}"
        )

    rows = data[(data["station"] == station) & (data["downtime_minutes"] > 0)]
    recorded = ", ".join(str(reason) for reason in rows["downtime_reason"].unique())
    text = f"{station} was down for {down:g} of {planned:g} planned minutes (recorded: {recorded})."
    if down < planned:
        return (
            f"{text} It also made 0 units in the other {planned - down:g} minutes, and the data "
            f"does not say why. {unknown}"
        )
    return (
        f"{text} This is lost production time. It does not show what {station} can make while "
        f"running. {unknown}"
    )


def format_withheld(result: dict) -> str:
    """Turn a withheld result into the text used by every report."""
    lines = ["Bottleneck ranking withheld. No station is identified as the bottleneck."]
    for title, items in [
        ("Why:", result["reason"].split("\n")),
        ("What the data does show:", result["what_the_data_shows"]),
        ("Next steps:", result["next_steps"]),
    ]:
        lines += ["", title, *(f"- {item}" for item in items)]
    return "\n".join(lines)
