"""Check a real AI's answer against Python's own calculations.

Checking numbers inside free-form sentences is unreliable: "95.1%" may be
correct for one station and wrong for another. So the AI must fill in a form
instead. Each number comes with its station and metric, and Python looks up
exactly that value. Comparisons are entered the same way, and Python writes the
sentence. Python's bottleneck is always the one that counts.

Everything the AI writes in its own words is an interpretation. It is shown
separately and is never marked as verified, even beside a correct number.

If Python withholds the ranking, none of the AI's words are shown at all.
main.py does not even contact the AI then, so this is a second safeguard.
"""

import json
import math
import re
from dataclasses import dataclass
from decimal import Decimal

import pandas as pd

from bottleneck_agent.comparisons import (
    METRICS,
    OVER_IDEAL,
    RELATIONS,
    Finding,
    check_comparison,
    station_values,
)
from bottleneck_agent.completeness import format_withheld, withheld_result
from bottleneck_agent.tools import find_bottleneck

STATION_METRICS = list(METRICS)
REASON_METRIC = "downtime_reason_min"

# Words that suggest a sentence compares things or explains a cause. No list can
# catch every phrasing, which is why all interpretations are labelled unverified.
COMPARISON_WORDS = re.compile(
    r"\b(than|compared|comparison|versus|vs|above|below|exceeds?|equal|same|similar|ranks?|ranked"
    r"|most|least|more|less|few(?:er|est)|high(?:er|est)|low(?:er|est)|clos(?:er|est)"
    r"|f[au]rth(?:er|est)|larg(?:er|est)|small(?:er|est)|great(?:er|est)|big(?:ger|gest)"
    r"|long(?:er|est)|short(?:er|est)|slow(?:er|est)|fast(?:er|est)|better|best|worse|worst)\b",
    re.IGNORECASE,
)
CAUSE_WORDS = re.compile(
    r"\b(because|due to|caus(?:e|es|ed|ing)|driv(?:en|es|ing)|leads? to|led to|results? (?:in|from)"
    r"|explain(?:s|ed)?|reasons?|therefore|so|since|owing to|consistent with|problem is"
    r"|contribut(?:es?|ed|ing)|responsible)\b",
    re.IGNORECASE,
)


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
                    "meaning": {
                        "type": "string",
                        "description": "A short interpretation, without numbers or comparisons.",
                    },
                }
            ),
        },
        "comparisons": {
            "type": "array",
            "items": _form(
                {
                    "station": {"type": "string"},
                    "metric": {
                        "type": "string",
                        "enum": STATION_METRICS,
                        "description": f"Use {OVER_IDEAL} for closest_to_ideal and "
                        "furthest_from_ideal.",
                    },
                    "relation": {"type": "string", "enum": RELATIONS},
                    "other_station": {
                        "type": "string",
                        "description": "The station compared with, for higher_than, lower_than, "
                        "equal_to and the downstream relations. Otherwise empty.",
                    },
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
    station: str = ""
    metric: str = ""
    detail: str = ""


@dataclass
class Review:
    python_result: str
    ai_stations: list[str]
    agrees: bool
    claims: list[Claim]
    comparisons: list[Finding]
    suggestions: list[str]
    limitations: str
    loose_numbers: list[str]  # numbers written in sentences, which cannot be checked
    withheld: dict | None = None  # Python's explanation, if it withheld the ranking


class UnreadableAnswer(ValueError):
    """The AI's answer does not follow the form."""


def python_result(
    data: pd.DataFrame, sequence: list[str] | None = None
) -> tuple[list[str], str]:
    """Python's own bottleneck stations (empty if none) and a sentence about it."""
    found = find_bottleneck(data, sequence)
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
    return float(station_values(rows).loc[station, metric])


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


def review_answer(
    data: pd.DataFrame, answer: str, sequence: list[str] | None = None
) -> Review:
    """Compare every part of the answer that can be checked with Python.

    sequence is the production order, or None if it is unknown.
    """
    try:
        form = json.loads(answer)
        ai_stations = [str(name) for name in form["bottleneck_stations"]]
        claims = [_check_claim(data, item) for item in form["evidence"]]
        comparisons = [
            check_comparison(
                data,
                sequence,
                str(item["station"]),
                str(item["metric"]),
                str(item["relation"]),
                str(item["other_station"]),
            )
            for item in form.get("comparisons", [])
        ]
        suggestions = [str(text) for text in form["suggestions"]]
        limitations = str(form["limitations"])
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise UnreadableAnswer("The AI's answer was not in the required format.") from error

    stations, sentence = python_result(data, sequence)
    sentences = [*(claim.meaning for claim in claims), *suggestions, limitations]
    return Review(
        python_result=sentence,
        ai_stations=ai_stations,
        agrees=sorted(ai_stations) == sorted(stations),
        claims=claims,
        comparisons=comparisons,
        suggestions=suggestions,
        limitations=limitations,
        loose_numbers=_loose_numbers(data, sentences),
        withheld=withheld_result(data, sequence),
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
    return Claim(label, value, str(item["meaning"]), problem, station, metric, detail)


def _loose_numbers(data: pd.DataFrame, sentences: list[str]) -> list[str]:
    """Find digits in sentences, ignoring those in names such as "Robot 7"."""
    names = {str(name) for column in ["station", "shift", "downtime_reason"] for name in data[column]}
    text = " | ".join(sentences)
    for name in sorted(names - {""}, key=len, reverse=True):
        text = text.replace(name, "")
    return re.findall(r"\d[\d.,]*\d%?|\d%?", text)


def _with_flags(text: str) -> str:
    """Put a warning in front of a sentence that seems to compare or explain."""
    flags = ""
    if COMPARISON_WORDS.search(text):
        flags += "[unchecked comparison] "
    if CAUSE_WORDS.search(text):
        flags += "[unchecked cause] "
    return flags + text


def format_review(review: Review) -> str:
    """Python's result, then what Python checked, then the AI's own words."""
    if review.withheld:
        return _format_withheld_review(review)

    lines = [f"Python's result (this is the one to use):\n  {review.python_result}", ""]

    named = ", ".join(review.ai_stations) or "none named"
    verdict = "agrees with Python" if review.agrees else "DISAGREES WITH PYTHON - do not use"
    lines += [f"AI's bottleneck: {named} ({verdict})", ""]

    lines += ["=== CHECKED BY PYTHON ===", *_checked_lines(review), ""]
    lines += [
        "=== AI INTERPRETATION - NOT VERIFIED ===",
        "The AI's own words. They may be wrong even if the numbers above are correct.",
        *_interpretation_lines(review),
    ]
    return "\n".join(lines)


def _format_withheld_review(review: Review) -> str:
    """Show no AI wording at all, because any of it could hint at a bottleneck.

    Searching for phrases such as "likely candidate" would miss other wordings.
    """
    confirmed = [claim for claim in review.claims if claim.problem is None]
    lines = [
        f"Python's result (this is the one to use):\n  {review.python_result}",
        "",
        format_withheld(review.withheld),
        "",
        "=== NUMBERS CONFIRMED BY PYTHON ===",
        *([f"  [ok]    {claim.label} = {claim.value:.10g}" for claim in confirmed] or ["  None."]),
        "",
        "The AI's comments, comparisons and suggestions are hidden, because no station can be",
        "named as the bottleneck.",
    ]
    if len(confirmed) < len(review.claims):
        lines.append(f"Unconfirmed numbers also hidden: {len(review.claims) - len(confirmed)}.")
    return "\n".join(lines)


def _checked_lines(review: Review) -> list[str]:
    wrong = sum(claim.problem is not None for claim in review.claims)
    lines = [f"Numbers ({len(review.claims) - wrong} correct, {wrong} wrong):"]
    for claim in review.claims:
        mark = "[ok]   " if claim.problem is None else "[WRONG]"
        lines.append(f"  {mark} {claim.label} = {claim.value:.10g}")
        if claim.problem:
            lines.append(f"          {claim.problem}.")
    if not review.claims:
        lines.append("  None given, so the answer has no numbers behind it.")

    lines.append("Comparisons (sentences written by Python):")
    for finding in review.comparisons:
        if finding.status == "ok":
            lines.append(f"  [ok]    {finding.fact}")
        elif finding.status == "wrong":
            lines += [f"  [WRONG] The AI claimed: {finding.claim}.", f"          {finding.fact}"]
        else:
            lines += [f"  [CANNOT VERIFY] {finding.claim}.", f"          {finding.fact}"]
    if not review.comparisons:
        lines.append("  None given.")
    return lines


@dataclass
class Interpretation:
    """The AI's own words that may be shown. Always label them as not verified."""

    comments: list[tuple[Claim, str]]
    suggestions: list[str] | None  # None means hidden, because the AI's bottleneck is wrong
    limitations: str


def visible_interpretation(review: Review) -> Interpretation | None:
    """The one rule for which AI wording may be shown, on the page and in the terminal.

    None means show none of it, because the ranking is withheld.
    """
    if review.withheld:
        return None
    return Interpretation(
        comments=[(claim, _with_flags(claim.meaning)) for claim in review.claims],
        suggestions=[_with_flags(text) for text in review.suggestions] if review.agrees else None,
        limitations=_with_flags(review.limitations) if review.limitations else "",
    )


def _interpretation_lines(review: Review) -> list[str]:
    shown = visible_interpretation(review)
    lines = ["Comments on the numbers:"]
    lines += [f"  - {claim.label}: {text}" for claim, text in shown.comments] or ["  None."]

    if shown.suggestions is None:
        lines.append("Suggestions are hidden, because the AI's bottleneck does not match Python's.")
    else:
        lines.append("Suggestions (ideas to check, not confirmed causes or fixes):")
        lines += [f"  - {text}" for text in shown.suggestions] or ["  None."]
    if shown.limitations:
        lines += ["Limitations noted by the AI:", f"  - {shown.limitations}"]

    if review.loose_numbers:
        lines += [
            "Warning: the AI also wrote numbers inside sentences, where Python cannot check them: "
            + ", ".join(review.loose_numbers),
        ]
    return lines
