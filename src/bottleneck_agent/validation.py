"""The rules that decide whether production data can be trusted.

Every problem is collected in a list instead of stopping at the first one, so
a user can fix the whole file in one go. Nothing is corrected automatically.
"""

import math
from dataclasses import dataclass

TEXT_COLUMNS = ["date", "shift", "station", "downtime_reason"]
NUMBER_COLUMNS = [
    "planned_minutes",
    "downtime_minutes",
    "ideal_cycle_time_sec",
    "actual_cycle_time_sec",
    "units_produced",
    "units_scrapped",
]
REQUIRED_COLUMNS = [
    "date",
    "shift",
    "station",
    "planned_minutes",
    "downtime_minutes",
    "downtime_reason",
    "ideal_cycle_time_sec",
    "actual_cycle_time_sec",
    "units_produced",
    "units_scrapped",
]
MUST_BE_ABOVE_ZERO = ["planned_minutes", "ideal_cycle_time_sec", "actual_cycle_time_sec"]
WHOLE_NUMBERS = ["units_produced", "units_scrapped"]

# Production may exceed the calculated maximum by 5% plus one unit. The 5% covers
# rounded cycle times and downtime; the extra unit covers a part that was already
# in progress when the shift began.
OUTPUT_TOLERANCE = 0.05
EXTRA_UNITS_ALLOWED = 1

# One record is one station during one shift, so these three identify it.
KEY_COLUMNS = ["date", "shift", "station"]


@dataclass
class Problem:
    """One thing wrong with the file."""

    row: int | None  # row as shown in Excel (the header is row 1); None = whole file
    column: str
    message: str

    def __str__(self) -> str:
        place = "Whole file" if self.row is None else f"Row {self.row}"
        return f"{place}, {self.column}: {self.message}"


class DataValidationError(ValueError):
    """Raised when a file is rejected. It carries the full list of problems."""

    def __init__(self, problems: list[Problem]):
        self.problems = problems
        count = "1 problem" if len(problems) == 1 else f"{len(problems)} problems"
        lines = [f"The file was rejected: {count} found.", ""]
        lines += [f"- {problem}" for problem in problems]
        super().__init__("\n".join(lines))


def parse_number(text: str) -> float | None:
    """Turn text into a number, or return None if it is not one."""
    if "_" in text:  # Python would read "4_80" as 480; in a CSV it is a typo.
        return None
    try:
        return float(text)
    except ValueError:
        return None


def check_header(header: list[str]) -> list[Problem]:
    problems = []
    for column in REQUIRED_COLUMNS:
        count = header.count(column)
        if count == 0:
            problems.append(Problem(1, column, "This required column is missing."))
        elif count > 1:
            problems.append(
                Problem(1, column, f"This column appears {count} times. Keep only one.")
            )
    return problems


def check_record(row: int, record: dict[str, str]) -> list[Problem]:
    """Check one row, given as {column name: text from the file}."""
    problems = []
    numbers = {}  # only the numbers that are valid on their own

    for column in NUMBER_COLUMNS:
        text = record.get(column, "")
        if text == "":
            continue  # blanks are checked below
        value = parse_number(text)
        message = _number_problem(column, text, value)
        if message:
            problems.append(Problem(row, column, message))
        else:
            numbers[column] = value

    problems += _blank_problems(row, record, numbers)
    problems += _conflicts(row, numbers)
    return problems


def _number_problem(column: str, text: str, value: float | None) -> str | None:
    """Explain what is wrong with a single number, or return None if it is fine."""
    if value is None:
        return f"'{text}' is not a number. Use digits only, without units or commas."
    if not math.isfinite(value):
        return f"'{text}' is not a usable number. Enter a real measurement."
    if value < 0:
        return f"{text} is negative. This value cannot be below 0."
    if value == 0 and column == "actual_cycle_time_sec":
        return "A cycle time cannot be 0. If nothing was produced, leave it blank."
    if value == 0 and column == "ideal_cycle_time_sec":
        return "A cycle time cannot be 0, because making a unit always takes some time."
    if value == 0 and column == "planned_minutes":
        return "Planned time cannot be 0. If the station was not scheduled, remove the row."
    if column in WHOLE_NUMBERS and not value.is_integer():
        return f"{text} is not a whole number. Units are counted one at a time."
    return None


def _blank_problems(row: int, record: dict[str, str], numbers: dict[str, float]) -> list[Problem]:
    """Report missing values, except two blanks that have a sensible meaning."""
    allowed = set()
    if numbers.get("units_produced") == 0:
        allowed.add("actual_cycle_time_sec")  # nothing was made, so nothing was timed
    if numbers.get("downtime_minutes") == 0:
        allowed.add("downtime_reason")  # no stoppage, so no reason

    return [
        Problem(row, column, "This value is missing.")
        for column, text in record.items()
        if text == "" and column not in allowed
    ]


def _conflicts(row: int, numbers: dict[str, float]) -> list[Problem]:
    """Find numbers that are fine alone but impossible together."""
    problems = []
    planned = numbers.get("planned_minutes")
    downtime = numbers.get("downtime_minutes")
    produced = numbers.get("units_produced")
    scrapped = numbers.get("units_scrapped")
    cycle_sec = numbers.get("actual_cycle_time_sec")

    if planned is not None and downtime is not None:
        if downtime > planned:
            problems.append(
                Problem(
                    row,
                    "downtime_minutes",
                    f"Downtime ({downtime:g} min) is longer than planned time ({planned:g} min).",
                )
            )
        elif downtime == planned and produced:
            problems.append(
                Problem(
                    row,
                    "downtime_minutes",
                    f"The station was down for all {planned:g} planned minutes, "
                    f"but {produced:g} units were recorded as produced.",
                )
            )
        elif produced and cycle_sec:
            run_min = planned - downtime
            possible = run_min * 60 / cycle_sec
            if produced > possible * (1 + OUTPUT_TOLERANCE) + EXTRA_UNITS_ALLOWED:
                problems.append(
                    Problem(
                        row,
                        "units_produced",
                        f"{produced:.10g} units is not possible: {run_min:g} min of run time at "
                        f"{cycle_sec:g} s per unit allows about {possible:.0f}. "
                        "Check the units, cycle time, planned time and downtime.",
                    )
                )

    if produced is not None and scrapped is not None and scrapped > produced:
        problems.append(
            Problem(
                row,
                "units_scrapped",
                f"Scrap ({scrapped:g}) is more than the units produced ({produced:g}).",
            )
        )
    return problems


def check_duplicates(records: list[tuple[int, dict[str, str]]]) -> list[Problem]:
    """Find repeated date + shift + station combinations, ignoring capitals."""
    problems = []
    first_seen = {}
    for row, record in records:
        key = tuple(record.get(column, "").casefold() for column in KEY_COLUMNS)
        if "" in key:
            continue  # part of the key is missing, so we cannot tell
        if key in first_seen:
            problems.append(
                Problem(
                    row,
                    " + ".join(KEY_COLUMNS),
                    f"Duplicate of row {first_seen[key]}. "
                    "Each station can have only one row per shift.",
                )
            )
        else:
            first_seen[key] = row
    return problems
