"""Show the step limit stopping a model that never finishes.

    python examples\\step_limit_demo.py
"""

from pathlib import Path

from bottleneck_agent.agent import ModelReply, ToolCall, format_ending, format_step, run_agent
from bottleneck_agent.data_loader import load_production_data
from bottleneck_agent.fake_model import SIMULATION_NOTICE

SAMPLE_CSV = Path(__file__).parent.parent / "data" / "sample_production.csv"


class StuckModel:
    """A deliberately broken fake that asks for the same tool forever."""

    def next_reply(self, messages, tools):
        return ModelReply(tool_call=ToolCall("find_bottleneck"))


if __name__ == "__main__":
    print(f"\n{SIMULATION_NOTICE}")
    print("This fake is broken on purpose: it never gives an answer.\n")
    data = load_production_data(SAMPLE_CSV)
    result = run_agent(StuckModel(), data, on_step=lambda step: print(format_step(step), "\n"))
    print(format_ending(result))
