"""Open a production CSV file, validate it, and return it as a table."""

import csv
import math
from pathlib import Path

import pandas as pd

from bottleneck_agent.validation import (
    NUMBER_COLUMNS,
    REQUIRED_COLUMNS,
    DataValidationError,
    Problem,
    check_duplicates,
    check_header,
    check_record,
    parse_number,
)


def load_production_data(csv_path: str | Path) -> pd.DataFrame:
    """Return the data as a DataFrame, or raise DataValidationError.

    It is all or nothing: one bad row rejects the file, because quietly
    skipping rows could point to the wrong bottleneck. Columns that the app
    does not use are ignored.
    """
    rows = _read_rows(csv_path)
    if not rows or not any(rows[0]):
        raise DataValidationError([Problem(None, "header", "The first row has no column names.")])

    header = rows[0]
    problems = check_header(header)
    records = []

    # Start at 2 because the header is row 1, matching what Excel shows.
    for row_number, values in enumerate(rows[1:], start=2):
        if not values:
            continue  # a blank line, usually at the end of the file
        if not any(values):
            problems.append(Problem(row_number, "all columns", "This row is empty. Remove it."))
            continue
        if len(values) != len(header):
            # The values may be under the wrong headings, so do not check them.
            problems.append(
                Problem(
                    row_number,
                    "all columns",
                    f"This row has {len(values)} values but the header has {len(header)}. "
                    "Look for a missing or extra comma.",
                )
            )
            continue
        cells = dict(zip(header, values))
        record = {column: cells[column] for column in REQUIRED_COLUMNS if column in cells}
        records.append((row_number, record))
        problems += check_record(row_number, record)

    problems += check_duplicates(records)
    if not records and not problems:
        problems.append(Problem(None, "all columns", "There are no data rows below the header."))

    if problems:
        raise DataValidationError(sorted(problems, key=lambda problem: problem.row or 0))

    data = pd.DataFrame([record for _, record in records])
    for column in NUMBER_COLUMNS:
        # NaN ("not a number") is how pandas marks an allowed blank.
        data[column] = [math.nan if text == "" else parse_number(text) for text in data[column]]
    return data


def _read_rows(csv_path: str | Path) -> list[list[str]]:
    """Read every cell as text, so validation sees exactly what was typed."""
    try:
        # utf-8-sig also copes with a hidden marker that Excel can add.
        with open(csv_path, newline="", encoding="utf-8-sig") as file:
            return [[cell.strip() for cell in row] for row in csv.reader(file)]
    except (UnicodeDecodeError, csv.Error) as error:
        message = "This is not a readable CSV. In Excel, save it as 'CSV UTF-8'."
        raise DataValidationError([Problem(None, "all columns", message)]) from error
