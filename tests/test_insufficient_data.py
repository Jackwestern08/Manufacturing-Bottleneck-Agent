"""Check that an incomplete file never leads to a named bottleneck or a paid AI call."""

import json
import math
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

import main
from bottleneck_agent import llm_client
from bottleneck_agent.agent import ModelReply, run_agent
from bottleneck_agent.answer_check import format_review, review_answer
from bottleneck_agent.comparisons import check_comparison
from bottleneck_agent.completeness import format_withheld, sequence_warnings, withheld_result
from bottleneck_agent.data_loader import load_production_data
from bottleneck_agent.fake_model import FakeModel
from bottleneck_agent.tools import run_tool

DATA = Path(__file__).parent.parent / "data"
SEQUENCE = ["Cutting", "Welding", "Painting", "Assembly", "Packaging"]
INSUFFICIENT = DATA / "example_insufficient.csv"
THREE_STATIONS = DATA / "example_zero_production.csv"
FULL_LINE = DATA / "example_zero_production_full_line.csv"

# The exact sentence from the live run.
QUOTE = "Welding is the likely candidate only because it produced nothing during the period."
REWORDED = [
    "Focus on Welding first.",
    "The robot station is what holds everything back.",
    "Everything points to the second station.",
]


def shift(station, units=400, downtime=60, reason="Fault"):
    return {
        "shift": "Day",
        "station": station,
        "planned_minutes": 480,
        "downtime_minutes": downtime,
        "downtime_reason": reason if downtime else math.nan,
        "ideal_cycle_time_sec": 45,
        "actual_cycle_time_sec": 50 if units else math.nan,
        "units_produced": units,
        "units_scrapped": 0,
    }


def line(*shifts):
    return pd.DataFrame(shifts)


# --- No paid call when the ranking is withheld -------------------------------


def use_command(monkeypatch, path, *options):
    monkeypatch.setattr(sys, "argv", ["main.py", str(path), *options])


def renamed_station(tmp_path):
    """The sample file with one configured station under another name."""
    path = tmp_path / "renamed.csv"
    text = (DATA / "sample_production.csv").read_text(encoding="utf-8")
    path.write_text(text.replace("Cutting", "Sawing"), encoding="utf-8")
    return path


@pytest.mark.parametrize("file", [INSUFFICIENT, THREE_STATIONS, "renamed", "other line"])
@pytest.mark.parametrize("key", [None, "sk-ant-not-a-real-key"])
def test_withheld_investigation_makes_no_api_calls(
    monkeypatch, capsys, tmp_path, other_line, file, key
):
    contacted = []

    def forbidden(*arguments, **options):
        contacted.append(arguments)
        raise AssertionError("the AI must not be set up or contacted")

    monkeypatch.setattr(llm_client, "read_api_key", forbidden)
    monkeypatch.setattr(llm_client, "ClaudeModel", forbidden)
    monkeypatch.setattr(main, "run_agent", forbidden)
    if key:
        monkeypatch.setenv(llm_client.KEY_NAME, key)
    path = {"renamed": renamed_station(tmp_path), "other line": other_line}.get(file, file)
    use_command(monkeypatch, path, "--investigate", "--real-ai")

    main.main()  # finishes normally, without a key

    output = capsys.readouterr().out
    assert contacted == []
    assert "REAL AI SKIPPED" in output
    assert "API calls: 0." in output
    assert "Estimated cost: $0.0000." in output
    assert "ranking withheld" in output
    assert "Next steps:" in output
    assert "Likely bottleneck" not in output


def test_skipped_investigation_never_loads_the_ai_package():
    """A separate program: without the package, contacting the API is impossible."""
    code = (
        f"import sys, main; sys.argv = ['main.py', {str(INSUFFICIENT)!r}, '--investigate', "
        "'--real-ai']; main.main(); sys.exit('anthropic' in sys.modules)"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, cwd=DATA.parent
    )
    assert result.returncode == 0, result.stderr
    assert "API calls: 0." in result.stdout


def test_complete_file_still_reaches_the_ai(monkeypatch):
    """Proves that the tests above would notice a call."""

    class Contacted(Exception):
        pass

    def contact(key):
        raise Contacted

    monkeypatch.setenv(llm_client.KEY_NAME, "sk-ant-not-a-real-key")
    monkeypatch.setattr(llm_client, "ClaudeModel", contact)
    use_command(monkeypatch, FULL_LINE, "--investigate", "--real-ai")
    with pytest.raises(Contacted):
        main.main()


# --- Second safeguard: AI text is hidden if it ever arrives ------------------


@pytest.mark.parametrize("text", [QUOTE, *REWORDED])
@pytest.mark.parametrize("stations", [[], ["Welding"]])
def test_no_ai_wording_appears_when_the_ranking_is_withheld(text, stations):
    def number(station, metric, detail, value):
        return {
            "station": station,
            "metric": metric,
            "detail": detail,
            "value": value,
            "meaning": text,
        }

    form = {
        "bottleneck_stations": [*stations, text],
        "evidence": [
            number("Welding", "downtime_min", "", 480),
            number("Welding", "units", text, 0),  # text hidden in other fields
            number(text, "units", "", 0),
            number("Welding", "capacity_per_hour", "", 0),  # unknown, not zero
        ],
        "comparisons": [
            {"station": "Welding", "metric": "units", "relation": "lowest", "other_station": ""},
            {"station": text, "metric": "units", "relation": "lowest", "other_station": ""},
        ],
        "suggestions": [text],
        "limitations": text,
    }
    data = load_production_data(INSUFFICIENT)
    review = review_answer(data, json.dumps(form), SEQUENCE)
    report = format_review(review)

    assert not review.agrees
    assert text not in report
    assert "[ok]    Welding downtime_min = 480" in report
    assert "capacity_per_hour" not in report
    assert "Unconfirmed numbers also hidden: 3." in report
    assert "lowest" not in report
    assert format_withheld(withheld_result(data, SEQUENCE)) in report


# --- Missing stations --------------------------------------------------------


def test_missing_stations_withhold_a_ranking_that_would_otherwise_be_made():
    data = load_production_data(THREE_STATIONS)
    assert withheld_result(data, None) is None  # every station present has a capacity
    result = withheld_result(data, SEQUENCE)
    assert result["status"] == "withheld"
    assert "no rows for Painting, Assembly" in result["reason"]
    assert "Add shift records for Painting, Assembly." in result["next_steps"]
    assert sequence_warnings(data, SEQUENCE) == [
        "Warning: the data has no rows for Painting, Assembly."
    ]


def test_missing_and_unknown_stations_suggest_checking_names():
    data = line(shift("A"), shift("Bb"))
    result = withheld_result(data, ["A", "B"])
    assert "no rows for B" in result["reason"]
    assert any("misspelled" in step for step in result["next_steps"])
    assert len(sequence_warnings(data, ["A", "B"])) == 2


def test_extra_station_only_warns():
    data = line(shift("A"), shift("B"), shift("New"))
    assert withheld_result(data, ["A", "B"]) is None
    [warning] = sequence_warnings(data, ["A", "B"])
    assert "not in the configured production sequence: New" in warning


def test_no_matching_station_names_withholds_the_ranking():
    data = line(shift("A"), shift("B"))  # both have a known capacity
    result = withheld_result(data, ["X", "Y"])
    assert result["status"] == "withheld"
    assert "different production line, or use different station names" in result["reason"]
    assert "Add shift records" not in " ".join(result["next_steps"])  # would be bad advice
    [warning] = sequence_warnings(data, ["X", "Y"])
    assert "no station in the data matches" in warning
    claim = ("B", "units", "lowest_downstream_of", "A")
    assert check_comparison(data, ["X", "Y"], *claim).status == "cannot verify"


def test_names_that_differ_only_in_capitals_do_not_match():
    assert withheld_result(line(shift("a"), shift("b")), ["A", "B"])


def test_no_match_still_explains_a_station_without_production():
    result = withheld_result(line(shift("A"), shift("B", units=0, downtime=480)), ["X", "Y"])
    assert "different production line" in result["reason"]
    assert any("B was down for 480 of 480" in fact for fact in result["what_the_data_shows"])


OTHER_LINE = {
    "Cutting": "Sawing",
    "Welding": "Brazing",
    "Painting": "Coating",
    "Assembly": "Fitting",
    "Packaging": "Boxing",
}


@pytest.fixture
def other_line(tmp_path):
    """The sample file as a different line: same numbers, all station names changed."""
    text = (DATA / "sample_production.csv").read_text(encoding="utf-8")
    for old, new in OTHER_LINE.items():
        text = text.replace(f",{old},", f",{new},")
    path = tmp_path / "other_line.csv"
    path.write_text(text, encoding="utf-8")
    return path


def test_no_matching_names_still_shows_each_station_and_same_conclusion(
    monkeypatch, capsys, other_line
):
    data = load_production_data(other_line)
    conclusion = format_withheld(withheld_result(data, SEQUENCE))

    use_command(monkeypatch, other_line)
    main.main()
    output = capsys.readouterr().out
    assert conclusion in output
    assert "Metrics by station (not ranked)" in output
    [row] = [text for text in output.splitlines() if text.startswith("Brazing")]
    assert row.split()[-1] == "59.8"  # its capacity, as for Welding in the sample file
    assert "Likely bottleneck" not in output

    use_command(monkeypatch, other_line, "--investigate")
    main.main()
    output = capsys.readouterr().out
    assert conclusion in output
    assert "Likely bottleneck" not in output


def test_different_line_with_its_own_sequence_is_analyzed(
    monkeypatch, capsys, tmp_path, other_line
):
    """Normal report, simulation, and a real-AI run with a stand-in for Claude."""
    config = tmp_path / "sequence.json"
    config.write_text(json.dumps({"sequence": list(OTHER_LINE.values())}), encoding="utf-8")
    monkeypatch.setattr(main, "SEQUENCE_FILE", config)

    for options in [[], ["--investigate"]]:
        use_command(monkeypatch, other_line, *options)
        main.main()
        output = capsys.readouterr().out
        assert "Likely bottleneck: Brazing" in output
        assert "Warning" not in output

    questions = []

    class StandIn:
        def __init__(self, key):
            pass

        def next_reply(self, messages, tools):
            questions.append(messages[0]["content"])
            claim = {
                "station": "Boxing",
                "metric": "units",
                "relation": "lowest_downstream_of",
                "other_station": "Sawing",
            }
            form = {
                "bottleneck_stations": ["Brazing"],
                "evidence": [],
                "comparisons": [claim],
                "suggestions": [],
                "limitations": "",
            }
            return ModelReply(answer=json.dumps(form))

        def usage_summary(self):
            return ""

    monkeypatch.setenv(llm_client.KEY_NAME, "sk-ant-not-a-real-key")
    monkeypatch.setattr(llm_client, "ClaudeModel", StandIn)
    use_command(monkeypatch, other_line, "--investigate", "--real-ai")
    main.main()
    output = capsys.readouterr().out
    assert len(questions) == 1
    assert "Sawing -> Brazing -> Coating -> Fitting -> Boxing" in questions[0]
    assert "AI's bottleneck: Brazing (agrees with Python)" in output
    assert "[ok]    Boxing has the lowest number of units" in output


def test_without_a_sequence_the_app_warns_but_ranks(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(main, "SEQUENCE_FILE", tmp_path / "none.json")
    use_command(monkeypatch, THREE_STATIONS)
    main.main()
    output = capsys.readouterr().out
    assert "no production sequence is configured" in output
    assert "Likely bottleneck: Welding" in output


def test_complete_line_has_no_warning():
    data = load_production_data(DATA / "sample_production.csv")
    assert sequence_warnings(data, SEQUENCE) == []
    assert withheld_result(data, SEQUENCE) is None


def test_broken_sequence_file_stops_every_report(monkeypatch, tmp_path):
    broken = tmp_path / "sequence.json"
    broken.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(main, "SEQUENCE_FILE", broken)
    for options in [[], ["--investigate"], ["--investigate", "--real-ai"]]:
        use_command(monkeypatch, FULL_LINE, *options)
        with pytest.raises(SystemExit, match="must look like"):
            main.main()


def test_downstream_claims_need_every_station():
    claim = ("Packaging", "units", "lowest_downstream_of", "Cutting")
    finding = check_comparison(load_production_data(THREE_STATIONS), SEQUENCE, *claim)
    assert finding.status == "cannot verify"
    assert "Painting, Assembly" in finding.fact
    full = check_comparison(load_production_data(FULL_LINE), SEQUENCE, *claim)
    assert full.status == "ok"


def test_model_is_not_given_a_misleading_order():
    def metrics_result(data, sequence):
        return run_tool(data, "get_station_metrics", {}, sequence)["result"]

    missing = metrics_result(load_production_data(THREE_STATIONS), SEQUENCE)
    assert list(missing) == ["stations"]

    unknown_capacity = metrics_result(line(shift("A"), shift("B", units=0)), ["A", "B"])
    ranked = [item["metric"] for item in unknown_capacity["rankings"]]
    assert "units" in ranked
    assert "capacity_per_hour" not in ranked


def test_model_cannot_choose_the_sequence_itself():
    data = load_production_data(THREE_STATIONS)
    assert not run_tool(data, "find_bottleneck", {"sequence": ["Welding"]}, SEQUENCE)["ok"]


# --- Lost time is not the same as unknown capacity ----------------------------


@pytest.mark.parametrize(
    "downtime, expected, absent",
    [
        (480, ["down for 480 of 480 planned minutes (recorded: Fault)", "lost production time"],
         "does not say why"),
        (60, ["down for 60 of 480 planned minutes", "0 units in the other 420 minutes",
              "does not say why"], "lost production time"),
        (0, ["480 planned minutes and no recorded downtime", "does not say why"], "was down"),
    ],
)
def test_reasons_for_no_production_are_described_differently(downtime, expected, absent):
    data = line(shift("A"), shift("B", units=0, downtime=downtime))
    [fact] = withheld_result(data, ["A", "B"])["what_the_data_shows"]
    for text in expected:
        assert text in fact
    assert absent not in fact
    assert "capacity is unknown, not zero" in fact


def test_station_without_rows_has_unknown_downtime_too():
    [fact] = withheld_result(line(shift("A")), ["A", "B"])["what_the_data_shows"]
    assert fact == "No data for B: both downtime and capacity are unknown."


def test_heavy_downtime_with_some_production_is_still_ranked():
    data = line(shift("A"), shift("B", units=30, downtime=440))
    assert run_tool(data, "find_bottleneck", {}, ["A", "B"])["result"]["status"] == "found"


# --- The same conclusion everywhere, and complete data unaffected -------------


@pytest.mark.parametrize("path", [INSUFFICIENT, THREE_STATIONS])
def test_every_report_gives_the_same_conclusion(monkeypatch, capsys, path):
    conclusion = format_withheld(withheld_result(load_production_data(path), SEQUENCE))
    for options in [[], ["--investigate"], ["--investigate", "--real-ai"]]:
        use_command(monkeypatch, path, *options)
        main.main()
        output = capsys.readouterr().out
        assert conclusion in output
        assert "Likely bottleneck" not in output


def test_full_line_with_a_zero_production_shift_is_ranked(monkeypatch, capsys):
    data = load_production_data(FULL_LINE)
    assert set(data["station"]) == set(SEQUENCE)
    assert (data["units_produced"] == 0).any()
    assert "Likely bottleneck: Welding" in run_agent(FakeModel(), data, sequence=SEQUENCE).answer

    use_command(monkeypatch, FULL_LINE)
    main.main()
    output = capsys.readouterr().out
    assert "Likely bottleneck: Welding" in output
    assert "Warning" not in output
