"""A free, offline stand-in for an AI model. IT IS NOT AI.

It follows fixed if-rules, so the agent loop and tools can be built and tested
without paying for a model. Like a real model, it sees only the messages it is
given: every station name and number in its answer comes from a tool result.
"""

from bottleneck_agent.agent import ModelReply, ToolCall
from bottleneck_agent.completeness import format_withheld

SIMULATION_NOTICE = (
    "*** SIMULATED AI ***\n"
    "This investigation follows fixed rules written in Python. No real AI model is used."
)

DETAIL_TOOLS = ["get_downtime", "get_cycle_times", "get_quality"]

# Three detail tools for two stations is six steps. With the first two tools
# and the answer that makes nine, which fits inside the 10-step limit.
MAX_DETAILED_STATIONS = 2


class FakeModel:
    def next_reply(self, messages: list[dict], tools: list[dict]) -> ModelReply:
        outcomes = _outcomes_so_far(messages)

        for name in ["get_station_metrics", "find_bottleneck"]:
            if (name, None) not in outcomes:
                return ModelReply(tool_call=ToolCall(name))

        ranking = outcomes[("find_bottleneck", None)]
        if not ranking["ok"]:
            return _answer("The ranking could not be calculated, so no bottleneck is named.",
                           f"Tool error: {ranking['error']}")

        found = ranking["result"]
        if found["status"] == "withheld":
            return _answer("No bottleneck is named, because there is not enough data.",
                           format_withheld(found))
        capacity = f"{found['capacity_per_hour']:.2f} good units/hr"
        if found["status"] == "single_station":
            return _answer(f"The data has only one station, {found['lowest_capacity_stations'][0]} "
                           f"({capacity}), so there is nothing to compare it with.")
        if found["status"] == "all_tied":
            return _answer(f"There is no single bottleneck: all stations are tied at {capacity}.")

        stations = found["lowest_capacity_stations"]
        for station in stations[:MAX_DETAILED_STATIONS]:
            for name in DETAIL_TOOLS:
                if (name, station) not in outcomes:
                    return ModelReply(tool_call=ToolCall(name, {"station": station}))

        return _answer(*_conclusion(found, capacity, outcomes))


def _answer(*paragraphs: str) -> ModelReply:
    return ModelReply(answer="\n\n".join(["[Simulated AI answer]", *paragraphs]))


def _outcomes_so_far(messages: list[dict]) -> dict:
    """Match each tool request in the history with the result that followed it."""
    outcomes = {}
    key = None
    for message in messages:
        if message["role"] == "tool_request":
            key = (message["name"], message["arguments"].get("station"))
        elif message["role"] == "tool_result":
            outcomes[key] = message["content"]
    return outcomes


def _conclusion(found: dict, capacity: str, outcomes: dict) -> list[str]:
    stations = found["lowest_capacity_stations"]
    detailed = stations[:MAX_DETAILED_STATIONS]
    skipped = stations[MAX_DETAILED_STATIONS:]

    if found["status"] == "tied":
        opening = (
            f"Likely bottlenecks (tied): {', '.join(stations)}, each at {capacity}.\n"
            "Improving only one of them would leave the line limited by the others."
        )
    else:
        opening = f"Likely bottleneck: {stations[0]}, at {capacity}."
    opening += (
        f"\nNext lowest: {', '.join(found['next_stations'])}, "
        f"{found['gap_per_hour']:.2f} good units/hr higher."
    )

    paragraphs = [opening]
    paragraphs += [_station_findings(station, outcomes) for station in detailed]
    if skipped:
        paragraphs.append(f"Tied but not examined in detail: {', '.join(skipped)}.")
    paragraphs.append(
        "Root cause: not confirmed. Recorded downtime reasons show what was logged, not why it\n"
        "happened. Confirm on the shop floor before acting."
    )
    return paragraphs


def _station_findings(station: str, outcomes: dict) -> str:
    lines = [f"What the data shows for {station}:"]
    describe = {
        "get_downtime": _describe_downtime,
        "get_cycle_times": _describe_cycle_times,
        "get_quality": _describe_quality,
    }
    for name in DETAIL_TOOLS:
        outcome = outcomes[(name, station)]
        if outcome["ok"]:
            lines.append(f"- {describe[name](outcome['result'])}")
        else:
            lines.append(f"- {name} is unavailable: {outcome['error']}")
    return "\n".join(lines)


def _describe_downtime(result: dict) -> str:
    if not result["recorded_reasons"]:
        return "Downtime: none recorded."
    most = result["recorded_reasons"][0]["minutes"]
    top = [item["reason"] for item in result["recorded_reasons"] if item["minutes"] == most]
    return (
        f"Downtime: {result['downtime_min']:g} min ({result['share_of_planned_time']:.1%} of "
        f"planned time). Most-recorded reason by minutes: {' and '.join(top)} ({most:g} min"
        f"{' each' if len(top) > 1 else ''})."
    )


def _describe_cycle_times(result: dict) -> str:
    ideal, actual = result["ideal_cycle_sec"], result["actual_cycle_sec"]
    comparison = "longer" if actual > ideal else "shorter"
    difference = (
        "matching the ideal"
        if actual == ideal
        else f"{abs(actual - ideal) / ideal:.1%} {comparison} than the ideal {ideal:.1f} s"
    )
    return f"Cycle time: {actual:.1f} s per unit, {difference}."


def _describe_quality(result: dict) -> str:
    return (
        f"Quality: {result['quality']:.1%} good, with {result['scrapped']:g} of "
        f"{result['units']:g} units scrapped."
    )
