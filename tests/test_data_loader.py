"""Check each validation rule by breaking one thing at a time in a valid row.

tmp_path is provided by pytest: a temporary folder, new for each test.
"""

import math

import pytest

from bottleneck_agent.data_loader import load_production_data
from bottleneck_agent.validation import REQUIRED_COLUMNS, DataValidationError

HEADER = ",".join(REQUIRED_COLUMNS)
VALID = {
    "date": "2026-01-05",
    "shift": "Day",
    "station": "A",
    "planned_minutes": "480",
    "downtime_minutes": "60",
    "downtime_reason": "Fault",
    "ideal_cycle_time_sec": "45",
    "actual_cycle_time_sec": "50",
    "units_produced": "480",
    "units_scrapped": "24",
}


def line(**changes):
    return ",".join({**VALID, **changes}.values())


def load(tmp_path, *lines, header=HEADER):
    path = tmp_path / "test.csv"
    path.write_text("\n".join([header, *lines]) + "\n", encoding="utf-8")
    return load_production_data(path)


def problems_in(tmp_path, *lines, header=HEADER):
    """Load a file that should be rejected; return [(row, column), ...]."""
    with pytest.raises(DataValidationError) as caught:
        load(tmp_path, *lines, header=header)
    assert all(problem.message for problem in caught.value.problems)
    return [(problem.row, problem.column) for problem in caught.value.problems]


def test_valid_file_loads_as_numbers(tmp_path):
    data = load(tmp_path, line(), line(shift="Night"))
    assert len(data) == 2
    assert data["planned_minutes"].sum() == 960


@pytest.mark.parametrize("column", REQUIRED_COLUMNS)
def test_missing_value_in_any_column(tmp_path, column):
    assert problems_in(tmp_path, line(**{column: ""})) == [(2, column)]


@pytest.mark.parametrize(
    "column, value",
    [
        ("planned_minutes", "-480"),
        ("downtime_minutes", "-1"),
        ("ideal_cycle_time_sec", "-45"),
        ("actual_cycle_time_sec", "-50"),
        ("units_produced", "-480"),
        ("units_scrapped", "-24"),
        ("planned_minutes", "0"),
        ("ideal_cycle_time_sec", "0"),
        ("actual_cycle_time_sec", "0"),
        ("units_produced", "inf"),
        ("downtime_minutes", "-inf"),
        ("actual_cycle_time_sec", "nan"),
        ("planned_minutes", "1e999"),  # too large to store, so it becomes infinity
        ("planned_minutes", "480 min"),
        ("units_produced", "4_80"),
        ("units_produced", "480.5"),
        ("downtime_minutes", "481"),  # longer than the shift
        ("downtime_minutes", "480"),  # whole shift, yet units were produced
        ("units_scrapped", "481"),  # more than were produced
    ],
)
def test_bad_value_is_reported_once_in_the_right_place(tmp_path, column, value):
    assert problems_in(tmp_path, line(**{column: value})) == [(2, column)]


def test_limits_themselves_are_allowed(tmp_path):
    load(tmp_path, line(units_scrapped="480"))
    load(tmp_path, line(downtime_minutes="0"))


def test_duplicate_points_to_both_rows(tmp_path):
    lines = [line(), line(shift="Night"), line(shift=" day ", units_produced="100")]
    with pytest.raises(DataValidationError, match="Row 4.*Duplicate of row 2"):
        load(tmp_path, *lines)


def test_every_problem_is_reported_in_row_order(tmp_path):
    found = problems_in(
        tmp_path,
        line(planned_minutes="abc", units_scrapped="-1"),
        line(shift="Night"),
        line(date="2026-01-06", downtime_minutes="999", units_scrapped="999"),
        line(shift="Night"),
    )
    assert found == [
        (2, "planned_minutes"),
        (2, "units_scrapped"),
        (4, "downtime_minutes"),
        (4, "units_scrapped"),
        (5, "date + shift + station"),
    ]


def test_missing_column_does_not_hide_other_problems(tmp_path):
    header = HEADER.replace(",units_scrapped", "")
    row = line(planned_minutes="-1").rsplit(",", 1)[0]
    assert problems_in(tmp_path, row, header=header) == [
        (1, "units_scrapped"),
        (2, "planned_minutes"),
    ]


def test_repeated_column(tmp_path):
    header = HEADER + ",station"
    assert problems_in(tmp_path, line() + ",A", header=header) == [(1, "station")]


def test_wrong_number_of_values_and_empty_rows(tmp_path):
    found = problems_in(tmp_path, line() + ",extra", "," * 9)
    assert found == [(2, "all columns"), (3, "all columns")]


def test_blank_lines_are_ignored_but_still_counted(tmp_path):
    assert problems_in(tmp_path, line(), "", line(shift="Night", station="")) == [(4, "station")]


def test_files_without_data(tmp_path):
    assert problems_in(tmp_path) == [(None, "all columns")]
    assert problems_in(tmp_path, header="") == [(None, "header")]


def test_file_saved_in_an_unreadable_encoding(tmp_path):
    path = tmp_path / "test.csv"
    path.write_bytes((HEADER + "\n" + line(station="Café")).encode("cp1252"))
    with pytest.raises(DataValidationError, match="CSV UTF-8"):
        load_production_data(path)


def test_zero_production_shift_is_accepted_with_blank_cycle_time(tmp_path):
    data = load(tmp_path, line(units_produced="0", units_scrapped="0", actual_cycle_time_sec=""))
    assert math.isnan(data.loc[0, "actual_cycle_time_sec"])
    assert data.loc[0, "planned_minutes"] == 480
    assert data.loc[0, "downtime_minutes"] == 60


def test_zero_production_can_be_down_all_shift(tmp_path):
    load(tmp_path, line(units_produced="0", units_scrapped="0", downtime_minutes="480"))


def test_zero_production_with_scrap_is_rejected(tmp_path):
    row = line(units_produced="0", units_scrapped="1")
    assert problems_in(tmp_path, row) == [(2, "units_scrapped")]


def test_no_downtime_needs_no_reason(tmp_path):
    load(tmp_path, line(downtime_minutes="0", downtime_reason=""))


# Impossible production. The valid row has 420 min of run time at 50 s per unit:
# 420 x 60 / 50 = 504 units possible, and 504 x 1.05 + 1 = 530.2 with tolerance.


@pytest.mark.parametrize("units", ["504", "505", "530"])
def test_production_within_tolerance_is_accepted(tmp_path, units):
    load(tmp_path, line(units_produced=units))


@pytest.mark.parametrize("units", ["531", "5000"])
def test_impossible_production_is_rejected(tmp_path, units):
    assert problems_in(tmp_path, line(units_produced=units)) == [(2, "units_produced")]


def test_impossible_production_message_shows_the_numbers(tmp_path):
    with pytest.raises(DataValidationError, match="420 min of run time at 50 s.*about 504"):
        load(tmp_path, line(units_produced="5000"))


@pytest.mark.parametrize(
    "changes",
    [
        {"downtime_minutes": "240"},  # only 288 units possible
        {"planned_minutes": "240"},  # only 216 units possible
        {"actual_cycle_time_sec": "100"},  # only 252 units possible
    ],
)
def test_limit_depends_on_run_time_and_cycle_time(tmp_path, changes):
    # 480 units is fine in the valid row, but not after any of these changes.
    assert problems_in(tmp_path, line(**changes)) == [(2, "units_produced")]


def test_rounded_cycle_time_does_not_cause_a_false_rejection(tmp_path):
    # A true 25.5 s cycle allows 988 units in 420 min. Recorded as 26 s, the
    # calculated maximum is only 969.
    load(tmp_path, line(actual_cycle_time_sec="26", units_produced="988"))


def test_part_in_progress_at_the_start_of_a_short_run(tmp_path):
    # 10 min of run time and an 11 min cycle: finishing one unit is plausible.
    short = {"planned_minutes": "10", "downtime_minutes": "0", "units_scrapped": "0"}
    slow = {**short, "actual_cycle_time_sec": "660"}
    load(tmp_path, line(**slow, units_produced="1"))
    assert problems_in(tmp_path, line(**slow, units_produced="3")) == [(2, "units_produced")]


def test_limit_uses_actual_not_ideal_cycle_time(tmp_path):
    # 540 units would fit at the ideal 45 s, but not at the actual 50 s.
    assert problems_in(tmp_path, line(units_produced="540")) == [(2, "units_produced")]
