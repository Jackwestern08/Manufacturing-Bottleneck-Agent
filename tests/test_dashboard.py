"""Check what the dashboard shows, and the page itself without a browser."""

import json
import socket
import subprocess
import sys
import tomllib
from html import unescape
from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from bottleneck_agent.dashboard import EXAMPLES, build_dashboard, load_upload
from bottleneck_agent.data_loader import load_production_data
from bottleneck_agent.validation import DataValidationError

PROJECT = Path(__file__).parent.parent
SEQUENCE = ["Cutting", "Welding", "Painting", "Assembly", "Packaging"]
REAL_CONNECT = socket.socket.connect  # saved before conftest.py blocks it


@pytest.fixture(autouse=True)
def only_this_computer(monkeypatch, no_keys_and_no_internet):
    """Keep the internet blocked, but let Python on Windows connect to itself.

    Streamlit needs an "event loop", and Windows sets one up by opening a
    connection from this computer to this computer (127.0.0.1).
    """

    def connect(self, address):
        if address[0] not in ("127.0.0.1", "::1"):
            raise RuntimeError("A test tried to use the network.")
        return REAL_CONNECT(self, address)

    monkeypatch.setattr(socket.socket, "connect", connect)


def test_internet_is_still_blocked():
    with socket.socket() as connection, pytest.raises(RuntimeError, match="network"):
        connection.connect(("192.0.2.1", 443))  # an address reserved for examples


def example(name):
    return load_production_data(PROJECT / "data" / EXAMPLES[name])


def cards(dashboard):
    every = [*dashboard.summary, *(card for section in dashboard.sections for card in section.cards)]
    return {card.label: card for card in every}


def shift(station, units=400, downtime=60, cycle=50, scrapped=0):
    return {
        "shift": "Day",
        "station": station,
        "planned_minutes": 480,
        "downtime_minutes": downtime,
        "downtime_reason": "Fault",
        "ideal_cycle_time_sec": 45,
        "actual_cycle_time_sec": cycle,
        "units_produced": units,
        "units_scrapped": scrapped,
    }


# --- What to show ------------------------------------------------------------


def test_executive_summary():
    dashboard = build_dashboard(example("Typical week"), SEQUENCE)
    shown = cards(dashboard)
    assert dashboard.status == "found"
    assert shown["Likely bottleneck"].value == "Welding"
    assert shown["Estimated effective capacity"].value == "59.8"
    assert shown["Next constraint"].value == "Painting"
    assert "76.8" in shown["Next constraint"].description


def test_tied_bottlenecks_are_all_shown():
    dashboard = build_dashboard(example("Two tied bottlenecks"), SEQUENCE)
    assert cards(dashboard)["Likely bottlenecks (tied)"].value == "Welding and Painting"
    titles = [section.title for section in dashboard.sections]
    assert "Bottleneck health: Welding" in titles
    assert "Bottleneck health: Painting" in titles


def test_finished_units_come_from_the_last_station_in_the_sequence():
    data = example("Typical week")
    shown = cards(build_dashboard(data, SEQUENCE))
    assert shown["Finished good units"].value == "4,453"  # Packaging: 4,470 made - 17 scrapped
    assert "Packaging" in shown["Finished good units"].description

    # Neither the order of the rows nor the last name in the file decides it.
    shuffled = data.sample(frac=1, random_state=1)
    assert cards(build_dashboard(shuffled, SEQUENCE))["Finished good units"].value == "4,453"
    reversed_line = cards(build_dashboard(data, SEQUENCE[::-1]))
    assert reversed_line["Finished good units"].value == "4,854"  # Cutting: 4,916 - 62


@pytest.mark.parametrize("sequence, reason", [
    (None, "no production sequence"), (["A", "B", "Last"], "no rows for Last"),
])
def test_finished_units_are_not_guessed(sequence, reason):
    shown = cards(build_dashboard(pd.DataFrame([shift("A"), shift("B")]), sequence))
    for label in ["Finished good units", "Actual output rate"]:
        assert shown[label].value == "Not available"
        assert reason in shown[label].description


def test_no_finished_units_is_zero_not_missing():
    data = pd.DataFrame([shift("A"), shift("B", units=0)])
    assert cards(build_dashboard(data, ["A", "B"]))["Finished good units"].value == "0"


def test_actual_output_and_estimated_capacity_are_kept_apart():
    dashboard = build_dashboard(example("Typical week"), SEQUENCE)
    shown = cards(dashboard)
    actual, estimate = shown["Actual output rate"], shown["Estimated effective capacity"]
    assert actual.value == "55.7"  # 4,453 good units / 80 planned hours
    assert actual.value != estimate.value
    assert actual.unit == estimate.unit  # so they can be compared
    assert "not what was actually produced" in estimate.description
    [section] = [item for item in dashboard.sections if item.title == "Actual production"]
    assert estimate not in section.cards


def test_station_downtime_is_not_presented_as_line_downtime():
    shown = cards(build_dashboard(example("Typical week"), SEQUENCE))
    station = shown["Cumulative station downtime"]
    assert (station.value, station.unit) == ("1,500", "station-minutes")
    assert "not how long the line was stopped" in station.description
    assert shown["Share of planned station time"].value == "6.2%"
    assert shown["Production-line downtime"].value == "Not recorded"
    assert "not when" in shown["Production-line downtime"].description


@pytest.mark.parametrize("name", ["Two stations missing", "Not enough data"])
def test_withheld_ranking_names_no_bottleneck(name):
    dashboard = build_dashboard(example(name), SEQUENCE)
    assert dashboard.status == "withheld"
    assert dashboard.summary == []
    assert not any("Bottleneck" in section.title for section in dashboard.sections)
    assert not any(card.highlight for card in cards(dashboard).values())
    assert dashboard.withheld["next_steps"]
    assert "Compare" not in cards(dashboard)["Actual output rate"].description


def test_all_tied_and_single_station_name_no_bottleneck():
    tied = build_dashboard(pd.DataFrame([shift("A"), shift("B")]), ["A", "B"])
    assert cards(tied)["Likely bottleneck"].value == "No single bottleneck"
    single = build_dashboard(pd.DataFrame([shift("A")]), ["A"])
    assert cards(single)["Likely bottleneck"].value == "None named"


@pytest.mark.parametrize("cycle, words", [
    (45, "matches the ideal"), (36, "20.0% shorter"), (54, "20.0% longer"),
])
def test_cycle_time_is_described_in_the_right_direction(cycle, words):
    data = pd.DataFrame([shift("A", cycle=cycle), shift("B", cycle=20)])
    assert words in cards(build_dashboard(data, ["A", "B"]))["Cycle time"].description


def test_every_card_has_a_description():
    for name in EXAMPLES:
        if name != "File with errors":
            for card in cards(build_dashboard(example(name), SEQUENCE)).values():
                assert len(card.description) > 20, card.label


def test_dashboard_and_command_line_agree():
    for name in ["Typical week", "Slow painting station", "Two tied bottlenecks"]:
        path = PROJECT / "data" / EXAMPLES[name]
        result = subprocess.run(
            [sys.executable, PROJECT / "main.py", path], capture_output=True, text=True
        )
        card = build_dashboard(example(name), SEQUENCE).summary[0]
        assert f"{card.label}: {card.value}" in result.stdout


# --- Uploads -----------------------------------------------------------------


def test_upload_uses_the_same_rules_as_the_command_line():
    path = PROJECT / "data" / "sample_production.csv"
    pd.testing.assert_frame_equal(load_upload(path.read_bytes()), load_production_data(path))

    invalid = PROJECT / "data" / "example_invalid.csv"
    with pytest.raises(DataValidationError) as from_upload:
        load_upload(invalid.read_bytes())
    with pytest.raises(DataValidationError) as from_disk:
        load_production_data(invalid)
    assert str(from_upload.value) == str(from_disk.value)


@pytest.mark.parametrize("content", [b"", b"\xff\xfe\x00\x01", b"a,b\n1,2\n", b"PK\x03\x04 excel"])
def test_unusable_uploads_are_rejected_clearly(content):
    with pytest.raises(DataValidationError):
        load_upload(content)


# --- The page ----------------------------------------------------------------


def open_page():
    page = AppTest.from_file(str(PROJECT / "app.py"), default_timeout=30).run()
    assert not page.exception
    return page


def text_of(page):
    return unescape(" ".join(item.proto.body for item in page.get("html")))


def test_page_opens_with_the_sample_data():
    page = open_page()
    text = text_of(page)
    assert "Welding" in text and "59.8" in text
    assert "Actual production" in text


@pytest.mark.parametrize("name", list(EXAMPLES))
def test_every_example_can_be_shown(name):
    page = open_page()
    page.sidebar.selectbox[0].select(name).run()
    assert not page.exception
    text = text_of(page)
    assert name in text
    if name == "File with errors":
        assert "This file was rejected" in text
        assert "Executive summary" not in text and "Actual production" not in text
        with pytest.raises(DataValidationError) as caught:
            example(name)
        for problem in caught.value.problems:  # every one, with its row and column
            assert f"<td>{problem.row}</td><td>{problem.column}</td><td>{problem.message}" in text
    elif name in ("Two stations missing", "Not enough data"):
        assert "Bottleneck ranking withheld" in text and "Next steps" in text
        assert "Likely bottleneck" not in text
    else:
        assert "Executive summary" in text


def test_changing_the_dataset_replaces_the_old_results():
    page = open_page()
    page.sidebar.selectbox[0].select("Slow painting station").run()
    assert "52.9" in text_of(page)
    assert "59.8" not in text_of(page)


def upload(page, content):
    page.sidebar.radio[0].set_value("Upload my own CSV").run()
    page.sidebar.file_uploader[0].upload("mine.csv", content, "text/csv").run()
    assert not page.exception
    return page


def test_upload_on_the_page():
    page = open_page()
    page.sidebar.radio[0].set_value("Upload my own CSV").run()
    assert "Choose a CSV file" in text_of(page)
    assert "Welding" not in text_of(page)

    content = (PROJECT / "data" / "example_painting_bottleneck.csv").read_bytes()
    text = text_of(upload(open_page(), content))
    assert "Uploaded file: mine.csv" in text and "52.9" in text


def test_names_in_a_file_cannot_add_code_to_the_page():
    attack = "<img src=x onerror=alert(1)>"
    content = (PROJECT / "data" / "sample_production.csv").read_text(encoding="utf-8")
    page = upload(open_page(), content.replace("Welding", attack).encode())
    raw = " ".join(item.proto.body for item in page.get("html"))
    assert "<img" not in raw
    assert "&lt;img" in raw


def test_page_never_touches_the_ai_or_the_key(monkeypatch):
    """Step 6.1 has no AI. A separate program shows the package is not even loaded."""
    code = (
        "import sys; from streamlit.testing.v1 import AppTest; "
        "page = AppTest.from_file('app.py', default_timeout=30).run(); "
        "assert not page.exception; assert 'fake-key-value' not in str(page); "
        "sys.exit('anthropic' in sys.modules)"
    )
    monkeypatch.setenv("BOTTLENECK_ANTHROPIC_API_KEY", "fake-key-value")
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, cwd=PROJECT)
    assert result.returncode == 0, result.stderr


def test_private_local_settings():
    settings = tomllib.loads((PROJECT / ".streamlit" / "config.toml").read_text(encoding="utf-8"))
    assert settings["server"]["address"] == "localhost"
    assert settings["browser"]["gatherUsageStats"] is False
    assert settings["client"]["showErrorDetails"] == "none"
    assert "secrets.toml" in (PROJECT / ".gitignore").read_text(encoding="utf-8")


def test_broken_sequence_file_is_explained(monkeypatch, tmp_path):
    broken = tmp_path / "sequence.json"
    broken.write_text(json.dumps({"wrong": []}), encoding="utf-8")
    monkeypatch.setattr("bottleneck_agent.sequence.Path", lambda path: broken)
    text = text_of(open_page())
    assert "production sequence file cannot be used" in text
    assert "Executive summary" not in text
