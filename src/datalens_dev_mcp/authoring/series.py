"""Role semantics shared by typed Wizard and QL charts."""
from __future__ import annotations

from collections.abc import Mapping

SERIES_CHARTS = frozenset({"line", "bar", "bar_100p", "column", "column_100p", "area", "area_100p"})


def measure_axis(kind: str) -> str:
    return "x" if kind in ("bar", "bar_100p") else "y"


def series_legend(kind: str, roles: Mapping, *, gradient: bool = False) -> str | None:
    """Choose a key from the measure slots and splits. Leave other chart types to their own rules."""
    if not isinstance(kind, str) or kind not in SERIES_CHARTS or not isinstance(roles, Mapping):
        return None
    primary = roles.get(measure_axis(kind), [])
    secondary = roles.get("y2", [])
    if not isinstance(primary, list) or not isinstance(secondary, list) or not (primary or secondary):
        return None
    if gradient or roles.get("colors") or roles.get("shapes"):
        return "show"
    return "show" if len(primary) + len(secondary) > 1 else "hide"
