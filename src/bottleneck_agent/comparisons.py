"""Compare stations with each other, and check comparisons made by an AI.

Python also writes the sentences. An AI's own wording is never shown as
verified, because a sentence can be wrong even when its numbers are right.
"""

import math
from dataclasses import dataclass

import pandas as pd

from bottleneck_agent import metrics
from bottleneck_agent.bottleneck import is_tied
from bottleneck_agent.completeness import missing_stations
from bottleneck_agent.sequence import sequence_for

OVER_IDEAL = "cycle_over_ideal_pct"

# Each metric's name in a sentence, and how to write its value.
METRICS = {
    "planned_min": ("planned time", "{:.10g} min"),
    "downtime_min": ("downtime", "{:.10g} min"),
    "units": ("number of units produced", "{:.10g}"),
    "scrapped": ("number of units scrapped", "{:.10g}"),
    "ideal_cycle_sec": ("ideal cycle time", "{:.2f} s"),
    "actual_cycle_sec": ("actual cycle time", "{:.2f} s"),
    "availability": ("availability", "{:.2%}"),
    "performance": ("performance", "{:.2%}"),
    "quality": ("quality", "{:.2%}"),
    "oee": ("OEE", "{:.2%}"),
    "capacity_per_hour": ("effective capacity", "{:.2f} good units/hr"),
    OVER_IDEAL: ("cycle time relative to ideal", "{:+.2f}%"),
}

PAIRS = {"higher_than": "a higher", "lower_than": "a lower", "equal_to": "the same"}
EXTREMES = {
    "highest": ("the highest", False),
    "lowest": ("the lowest", False),
    "highest_downstream_of": ("the highest", True),
    "lowest_downstream_of": ("the lowest", True),
}
IDEAL_GAPS = {"closest_to_ideal": "closest to", "furthest_from_ideal": "furthest from"}
RELATIONS = [*PAIRS, *EXTREMES, *IDEAL_GAPS]


def station_values(data: pd.DataFrame) -> pd.DataFrame:
    """All station metrics, plus the percentage above (+) or below (-) ideal cycle time."""
    values = metrics.summarize_by_station(data)
    ratio = metrics.divide(values["actual_cycle_sec"], values["ideal_cycle_sec"])
    values[OVER_IDEAL] = (ratio - 1) * 100
    return values


def _in_order(column: pd.Series) -> list[str]:
    """Station names from lowest to highest, with ties joined together."""
    groups = []
    for name, value in column.dropna().sort_values(kind="stable").items():
        if groups and is_tied(value, groups[-1][0]):
            groups[-1][1].append(name)
        else:
            groups.append((value, [name]))
    return [
        names[0] if len(names) == 1 else f"{' and '.join(names)} (tied)" for _, names in groups
    ]


def rank_all_metrics(values: pd.DataFrame) -> list[dict]:
    """Rank the stations for every metric, so an AI can look the order up."""
    rankings = []
    for metric in METRICS:
        entry = {"metric": metric, "lowest_to_highest": _in_order(values[metric])}
        undefined = list(values.index[values[metric].isna()])
        if undefined:
            entry["cannot_be_compared"] = undefined
        rankings.append(entry)
    return rankings


def rank_by_ideal_gap(values: pd.DataFrame) -> list[str]:
    """Stations from closest to furthest from ideal, in either direction."""
    return _in_order(values[OVER_IDEAL].abs())


@dataclass
class Finding:
    """The result of checking one comparison."""

    status: str  # "ok", "wrong" or "cannot verify"
    claim: str  # what was claimed, in Python's words
    fact: str  # what the data shows, or why it cannot be checked


def check_comparison(
    data: pd.DataFrame,
    sequence: list[str] | None,
    station: str,
    metric: str,
    relation: str,
    other: str = "",
) -> Finding:
    """Decide whether a comparison is true, using unrounded values."""
    if relation not in RELATIONS:
        raise ValueError(f"Unknown relation: {relation}")
    if relation in IDEAL_GAPS:
        metric, other = OVER_IDEAL, ""  # these relations are always about cycle time

    claim = _claim_sentence(station, metric, relation, other)
    values = station_values(data)
    needs_other = relation in PAIRS or relation.endswith("downstream_of")

    if metric not in METRICS:
        return Finding("wrong", claim, "There is no such metric.")
    for name in [station, *([other] if needs_other else [])]:
        if name not in values.index:
            return Finding("wrong", claim, f"There is no station called '{name}'.")

    if relation in PAIRS:
        return _check_pair(values[metric], claim, station, metric, relation, other)

    group = list(values.index)
    where = ""
    if relation.endswith("downstream_of"):
        known = sequence_for(sequence, values.index)
        if known is None:
            return Finding("cannot verify", claim, "The production sequence is unknown.")
        missing = missing_stations(sequence, values.index)
        if missing:
            return Finding("cannot verify", claim, f"There is no data for: {', '.join(missing)}.")
        group = [name for name in known[known.index(other) + 1 :] if name in values.index]
        where = f" downstream of {other}"
        if station not in group:
            return Finding("wrong", claim, f"{station} is not downstream of {other}.")
    return _check_extreme(values.loc[group, metric], claim, station, metric, relation, where)


def _check_pair(column, claim, station, metric, relation, other) -> Finding:
    if station == other:
        return Finding("cannot verify", claim, "A station cannot be compared with itself.")
    first, second = column[station], column[other]
    undefined = _undefined(column[[station, other]])
    if undefined:
        return Finding("cannot verify", claim, undefined)

    if is_tied(first, second):
        truth = "equal_to"
    else:
        truth = "higher_than" if first > second else "lower_than"
    fact = (
        f"{_claim_sentence(station, metric, truth, other)} "
        f"({show(metric, first)} against {show(metric, second)})."
    )
    return Finding("ok" if truth == relation else "wrong", claim, fact)


def _check_extreme(column, claim, station, metric, relation, where) -> Finding:
    if len(column) < 2:
        return Finding("cannot verify", claim, "There is only one station to compare.")
    undefined = _undefined(column)
    if undefined:
        return Finding("cannot verify", claim, undefined)

    scores = column.abs() if relation in IDEAL_GAPS else column
    lowest = relation.startswith("lowest") or relation == "closest_to_ideal"
    best = scores.min() if lowest else scores.max()
    winners = [name for name, score in scores.items() if is_tied(score, best)]

    if len(winners) == 1:
        verb, names = "is" if relation in IDEAL_GAPS else "has", winners[0]
    else:
        verb, names = "are tied:" if relation in IDEAL_GAPS else "are tied for", " and ".join(winners)
    fact = f"{names} {verb} {_extreme_words(metric, relation)}{where} ({show(metric, column[winners[0]])})."
    if winners == [station]:
        return Finding("ok", claim, fact)
    if station not in winners:
        fact += f" {station}: {show(metric, column[station])}."
    return Finding("wrong", claim, fact)


def _undefined(column: pd.Series) -> str:
    names = list(column.index[column.isna()])
    return f"This metric cannot be calculated for: {', '.join(names)}." if names else ""


def _extreme_words(metric: str, relation: str) -> str:
    if relation in IDEAL_GAPS:
        return f"{IDEAL_GAPS[relation]} the ideal cycle time"
    return f"{EXTREMES[relation][0]} {_metric_words(metric)}"


def _claim_sentence(station: str, metric: str, relation: str, other: str) -> str:
    if relation in PAIRS:
        joiner = "as" if relation == "equal_to" else "than"
        return f"{station} has {PAIRS[relation]} {_metric_words(metric)} {joiner} {other}"
    verb = "is" if relation in IDEAL_GAPS else "has"
    where = f" downstream of {other}" if relation.endswith("downstream_of") else ""
    return f"{station} {verb} {_extreme_words(metric, relation)}{where}"


def _metric_words(metric: str) -> str:
    return METRICS[metric][0] if metric in METRICS else metric


def show(metric: str, value: float) -> str:
    if math.isnan(value):
        return "n/a"
    return METRICS[metric][1].format(value)
