"""Run the analysis from the command line.

    python main.py                  uses the sample data
    python main.py path\\to\\file.csv  uses your own file
"""

import sys
from pathlib import Path

from bottleneck_agent.bottleneck import (
    InsufficientDataError,
    explain_bottleneck,
    find_bottleneck,
)
from bottleneck_agent.data_loader import load_production_data
from bottleneck_agent.metrics import summarize_by_station
from bottleneck_agent.validation import DataValidationError

SAMPLE_CSV = Path(__file__).parent / "data" / "sample_production.csv"


def format_report(summary) -> str:
    """Turn the raw numbers into a readable table."""
    table = summary.rename(
        columns={
            "rank": "Rank",
            "planned_min": "Planned (min)",
            "downtime_min": "Down (min)",
            "units": "Units",
            "scrapped": "Scrap",
            "ideal_cycle_sec": "Ideal (s/unit)",
            "actual_cycle_sec": "Actual (s/unit)",
            "availability": "Avail.",
            "performance": "Perf.",
            "quality": "Quality",
            "oee": "OEE",
            "capacity_per_hour": "Capacity (good/hr)",
        }
    )
    table.index.name = None

    formats = {name: "{:.1%}".format for name in ["Avail.", "Perf.", "Quality", "OEE"]}
    for name in ["Ideal (s/unit)", "Actual (s/unit)", "Capacity (good/hr)"]:
        formats[name] = "{:.1f}".format
    for name in ["Planned (min)", "Down (min)", "Units", "Scrap"]:
        formats[name] = "{:.10g}".format  # no unnecessary decimals

    return table.to_string(formatters=formats, line_width=200, na_rep="n/a")


def main() -> None:
    csv_path = Path(sys.argv[1]) if len(sys.argv) > 1 else SAMPLE_CSV

    # sys.exit(message) prints the message and tells the terminal the run failed.
    try:
        data = load_production_data(csv_path)
    except OSError as error:
        sys.exit(f"Could not open {csv_path}: {error.strerror}")
    except DataValidationError as error:
        sys.exit(
            f"\n{csv_path.name}\n{error}\n\n"
            "Row numbers match Excel: the header is row 1.\n"
            "No metrics were calculated. Fix the rows above and run again."
        )

    summary = summarize_by_station(data)
    try:
        result = find_bottleneck(summary)
        explanation = explain_bottleneck(result)
    except InsufficientDataError as error:
        result = None
        explanation = f"Bottleneck ranking withheld.\n{error}"

    if result is None or len(summary) == 1:  # one station has nothing to rank against
        title, table = "Metrics by station (not ranked)", summary
    else:
        title, table = "Stations ranked by capacity, lowest first", result.ranking

    print(f"\n{title}: {csv_path.name} ({len(data)} rows)\n")
    print(format_report(table))
    print("\nCapacity = good units per planned hour if the station never had to wait.")
    if summary.isna().any(axis=None):
        print("n/a = cannot be calculated from this data. It does not mean zero.")
    print(f"\n{explanation}")


# This runs main() only when you start this file directly.
if __name__ == "__main__":
    main()
