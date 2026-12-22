"""Check the dashboard's AI section, above all that nobody can pay by accident.

No test contacts the internet: real AI runs use a made-up key and prepared replies.
"""

import functools
import json
import subprocess
import sys
import threading
import time

import pytest
from test_dashboard import (  # noqa: F401 (the last one is a fixture that runs by itself)
    PROJECT,
    SEQUENCE,
    example,
    open_page,
    text_of,
    only_this_computer,
)
from test_llm_client import FAKE_KEY, FakeInternet, answers, asks_for, error, reply

from bottleneck_agent import investigation, llm_client
from bottleneck_agent.answer_check import review_answer, visible_interpretation
from bottleneck_agent.dashboard import EXAMPLES, build_dashboard
from bottleneck_agent.investigation import Investigator, Spending, fingerprint

RANKED = ["Typical week", "Slow painting station", "Two tied bottlenecks"]
REAL = "Real AI: Claude Haiku 5.5 (paid)"
ONE_RUN = 2 * llm_client.cost_usd(2000, 300)  # two prepared replies


@pytest.fixture(autouse=True)
def investigator(monkeypatch):
    """Every test starts like a fresh launch, with nothing spent."""
    fresh = Investigator(Spending())
    monkeypatch.setattr(investigation, "_shared", fresh)
    monkeypatch.setattr(investigation, "SIMULATED_PAUSE_SEC", 0)
    return fresh


@pytest.fixture
def connect(monkeypatch):
    """Give the app a made-up key, and prepared replies instead of the internet."""
    original = llm_client.ClaudeModel

    def prepare(*replies, internet=FakeInternet):
        internet = internet(*replies)
        monkeypatch.setenv(llm_client.KEY_NAME, FAKE_KEY)
        connected = functools.partial(original, http_client=internet.client())
        monkeypatch.setattr(llm_client, "ClaudeModel", connected)
        return internet

    return prepare


def finish(investigator):
    for _ in range(1000):
        if investigator.current is None:
            return
        time.sleep(0.01)
    raise AssertionError("The investigation did not finish.")


def start(investigator, name="Typical week", real=False, ticket=None, sequence=SEQUENCE):
    ticket = len(investigator.runs) if ticket is None else ticket
    return investigator.start(example(name), sequence, name, real, ticket)


def button(page):
    [found] = [item for item in page.button if item.label == "Investigate"]
    return found


def choose_real(page, tick=True):
    [choice] = [item for item in page.main.radio]
    choice.set_value(REAL).run()
    if tick:
        page.checkbox[0].check().run()
    assert not page.exception
    return page


def click(page, investigator):
    button(page).click().run()
    finish(investigator)
    page.run()
    assert not page.exception
    return page


# --- Nothing starts by itself ------------------------------------------------


def test_opening_changing_and_refreshing_start_nothing(investigator, connect):
    internet = connect(answers())
    page = open_page()
    for name in EXAMPLES:
        page.sidebar.selectbox[0].select(name).run()
    page.sidebar.selectbox[0].select("Typical week").run()
    choose_real(page)
    page.run()
    open_page()
    assert investigator.runs == []
    assert internet.requests == []


def test_simulated_ai_is_the_default_and_never_uses_the_paid_client(investigator, monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("The paid client was used.")

    monkeypatch.setenv(llm_client.KEY_NAME, FAKE_KEY)
    monkeypatch.setattr(llm_client, "ClaudeModel", refuse)
    page = click(open_page(), investigator)
    [run] = investigator.runs
    assert not run.real and run.problem is None
    assert run.usage.calls == 0 and investigator.spending.spent_usd == 0
    assert "SIMULATED: fixed rules, not a real AI" in text_of(page)


def test_real_ai_needs_the_box_ticked(investigator, connect):
    internet = connect(answers())
    page = choose_real(open_page(), tick=False)
    assert button(page).disabled
    page.checkbox[0].check().run()
    assert not button(page).disabled
    assert internet.requests == []


def test_a_click_without_the_box_is_refused(investigator, connect):
    """Someone switches to real AI and clicks before the page can disable the button."""
    internet = connect(answers())
    page = open_page()
    [choice] = [item for item in page.main.radio]
    choice.set_value(REAL)
    button(page).click().run()
    assert "Tick the box" in text_of(page)
    assert investigator.runs == [] and internet.requests == []


def test_no_key_means_no_paid_run(investigator):
    page = choose_real(open_page(), tick=False)
    assert "No API key found" in text_of(page)
    assert button(page).disabled and not page.checkbox
    assert "No API key found" in start(investigator, real=True)
    assert investigator.runs == [] and investigator.spending.reserved_usd == 0


# --- Never paying twice ------------------------------------------------------


def test_one_click_is_one_investigation(investigator, connect):
    internet = connect(asks_for("find_bottleneck"), answers())
    page = click(choose_real(open_page()), investigator)
    for _ in range(3):  # what happens after any click elsewhere on the page
        page.run()
    open_page()  # a refresh, or another tab
    assert len(investigator.runs) == 1
    assert len(internet.requests) == 2
    assert investigator.spending.spent_usd == pytest.approx(ONE_RUN)


def test_the_box_clears_after_a_run(investigator, connect):
    connect(answers())
    page = click(choose_real(open_page()), investigator)
    assert page.checkbox[0].value is False
    assert button(page).disabled
    assert "already investigated this data" in text_of(page)


def test_the_box_clears_when_the_dataset_changes(investigator, connect):
    connect(answers())
    page = choose_real(open_page())
    page.sidebar.selectbox[0].select("Slow painting station").run()
    assert page.checkbox[0].value is False
    page.sidebar.selectbox[0].select("Typical week").run()
    assert page.checkbox[0].value is False


def test_a_second_click_on_the_same_button_is_refused(investigator, connect):
    internet = connect(answers())
    assert start(investigator, real=True, ticket=0) is None
    finish(investigator)
    assert "Nothing new was started" in start(investigator, real=True, ticket=0)
    assert len(internet.requests) == 1


def test_many_clicks_at_the_same_moment_start_one_run(investigator, connect):
    internet = connect(answers())
    together = threading.Barrier(12)
    results = []

    def press():
        together.wait()
        results.append(start(investigator, real=True, ticket=0))

    threads = [threading.Thread(target=press) for _ in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    finish(investigator)
    assert results.count(None) == 1
    assert len(internet.requests) == 1


def test_nothing_starts_or_stops_while_one_is_running(investigator, connect):
    waiting, go_on = threading.Event(), threading.Event()

    class SlowInternet(FakeInternet):
        def handle(self, request):
            waiting.set()
            go_on.wait(20)
            return super().handle(request)

    connect(asks_for("find_bottleneck"), answers(), internet=SlowInternet)

    page = choose_real(open_page())
    button(page).click().run()
    assert waiting.wait(20)
    try:
        assert button(page).disabled
        assert "already running" in start(investigator, real=True)
        # Clicking elsewhere and opening a second tab do not disturb it.
        page.sidebar.selectbox[0].select("Slow painting station").run()
        assert "Findings" not in text_of(page)
        assert button(open_page()).disabled
    finally:
        go_on.set()
    finish(investigator)
    [run] = investigator.runs
    assert run.review.agrees
    assert run.dataset.startswith("Example: Typical week")


# --- Spending limits ---------------------------------------------------------


def test_the_limits():
    assert investigation.RUN_LIMIT_USD == llm_client.MAX_COST_USD == 0.05
    assert investigation.LAUNCH_LIMIT_USD == 0.25


def test_five_full_price_runs_fit_and_a_sixth_does_not():
    spending = Spending()
    for _ in range(5):
        assert spending.reserve()
        spending.settle(0.05)
    assert not spending.reserve()
    assert spending.spent_usd == pytest.approx(0.25)


def test_two_runs_cannot_reserve_at_once():
    spending = Spending()
    assert spending.reserve()
    assert not spending.reserve()


def test_all_tabs_share_the_launch_limit(investigator, connect):
    internet = connect(answers())
    first, second = open_page(), open_page()
    click(choose_real(first), investigator)
    choose_real(second, tick=False)
    captions = " ".join(item.value for item in second.caption)
    assert f"{investigator.spending.spent_usd:.4f}" in captions

    investigator.spending.spent_usd = 0.2001
    second.run()
    assert "leaves no room" in text_of(second)
    assert button(second).disabled
    assert "no room" in start(investigator, real=True)
    assert len(internet.requests) == 1


def test_each_run_keeps_its_own_limit(investigator, connect):
    # This reply is so large that the next call could pass $0.05.
    internet = connect(asks_for("find_bottleneck"))
    big = reply(
        [{"type": "tool_use", "id": "a", "name": "find_bottleneck", "input": {}}],
        "tool_use",
        tokens_in=99_000,
        tokens_out=4000,
    )
    internet.replies = [big]
    start(investigator, real=True)
    finish(investigator)
    [run] = investigator.runs
    assert "could pass" in run.problem
    assert len(internet.requests) == 1
    assert run.usage.cost_usd < 0.05


def test_a_failed_call_counts_as_possibly_billed(investigator, connect):
    connect(error(500))
    start(investigator, real=True)
    finish(investigator)
    [run] = investigator.runs
    assert run.usage.unconfirmed_usd > 0
    assert investigator.spending.spent_usd == pytest.approx(run.usage.unconfirmed_usd)
    assert investigator.spending.reserved_usd == 0


def test_an_unexpected_error_counts_as_the_full_limit(investigator, connect, monkeypatch):
    connect(answers())

    def break_down(*args, **kwargs):
        raise RuntimeError(f"private detail {FAKE_KEY}")

    monkeypatch.setattr(investigation, "run_agent", break_down)
    start(investigator, real=True)
    finish(investigator)
    assert investigator.spending.spent_usd == pytest.approx(0.05)
    assert "RuntimeError" in investigator.runs[0].problem
    assert FAKE_KEY not in investigator.runs[0].problem


def test_the_total_survives_a_source_file_reload():
    code = (
        "import importlib; from bottleneck_agent import investigation as i; "
        "i.shared_investigator().spending.settle(0.2); importlib.reload(i); "
        "assert i.shared_investigator().spending.spent_usd == 0.2"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, cwd=PROJECT)
    assert result.returncode == 0, result.stderr


# --- Results belong to one dataset -------------------------------------------


def test_results_disappear_with_their_dataset_and_return_free(investigator, connect):
    internet = connect(answers())
    page = click(choose_real(open_page()), investigator)
    assert "Findings" in text_of(page)

    page.sidebar.selectbox[0].select("Slow painting station").run()
    assert "Findings" not in text_of(page)
    assert "Review the wire feed" not in text_of(page)

    page.sidebar.selectbox[0].select("Typical week").run()
    assert "Findings" in text_of(page)
    assert len(internet.requests) == 1


def test_any_change_to_the_data_or_sequence_changes_the_fingerprint():
    data = example("Typical week")
    code = fingerprint(data, SEQUENCE)
    changed = data.copy()
    changed.loc[0, "units_scrapped"] += 1
    assert fingerprint(data.copy(), SEQUENCE) == code
    assert fingerprint(changed, SEQUENCE) != code
    assert fingerprint(data, SEQUENCE[::-1]) != code
    assert fingerprint(data, None) != code


@pytest.mark.parametrize("name", ["Two stations missing", "Not enough data"])
def test_withheld_data_never_reaches_an_ai(investigator, connect, name):
    internet = connect(answers())
    page = open_page()
    page.sidebar.selectbox[0].select(name).run()
    assert "AI investigation is not available" in text_of(page)
    assert not page.button
    for real in (True, False):
        assert "no AI was contacted" in start(investigator, name, real)
    assert investigator.runs == [] and internet.requests == []


# --- What is shown -----------------------------------------------------------


@pytest.mark.parametrize("name", [*RANKED, "Night shift with no production"])
def test_simulated_findings_pass_every_check(investigator, name):
    assert start(investigator, name) is None
    finish(investigator)
    [run] = investigator.runs
    review = run.review
    assert review.agrees and review.claims and review.comparisons
    assert all(claim.problem is None for claim in review.claims)
    assert all(finding.status == "ok" for finding in review.comparisons)
    shown = visible_interpretation(review)
    assert shown.suggestions and not review.loose_numbers
    assert "[unchecked" not in " ".join([*shown.suggestions, *(text for _, text in shown.comments)])


def test_page_keeps_verified_results_apart_from_ai_wording(investigator):
    text = text_of(click(open_page(), investigator))
    parts = ["Findings", "PYTHON VERIFICATION", "Recommended checks", "NOT VERIFIED"]
    places = [text.index(part) for part in parts]
    assert places == sorted(places)
    assert text.index("Watch the next stop recorded as") > places[-1]


def test_history_is_shared_and_lists_every_run(investigator):
    page = click(open_page(), investigator)
    page.sidebar.selectbox[0].select("Slow painting station").run()
    click(page, investigator)
    other_tab = open_page()
    assert "Investigation history (2)" in [item.label for item in other_tab.expander]
    assert "1. Simulated AI" in text_of(other_tab) and "2. Simulated AI" in text_of(other_tab)


def test_usage_and_cost_are_shown(investigator, connect):
    connect(asks_for("find_bottleneck"), answers())
    text = text_of(click(choose_real(open_page()), investigator))
    assert "4,000" in text and "600" in text  # tokens sent and received
    assert f"${ONE_RUN:.4f}" in text


def test_a_wrong_answer_is_marked_and_its_suggestions_hidden(investigator, connect):
    connect(answers(stations=("Painting",), value=12.5))
    text = text_of(click(choose_real(open_page()), investigator))
    assert "DISAGREES with Python" in text and "WRONG" in text
    assert "Suggestions are hidden" in text
    assert "Review the wire feed" not in text


def test_ai_words_cannot_add_code_and_the_key_never_appears(investigator, connect):
    form = {
        "bottleneck_stations": ["Welding"],
        "evidence": [],
        "comparisons": [],
        "suggestions": ["<img src=x onerror=alert(1)>"],
        "limitations": "<script>bad()</script>",
    }
    connect(reply([{"type": "text", "text": json.dumps(form)}], "end_turn"))
    page = click(choose_real(open_page()), investigator)
    raw = " ".join(item.proto.body for item in page.get("html"))
    assert "&lt;img" in raw and "<img" not in raw and "<script" not in raw
    everything = raw + str(page) + str(investigator.runs)
    assert FAKE_KEY not in everything


def test_an_unreadable_answer_gives_no_conclusion(investigator, connect):
    connect(reply([{"type": "text", "text": "Welding, I think."}], "end_turn"))
    text = text_of(click(choose_real(open_page()), investigator))
    assert "not in the required format" in text
    assert "Welding, I think" not in text
    assert investigator.spending.spent_usd > 0  # it was still billed


def test_no_ai_wording_may_be_shown_for_withheld_data():
    data = example("Not enough data")
    form = {
        "bottleneck_stations": ["Welding"],
        "evidence": [],
        "suggestions": ["Fix Welding."],
        "limitations": "",
    }
    assert visible_interpretation(review_answer(data, json.dumps(form), SEQUENCE)) is None


# --- Python's recommendations ------------------------------------------------


def test_recommendations_start_with_the_largest_gain():
    items = build_dashboard(example("Typical week"), SEQUENCE).recommendations
    assert len(items) == 3
    assert 'recorded as "Wire feed jam"' in items[0].action
    assert "+8.4 without any downtime" in items[0].gain and "+3.0" in items[0].gain
    assert "cause" not in " ".join(item.action + item.basis for item in items)


def test_tied_recommendations_promise_no_gain_alone():
    items = build_dashboard(example("Two tied bottlenecks"), SEQUENCE).recommendations
    assert {item.station for item in items} == {"Welding", "Painting"}
    assert {item.gain for item in items} == {"None unless every tied station improves"}


def test_withheld_data_has_no_recommendations():
    assert build_dashboard(example("Not enough data"), SEQUENCE).recommendations == []
