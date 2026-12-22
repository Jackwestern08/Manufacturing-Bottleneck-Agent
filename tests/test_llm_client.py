"""Test the Claude translator with simulated API replies. Nothing is sent or billed.

The real Anthropic package builds each request, but it is given a stand-in for
the internet connection (MockTransport) that returns prepared replies.
"""

import json
import subprocess
import sys
from pathlib import Path

import anthropic
import httpx2
import pytest

import main
from bottleneck_agent import llm_client
from bottleneck_agent.agent import run_agent
from bottleneck_agent.data_loader import load_production_data
from bottleneck_agent.llm_client import KEY_NAME, ClaudeModel, SetupError, cost_usd, read_api_key

PROJECT = Path(__file__).parent.parent
SAMPLE = PROJECT / "data" / "sample_production.csv"
DATA = load_production_data(SAMPLE)
FAKE_KEY = "sk-ant-not-a-real-key"


def reply(content, stop_reason, tokens_in=2000, tokens_out=300):
    """A successful API reply, in the shape the real API uses."""
    return httpx2.Response(
        200,
        json={
            "id": "msg_test",
            "type": "message",
            "role": "assistant",
            "model": llm_client.MODEL,
            "content": content,
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": {"input_tokens": tokens_in, "output_tokens": tokens_out},
        },
    )


def asks_for(name, call_id="call_1", **arguments):
    thinking = {"type": "thinking", "thinking": "", "signature": "signed"}
    call = {"type": "tool_use", "id": call_id, "name": name, "input": arguments}
    return reply([thinking, call], "tool_use")


def answers(stations=("Welding",), value=59.79, **usage):
    form = {
        "bottleneck_stations": list(stations),
        "evidence": [
            {
                "station": "Welding",
                "metric": "capacity_per_hour",
                "detail": "",
                "value": value,
                "meaning": "The lowest on the line.",
            }
        ],
        "suggestions": ["Review the wire feed."],
        "limitations": "Averages hide changes between shifts.",
    }
    return reply([{"type": "text", "text": json.dumps(form)}], "end_turn", **usage)


def error(status, message="Something went wrong"):
    # This header is how the API asks for a retry, so it is the strictest test.
    return httpx2.Response(
        status,
        headers={"x-should-retry": "true"},
        json={"type": "error", "error": {"type": "api_error", "message": message}},
    )


class FakeInternet:
    """Returns prepared replies in order and records what was sent."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []

    def handle(self, request):
        self.requests.append(request)
        result = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(result, Exception):
            raise result
        return result

    def body(self, index):
        return json.loads(self.requests[index].content)

    def client(self):
        return anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(self.handle))


def investigate(*replies, **options):
    internet = FakeInternet(*replies)
    model = ClaudeModel(FAKE_KEY, http_client=internet.client(), **options)
    return run_agent(model, DATA), model, internet


# --- The conversation -------------------------------------------------------


def test_full_investigation():
    result, model, internet = investigate(
        asks_for("find_bottleneck", "call_a"),
        asks_for("get_quality", "call_b", station="Welding"),
        answers(),
    )
    assert [step.tool_call.name for step in result.steps] == ["find_bottleneck", "get_quality"]
    assert json.loads(result.answer)["bottleneck_stations"] == ["Welding"]
    assert model.calls == len(internet.requests) == 3


def test_request_settings():
    _, _, internet = investigate(answers())
    body = internet.body(0)
    assert body["model"] == "claude-haiku-5-5"
    assert body["max_tokens"] == 4000
    assert body["tool_choice"]["disable_parallel_tool_use"] is True
    assert len(body["tools"]) == 5
    assert all(tool["strict"] for tool in body["tools"])
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert internet.requests[0].url.host == "api.anthropic.com"


def test_history_is_sent_back_with_thinking_and_matching_ids():
    _, _, internet = investigate(asks_for("find_bottleneck", "call_a"), answers())
    question, assistant, result = internet.body(1)["messages"]
    assert question["role"] == "user"
    assert assistant["content"][0] == {"type": "thinking", "thinking": "", "signature": "signed"}
    assert assistant["content"][1]["id"] == "call_a"
    assert result["content"][0]["tool_use_id"] == "call_a"
    assert result["content"][0]["is_error"] is False
    assert json.loads(result["content"][0]["content"])["lowest_capacity_stations"] == ["Welding"]


def test_tool_errors_are_sent_back_as_errors():
    result, _, internet = investigate(asks_for("get_quality", station="Nowhere"), answers())
    sent = internet.body(1)["messages"][-1]["content"][0]
    assert sent["is_error"] is True
    assert "Unknown station" in sent["content"]
    assert result.answer is not None


def test_unapproved_tool_is_refused_even_from_the_real_model():
    result, _, _ = investigate(asks_for("delete_files"), answers())
    assert result.steps[0].outcome["ok"] is False


def test_empty_reply_gets_a_reminder():
    result, _, internet = investigate(reply([], "end_turn"), answers())
    assert "empty" in internet.body(1)["messages"][-1]["content"]
    assert result.answer is not None


def test_step_limit_still_applies():
    result, model, _ = investigate(asks_for("find_bottleneck"))
    assert result.answer is None
    assert model.calls == 10


# --- Failures ---------------------------------------------------------------


@pytest.mark.parametrize(
    "failure, message",
    [
        (error(401), "key was not accepted"),
        (error(403), "permission"),
        (error(429), "limiting requests"),
        (error(400, "Your credit balance is too low"), "credit balance is too low"),
        (error(408), "rejected the request"),
        (error(500), "error 500"),
        (error(529), "error 529"),
        (httpx2.ConnectError("offline"), "internet connection"),
        (httpx2.ReadTimeout("slow"), "no reply arrived"),
        (reply([], "max_tokens"), "cut off"),
        (reply([], "refusal"), "declined"),
        (reply([], "schema_enforcement_failed"), "required format"),
        (reply([], "something_new"), "unexpected stop"),
    ],
)
def test_failures_stop_cleanly_and_are_never_retried(failure, message):
    result, model, internet = investigate(failure)
    assert len(internet.requests) == 1  # one attempt only
    assert result.answer is None
    assert message in result.problem
    assert FAKE_KEY not in result.problem


def test_tool_call_in_a_cut_off_reply_is_not_run():
    call = {"type": "tool_use", "id": "x", "name": "find_bottleneck", "input": {}}
    result, _, _ = investigate(reply([call], "max_tokens"))
    assert result.steps == []


def test_key_is_hidden_if_an_error_repeats_it():
    result, _, _ = investigate(error(400, f"Bad key {FAKE_KEY}"))
    assert FAKE_KEY not in result.problem


def test_failed_call_that_might_be_billed_is_mentioned():
    _, model, _ = investigate(httpx2.ReadTimeout("slow"))
    assert "may also be billed" in model.usage_summary()


# --- Cost -------------------------------------------------------------------


def test_cost_formula():
    assert cost_usd(1_000_000 // 10, 0) == pytest.approx(0.01)
    assert cost_usd(0, 1_000_000) == pytest.approx(0.50)
    # Above 100,000 input tokens, both prices are five times higher.
    assert cost_usd(200_000, 1000) == pytest.approx(0.10 + 0.0025)


def test_usage_is_added_up():
    _, model, _ = investigate(asks_for("find_bottleneck"), answers(tokens_in=3000, tokens_out=500))
    assert (model.input_tokens, model.output_tokens) == (5000, 800)
    assert model.spent_usd == pytest.approx(0.0009)
    assert "$0.0009 (limit $0.05)" in model.usage_summary()


def test_nothing_is_sent_if_the_first_call_could_pass_the_limit():
    result, model, internet = investigate(answers(), max_cost_usd=0.001)
    assert internet.requests == []
    assert model.spent_usd == 0
    assert "limit" in result.problem


def test_expensive_replies_stop_before_the_limit_is_passed():
    # Each reply uses the maximum output and reports a large prompt.
    call = {"type": "tool_use", "id": "x", "name": "find_bottleneck", "input": {}}
    result, model, internet = investigate(
        reply([call], "tool_use", tokens_in=90_000, tokens_out=4000)
    )
    assert "limit" in result.problem
    assert 0 < model.spent_usd <= llm_client.MAX_COST_USD
    assert len(internet.requests) < 10


# --- The key and the command line -------------------------------------------


@pytest.mark.parametrize("value", ["", "   ", "my-password", "sk-ant-has space", "sk-ant-\u201c"])
def test_missing_or_malformed_key(monkeypatch, value):
    monkeypatch.setenv(KEY_NAME, value)
    with pytest.raises(SetupError) as caught:
        read_api_key()
    assert KEY_NAME in str(caught.value)
    if value.strip():
        assert value not in str(caught.value)


def test_standard_key_name_is_ignored(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    with pytest.raises(SetupError):
        read_api_key()


def test_other_settings_cannot_redirect_the_key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://example.com")
    _, _, internet = investigate(answers())
    assert internet.requests[0].url.host == "api.anthropic.com"
    assert internet.requests[0].headers["authorization"] == f"Bearer {FAKE_KEY}"


def run_main(monkeypatch, capsys, *replies):
    """Run main.py --real-ai inside this test, with simulated replies."""
    internet = FakeInternet(*replies)
    monkeypatch.setenv(KEY_NAME, FAKE_KEY)
    monkeypatch.setattr(sys, "argv", ["main.py", str(SAMPLE), "--investigate", "--real-ai"])
    monkeypatch.setattr(
        llm_client,
        "ClaudeModel",
        lambda key: ClaudeModel(key, http_client=internet.client()),
    )
    main.main()
    return capsys.readouterr().out


def test_real_ai_report(monkeypatch, capsys):
    output = run_main(monkeypatch, capsys, asks_for("find_bottleneck"), answers())
    assert "REAL AI" in output
    assert "SIMULATED" not in output
    assert "Tool request: find_bottleneck()" in output
    assert "agrees with Python" in output
    assert "[ok]    Welding capacity_per_hour = 59.79" in output
    assert "Estimated cost: $" in output
    assert FAKE_KEY not in output


def test_real_ai_wrong_answer_is_overruled(monkeypatch, capsys):
    output = run_main(monkeypatch, capsys, answers(stations=["Painting"], value=76.83))
    assert "Welding, at 59.79 good units/hr" in output
    assert "DISAGREES WITH PYTHON" in output
    assert "[WRONG] Welding capacity_per_hour = 76.83" in output


@pytest.mark.parametrize("bad", [error(500), reply([{"type": "text", "text": "Hi"}], "end_turn")])
def test_real_ai_failure_still_shows_python_result_and_cost(monkeypatch, capsys, bad):
    output = run_main(monkeypatch, capsys, bad)
    assert "Welding, at 59.79 good units/hr" in output
    assert "Estimated cost: $" in output
    assert "AI's bottleneck" not in output


def run_script(*arguments):
    return subprocess.run([sys.executable, *arguments], capture_output=True, text=True, cwd=PROJECT)


def test_real_ai_without_a_key_explains_what_to_do():
    result = run_script("main.py", "--investigate", "--real-ai")
    assert result.returncode == 1
    assert KEY_NAME in result.stderr
    assert "Traceback" not in result.stderr


def test_real_ai_needs_investigate():
    assert run_script("main.py", "--real-ai").returncode == 2


def test_free_commands_never_load_the_ai_package():
    code = (
        "import sys, main; sys.argv = ['main.py', '--investigate']; main.main(); "
        "sys.exit('anthropic' in sys.modules)"
    )
    result = run_script("-c", code)
    assert result.returncode == 0
    assert "SIMULATED AI" in result.stdout
