"""Compare saved and proposed DataLens values using JSON types."""

from typing import Any


def json_equal(current: Any, proposed: Any) -> bool:
    # Python equates True with 1, including inside lists. These are different
    # JSON values and cannot authorize skipping a requested change.
    # JSON has one number type: providers may serialize SDK 18.0 as 18.
    if type(current) in (int, float) and type(proposed) in (int, float):
        return current == proposed
    if type(current) is not type(proposed):
        return False
    if isinstance(current, dict):
        return current.keys() == proposed.keys() and all(json_equal(value, proposed[key]) for key, value in current.items())
    if isinstance(current, list):
        return len(current) == len(proposed) and all(json_equal(a, b) for a, b in zip(current, proposed))
    return current == proposed
