"""Read the order in which parts physically move through the stations.

The order is a fact about the factory, so a person states it in a settings
file. It is never guessed from the CSV, whose rows can be in any order.
"""

import json
from pathlib import Path


class SequenceError(ValueError):
    """The settings file exists but cannot be used."""


def load_sequence(path: str | Path) -> list[str] | None:
    """Return the stations in production order, or None if there is no file."""
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return None

    try:
        sequence = json.loads(text)["sequence"]
    except (ValueError, KeyError, TypeError) as error:
        raise SequenceError(f'{path} must look like {{"sequence": ["First", "Second"]}}.') from error

    if not isinstance(sequence, list) or not all(
        isinstance(name, str) and name.strip() for name in sequence
    ):
        raise SequenceError(f"{path}: the sequence must be a list of station names.")
    if len(set(sequence)) != len(sequence):
        raise SequenceError(f"{path}: each station can appear only once.")
    return sequence or None


def sequence_for(sequence: list[str] | None, stations) -> list[str] | None:
    """Return the sequence if it covers every station in the data, otherwise None.

    If even one station is missing from it, we do not know the real order.
    """
    if sequence is None or not set(stations) <= set(sequence):
        return None
    return sequence


def describe_sequence(sequence: list[str] | None, stations) -> str:
    known = sequence_for(sequence, stations)
    if known is None:
        return "unknown, so upstream and downstream claims cannot be verified"
    return " -> ".join(known)
