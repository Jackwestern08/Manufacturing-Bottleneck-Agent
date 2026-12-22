"""Run the whole app on the example files, as a user would."""

import subprocess
import sys
from pathlib import Path

PROJECT = Path(__file__).parent.parent


def run_app(file_name):
    return subprocess.run(
        [sys.executable, PROJECT / "main.py", PROJECT / "data" / file_name],
        capture_output=True,
        text=True,
    )


def test_valid_file_is_ranked():
    result = run_app("sample_production.csv")
    assert result.returncode == 0
    assert "Likely bottleneck: Welding" in result.stdout
    assert "n/a" not in result.stdout


def test_invalid_file_is_rejected_without_any_metrics():
    result = run_app("example_invalid.csv")
    assert result.returncode == 1
    assert "Row 3, downtime_minutes" in result.stderr
    assert result.stdout == ""
    assert "Traceback" not in result.stderr


def test_insufficient_data_shows_metrics_but_no_bottleneck():
    result = run_app("example_insufficient.csv")
    assert result.returncode == 0
    assert "ranking withheld" in result.stdout
    assert "n/a" in result.stdout
    assert "nan" not in result.stdout.lower()
    assert "Likely bottleneck" not in result.stdout


def test_file_that_does_not_exist():
    result = run_app("no_such_file.csv")
    assert result.returncode == 1
    assert "Could not open" in result.stderr
    assert "Traceback" not in result.stderr
