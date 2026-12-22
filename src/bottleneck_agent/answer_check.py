"""Check a real AI's answer against Python's own calculations.

Checking numbers inside free-form sentences is unreliable: "95.1%" may be
correct for one station and wrong for another. So the AI must fill in a form
instead. Each number comes with its station and metric, and Python looks up
exactly that value. Python's bottleneck is always the one that counts.
"""

import json
import math
import re
from dataclasses import dataclass
from decimal import Decimal

import pandas as pd

from bottleneck_agent import metrics
from bottleneck_agent.tools import find_bottleneck

STATION_METRICS = [
    "planned_min",
    "downtime_min",
    "units",
    "scrapped",
    "ideal_cycle_sec",
    "actual_cycle_sec",
    "availability",
    "performance",
    "quality",
    "oee",
    "capacity_per_hour",
]
REASON_METRIC = "downtime_reason_min"


def _form(properties: dict) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


# The form, written in JSON Schema. The API makes the final answer match it.
ANSWER_SCHEMA = _form(
    {
        "bottleneck_stations": {"type": "array", "items": {"type": "string"}},
        "evidence": {
            "type": "array",
            "items": _form(
                {
                    "station": {"type": "string"},
                    "metric": {"type": "string", "enum": [*STATION_METRICS, REASON_METRIC]},
                    "detail": {
                        "type": "string",
                        "description": "Empty for a station's overall value. The shift name for a "
                        f"by-shift value. The recorded reason for {REASON_METRIC}.",
                    },
                    "value": {"type": "number"},
                    "meaning": {"type": "string", "description": "What it suggests, without numbers."},
                }
            ),
        },
        "suggestions": {"type": "array", "items": {"type": "string"}},
        "limitations": {"type": "string"},
    }
)


@dataclass
class Claim:
    """One number from the AI, and what Python found."""

    label: str
    value: float
    meaning: str
    problem: str | None  # None means it matches


@dataclass
class Review:
    python_result: str
    ai_stations: list[str]
    agrees: bool
    claims: list[Claim]
    suggestions: list[str]
    limitations: str
    loose_numbers: list[str]  # numbers written in sentences, which cannot be checked


class UnreadableAnswer(ValueError):
    """The AI's answer does not follow the form."""


def python_result(data: pd.DataFrame) -> tuple[list[str], str]:
    """Python's own bottleneck stations (empty if none) and a sentence about it."""
    found = find_bottleneck(data)
    if found["status"] == "withheld":
        return [], "No bottleneck named: there is not enough data to rank the stations."
    if found["status"] == "single_station":
        return [], "No bottleneck named: there is only one station."
    if found["status"] == "all_tied":
        return [], "No single bottleneck: all stations are tied."
    stations = found["lowest_capacity_stations"]
    tied = " (tied)" if len(stations) > 1 else ""
    return stations, (
        f"{', '.join(stations)}{tied}, at {found['capacity_per_hour']:.2f} good units/hr"
    )


def true_value(data: pd.DataFrame, station: str, metric: str, detail: str) -> float:
    """Calculate one value directly from the data, without trusting the AI.

    Raises KeyError with an explanation if there is no such value.
    """
    rows = data[data["station"] == station]
    if rows.empty:
        raise KeyError("there is no such station")

    if metric == REASON_METRIC:
        rows = rows[(rows["downtime_reason"] == detail) & (rows["downtime_minutes"] > 0)]
        if rows.empty:
            raise KeyError("this station has no such downtime reason")
        return float(rows["downtime_minutes"].sum())

    if metric not in STATION_METRICS:
        raise KeyError("there is no such metric")
    if detail:
        rows = rows[rows["shift"] == detail]
        if rows.empty:
            raise KeyError("this station has no such shift")
    return float(metrics.summarize_by_station(rows).loc[station, metric])


def is_correct(claimed: float, true: float) -> bool:
    """Accept an exact value, or one correctly rounded to 2 or more digits.

    59.79, 59.8 and 60 are all fair ways to report 59.7949. Reporting 0.951
    as 1 is not, because it hides the difference.
    """
    if math.isclose(claimed, true, rel_tol=1e-9, abs_tol=1e-12):
        return True
    number = Decimal(str(int(claimed) if float(claimed).is_integer() else claimed))
    digits = len(number.as_tuple().digits)
    last_place = 10.0 ** number.as_tuple().exponent  # 59.8 -> 0.1
    return digits >= 2 and abs(claimed - true) <= last_place / 2 * (1 + 1e-9)


def review_answer(data: pd.DataFrame, answer: str) -> Review:
    """Compare every part of the answer that can be checked with Python."""
    try:
        form = json.loads(answer)
        ai_stations = [str(name) for name in form["bottleneck_stations"]]
        claims = [_check_claim(data, item) for item in form["evidence"]]
        suggestions = [str(text) for text in form["suggestions"]]
        limitations = str(form["limitations"])
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise UnreadableAnswer("The AI's answer was not in the required format.") from error

    stations, sentence = python_result(data)
    sentences = [*(claim.meaning for claim in claims), *suggestions, limitations]
    return Review(
        python_result=sentence,
        ai_stations=ai_stations,
        agrees=sorted(ai_stations) == sorted(stations),
        claims=claims,
        suggestions=suggestions,
        limitations=limitations,
        loose_numbers=_loose_numbers(data, sentences),
    )


def _check_claim(data: pd.DataFrame, item: dict) -> Claim:
    station, metric, detail = str(item["station"]), str(item["metric"]), str(item["detail"])
    value = item["value"]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise TypeError("value must be a number")

    problem = None
    try:
        true = true_value(data, station, metric, detail)
        if math.isnan(true):
            problem = "Python cannot calculate this value from the data"
        elif not is_correct(value, true):
            problem = f"Python calculates {true:.4f}".rstrip("0").rstrip(".")
    except KeyError as error:
        problem = error.args[0]

    label = f"{station} {metric}" + (f" [{detail}]" if detail else "")
    return Claim(label, value, str(item["meaning"]), problem)


def _loose_numbers(data: pd.DataFrame, sentences: list[str]) -> list[str]:
    """Find digits in sentences, ignoring those in names such as "Robot 7"."""
    names = {str(name) for column in ["station", "shift", "downtime_reason"] for name in data[column]}
    text = " | ".join(sentences)
    for name in sorted(names - {""}, key=len, reverse=True):
        text = text.replace(name, "")
    return re.findall(r"\d[\d.,]*\d%?|\d%?", text)


def format_review(review: Review) -> str:
    """Python's result comes first, then the AI's answer with its check marks."""
    lines = [f"Python's result (this is the one to use):\n  {review.python_result}", ""]

    named = ", ".join(review.ai_stations) or "none named"
    verdict = "agrees with Python" if review.agrees else "DISAGREES WITH PYTHON - do not use"
    lines += [f"AI's bottleneck: {named} ({verdict})", ""]

    wrong = sum(claim.problem is not None for claim in review.claims)
    lines.append(f"AI's evidence, checked by Python ({len(review.claims) - wrong} correct, {wrong} wrong):")
    for claim in review.claims:
        mark = "[ok]   " if claim.problem is None else "[WRONG]"
        lines.append(f"  {mark} {claim.label} = {claim.value:.10g}: {claim.meaning}")
        if claim.problem:
            lines.append(f"          {claim.problem}.")
    if not review.claims:
        lines.append("  None given, so the answer has no numbers behind it.")
    lines.append("")

    if not review.agrees:
        lines.append("AI's suggestions are hidden, because its bottleneck does not match Python's.")
    else:
        lines.append("AI's suggestions (ideas to check, not confirmed causes or fixes):")
        lines += [f"  - {text}" for text in review.suggestions] or ["  None."]
        lines += ["", f"Limitations noted by the AI: {review.limitations}"]

    if review.loose_numbers:
        lines += [
            "",
            "Warning: the AI also wrote numbers inside sentences, where Python cannot check them: "
            + ", ".join(review.loose_numbers),
        ]
    return "\n".join(lines)
