"""Open a production CSV file and check that it has the columns we need."""

from pathlib import Path

import pandas as pd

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


def load_production_data(csv_path: str | Path) -> pd.DataFrame:
    """Read the CSV into a DataFrame (a table that Python can work with).

    This only checks that the columns exist. Checking the values inside them
    (negative numbers, zero units and so on) comes in Milestone 3.
    """
    data = pd.read_csv(csv_path)

    missing = [column for column in REQUIRED_COLUMNS if column not in data.columns]
    if missing:
        raise ValueError(f"The CSV is missing these columns: {', '.join(missing)}")

    return data
