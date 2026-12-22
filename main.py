"""Run the analysis from the command line.

    python main.py                  uses the sample data
    python main.py path\\to\\file.csv  uses your own file
    python main.py --investigate    runs the simulated AI investigation (free)
    python main.py --investigate --real-ai    uses Claude (costs money)
"""

import argparse
import sys
from pathlib import Path

from bottleneck_agent.agent import QUESTION, format_ending, format_step, run_agent
from bottleneck_agent.bottleneck import explain_bottleneck, find_bottleneck
from bottleneck_agent.completeness import format_withheld, sequence_warnings, withheld_result
from bottleneck_agent.data_loader import load_production_data
from bottleneck_agent.fake_model import SIMULATION_NOTICE, FakeModel
from bottleneck_agent.metrics import summarize_by_station
from bottleneck_agent.sequence import SequenceError, describe_sequence, load_sequence
from bottleneck_agent.validation import DataValidationError

SAMPLE_CSV = Path(__file__).parent / "data" / "sample_production.csv"
SEQUENCE_FILE = Path(__file__).parent / "config" / "production_sequence.json"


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


def read_arguments() -> argparse.Namespace:
    """Read what the user typed after "python main.py"."""
    parser = argparse.ArgumentParser(description="Find the likely bottleneck in production data.")
    parser.add_argument("csv_path", nargs="?", type=Path, default=SAMPLE_CSV, help="your CSV file")
    parser.add_argument(
        "--investigate", action="store_true", help="run a simulated AI investigation (free, offline)"
    )
    parser.add_argument(
        "--real-ai", action="store_true", help="with --investigate: use Claude (costs money)"
    )
    arguments = parser.parse_args()
    if arguments.real_ai and not arguments.investigate:
        parser.error("--real-ai must be used together with --investigate")
    return arguments


def main() -> None:
    arguments = read_arguments()
    csv_path = arguments.csv_path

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

    try:
        sequence = load_sequence(SEQUENCE_FILE)
    except SequenceError as error:
        sys.exit(str(error))

    if arguments.real_ai:
        # Checked first: an incomplete file needs no API key and costs nothing.
        withheld = withheld_result(data, sequence)
        if withheld:
            print_skipped_investigation(csv_path, data, sequence, withheld)
        else:
            print_real_investigation(csv_path, data, sequence)
    elif arguments.investigate:
        print_investigation(csv_path, data, sequence)
    else:
        print_report(csv_path, data, sequence)


def print_warnings(data, sequence) -> None:
    for warning in sequence_warnings(data, sequence):
        print(f"{warning}\n")


def print_investigation(csv_path, data, sequence) -> None:
    """Run the agent, showing each tool request and result as it happens."""
    print(f"\n{SIMULATION_NOTICE}\n\nInvestigating {csv_path.name} ({len(data)} rows)\n")
    print_warnings(data, sequence)
    result = run_agent(
        FakeModel(),
        data,
        on_step=lambda step: print(f"{format_step(step)}\n"),
        sequence=sequence,
    )
    print(format_ending(result))


def print_skipped_investigation(csv_path, data, sequence, withheld) -> None:
    """Give Python's conclusion instead of paying an AI that could contradict it."""
    print(
        "\n*** REAL AI SKIPPED ***\n"
        "Python cannot rank this data, so the AI was not contacted.\n\n"
        f"{csv_path.name} ({len(data)} rows)\n"
    )
    print_warnings(data, sequence)
    print(format_withheld(withheld))
    print("\nAPI calls: 0. Tokens: 0 in, 0 out.\nEstimated cost: $0.0000.")


def print_real_investigation(csv_path, data, sequence) -> None:
    """Like print_investigation, but paid, and every claim is checked by Python."""
    # Imported here so that the free commands never load the AI package.
    from bottleneck_agent import llm_client
    from bottleneck_agent.answer_check import (
        UnreadableAnswer,
        format_review,
        python_result,
        review_answer,
    )

    try:
        model = llm_client.ClaudeModel(llm_client.read_api_key())
    except llm_client.SetupError as error:
        sys.exit(str(error))

    # An unusual character in the AI's text should not crash an older terminal.
    sys.stdout.reconfigure(errors="replace")
    line = f"Production sequence: {describe_sequence(sequence, data['station'])}."

    print(
        f"\n*** REAL AI: {llm_client.MODEL} ***\n"
        f"This costs money: at most about ${llm_client.MAX_COST_USD:.2f}, usually much less.\n"
        "Station names and calculated results are sent to Anthropic. Use fictional data only.\n\n"
        f"Investigating {csv_path.name} ({len(data)} rows)\n{line}\n"
    )
    print_warnings(data, sequence)
    question = f"{QUESTION}\n{line}"
    result = run_agent(
        model,
        data,
        question,
        on_step=lambda step: print(f"{format_step(step)}\n"),
        sequence=sequence,
    )

    try:
        if result.answer is None:
            raise UnreadableAnswer(format_ending(result))
        print(format_review(review_answer(data, result.answer, sequence)))
    except UnreadableAnswer as error:
        print(f"{error}\n\nPython's own result:\n  {python_result(data, sequence)[1]}")
    print(f"\n{model.usage_summary()}")


def print_report(csv_path, data, sequence) -> None:
    summary = summarize_by_station(data)
    withheld = withheld_result(data, sequence)
    if withheld:
        result = None
        explanation = format_withheld(withheld)
    else:
        result = find_bottleneck(summary)
        explanation = explain_bottleneck(result)

    if result is None or len(summary) == 1:  # one station has nothing to rank against
        title, table = "Metrics by station (not ranked)", summary
    else:
        title, table = "Stations ranked by capacity, lowest first", result.ranking

    print(f"\n{title}: {csv_path.name} ({len(data)} rows)\n")
    print_warnings(data, sequence)
    print(format_report(table))
    print("\nCapacity = good units per planned hour if the station never had to wait.")
    if summary.isna().any(axis=None):
        print("n/a = cannot be calculated from this data. It does not mean zero.")
    print(f"\n{explanation}")


# This runs main() only when you start this file directly.
if __name__ == "__main__":
    main()
