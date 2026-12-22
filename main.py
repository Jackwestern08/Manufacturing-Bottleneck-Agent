"""Run the analysis from the command line.

    python main.py                  uses the sample data
    python main.py path\\to\\file.csv  uses your own file
"""

import sys
from pathlib import Path

from bottleneck_agent.bottleneck import explain_bottleneck, find_bottleneck
from bottleneck_agent.data_loader import load_production_data
from bottleneck_agent.metrics import summarize_by_station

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

    return table.to_string(formatters=formats, line_width=200)


def main() -> None:
    csv_path = Path(sys.argv[1]) if len(sys.argv) > 1 else SAMPLE_CSV
    data = load_production_data(csv_path)
    result = find_bottleneck(summarize_by_station(data))

    print(f"\nStations ranked by capacity, lowest first: {csv_path.name} ({len(data)} rows)\n")
    print(format_report(result.ranking))
    print("\nCapacity = good units per planned hour if the station never had to wait.\n")
    print(explain_bottleneck(result))


# This runs main() only when you start this file directly.
if __name__ == "__main__":
    main()
