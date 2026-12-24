"""Shared, deterministic palette allocation for native and Editor charts."""
from __future__ import annotations

import colorsys
import re
from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from datalens_dev_mcp.assets.recipes import SERIES_PALETTE
from datalens_dev_mcp.authoring.series import SERIES_CHARTS, measure_axis

# Saturation, mid lightness, lightness span for large marks.
_STYLES = {
    "muted": (.33, .52, .32),
    "pastel": (.51, .73, .25),
    "balanced": (.56, .50, .31),
    "vivid": (.74, .49, .23),
}
_SIGNALS = {"positive": "#147657", "negative": "#BA3548", "neutral": "#728095"}
_KEYS = {"brand", "style", "measures", "dimensions", "signals", "seeds", "series_dimension"}
_PATH = "/presentation/color_plan"
INDICATOR_LIGHT = "#FFFFFF"
INDICATOR_DARK = "#343535"
LARGE_TEXT_MIN_CONTRAST = 3


def _hex(value: Any, path: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"#[A-Fa-f0-9]{6}", value):
        raise ValueError(f"{_PATH}/{path}: expected #RRGGBB")
    return value.upper()


def _named(items: Any, path: str) -> Mapping:
    if not isinstance(items, Mapping) or any(not isinstance(k, str) or not k.strip() for k in items):
        raise ValueError(f"{_PATH}/{path}: expected a map with nonempty keys")
    return items


def validate_plan(plan: Any) -> None:
    extra = _named(plan, "").keys() - _KEYS
    if extra:
        raise ValueError(f"{_PATH}/{min(extra)}: unknown color setting")
    if not isinstance(plan.get("style", ""), str) or plan.get("style", "balanced") not in _STYLES:
        raise ValueError(f"{_PATH}/style: choose {', '.join(_STYLES)}")
    if not isinstance(plan.get("brand", []), list):
        raise TypeError(f"{_PATH}/brand: supply a list of colors")
    for idx, color in enumerate(plan.get("brand", [])):
        _hex(color, f"brand/{idx}")
    for name in ("signals", "seeds", "measures", "dimensions"):
        for key, value in _named(plan.get(name, {}), name).items():
            path = f"{name}/{key}"
            if name == "dimensions":
                for item, tone in _named(value, path).items():
                    if tone is not None:
                        _hex(tone, f"{path}/{item}")
            elif value is not None or name != "measures":
                _hex(value, path)
    if set(plan.get("signals", {})) - _SIGNALS.keys():
        raise ValueError(f"{_PATH}/signals: choose positive, negative or neutral")
    if "series_dimension" in plan and not isinstance(plan["series_dimension"], str):
        raise ValueError(f"{_PATH}/series_dimension: expected dimension key")


def _similar(a: str, b: str) -> bool:
    """Conservative near-duplicate check, independent of theme and chart order."""
    return all(abs(int(a[i:i + 2], 16) - int(b[i:i + 2], 16)) <= 10 for i in (1, 3, 5))


def _hls(color: str) -> tuple[float, float, float]:
    return colorsys.rgb_to_hls(*(int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)))


def _contrast_luminance(code: str) -> float:
    rgb = (int(code[i:i + 2], 16) / 255 for i in (1, 3, 5))
    linear = (v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in rgb)
    return sum(coef * v for coef, v in zip((.2126, .7152, .0722), linear, strict=True)) + .05


_LIGHT = _contrast_luminance(INDICATOR_LIGHT)
_DARK = _contrast_luminance(INDICATOR_DARK)


def indicator_contrast_ratios(color: str) -> tuple[float, float]:
    """Unrounded ratios against the light and dark reference backgrounds, in that order."""
    ink = _contrast_luminance(color)
    return _LIGHT / ink, max(ink, _DARK) / min(ink, _DARK)


def indicator_contrast(color: str) -> float:
    """Minimum large-text contrast on the reference light and dark widget backgrounds."""
    return min(indicator_contrast_ratios(color))


def _swatch(hue: float, light: float, saturation: float) -> str:
    rgb = colorsys.hls_to_rgb(hue % 1, light, saturation)
    return "#" + "".join(f"{round(c * 255):02X}" for c in rgb)


def _gap(a: float, b: float) -> float:
    return abs((a - b + .5) % 1 - .5)


def _hue(used: list[float], hints: list[float]) -> float:
    # Prefer corporate hues when they leave room between neighboring families.
    def space(h):
        return min((_gap(h, x) for x in used), default=1)

    for h in hints:
        if space(h) >= .104:
            return h
    return max((deg / 360 for deg in range(0, 360, 5)), key=space)


def resolve_colors(source: Mapping) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Allocate once against a full project domain. Explicit colors always win."""
    validate_plan(source)
    style = source.get("style", "balanced")
    brand = [s.upper() for s in source.get("brand", [])]
    plan = {
        "style": style, "brand": brand,
        "signals": {**_SIGNALS, **source.get("signals", {})},
        "measures": dict(source.get("measures", {})),
        "dimensions": deepcopy(dict(source.get("dimensions", {}))),
        "seeds": {k: v.upper() for k, v in source.get("seeds", {}).items()},
    }
    dimensions = plan["dimensions"]
    if "series_dimension" in source:
        name = source["series_dimension"]
        if not dimensions.get(name):
            raise ValueError(f"{_PATH}/series_dimension: provide the full matching dimensions map")
        plan["series_dimension"] = name
    warnings = []
    used: dict[str, str] = {}
    reserved: list[float] = []

    def warn(code, path, message):
        warnings.append({"code": code, "path": f"{_PATH}/{path}", "message": message})

    groups = {"signals": plan["signals"], "measures": plan["measures"]}
    groups.update((f"dimensions/{key}", dimensions[key]) for key in sorted(dimensions))
    for path, group in groups.items():
        if len(group) > 8:
            warn("color_domain_dense", path,
                 "Больше восьми значений. Подпишите их и оставьте акцент только на выбранных рядах.")
        for key in sorted(group):
            if group[key] is None:
                continue
            code = group[key].upper()
            group[key] = code
            if code in used:
                warn("color_role_collision", f"{path}/{key}",
                     f"Цвет {code} уже назначен {used[code]}. Добавьте подпись или выберите другой оттенок.")
            else:
                neighbor = next((other for other in used if _similar(code, other)), None)
                if neighbor:
                    warn("color_roles_similar", f"{path}/{key}",
                         f"Цвет {code} близок к {neighbor} у {used[neighbor]}. Проверьте различимость подписей и серий.")
            used[code] = f"{path}/{key}"
            hue, light, saturation = _hls(code)
            if saturation > .12:
                reserved.append(hue)
            if light > .87 or light < .13:
                warn("color_contrast_review", f"{path}/{key}",
                     "Проверьте контраст на обоих фонах. Для тонкой линии нужен заметный контур.")

    sat, mid, span = _STYLES[style]
    hints = [_hls(c)[0] for c in brand if _hls(c)[2] > .12] + [.59, .75, .48, .10]
    seeds = {name: _hls(color)[0] for name, color in plan["seeds"].items()}
    reserved.extend(seeds.values())
    # Category ramps vary lightness first. Measures have distinct hues and stronger strokes.
    for path, group in list(groups.items())[1:]:
        dimension = path != "measures"
        name = path.removeprefix("dimensions/")
        hue = seeds[name] if dimension and name in seeds else _hue(reserved, hints)
        if dimension:
            reserved.append(hue)
        for idx, key in enumerate(sorted(group)):
            if group[key] is not None:
                continue
            if dimension:
                rank = idx / (len(group) - 1) - .5 if len(group) > 1 else 0
                light = mid + span * rank
                tone = hue + (.025 if idx % 2 else -.025) if len(group) > 1 else hue
                code = _swatch(tone, light, sat)
            else:
                tone = _hue(reserved, hints)
                light = min(mid, .48)
                code = next((c for c in brand if not any(_similar(c, other) for other in used)),
                            _swatch(tone, light, sat))
                reserved.append(_hls(code)[0])
            offset = 0
            while code in used or (dimension and code in brand):
                offset += 1
                if offset > 360:
                    raise ValueError(f"{_PATH}/{path}: too many automatic swatches, supply explicit colors")
                code = _swatch(tone + offset / 360, light, sat)
            group[key] = code
            used[code] = f"{path}/{key}"
    return plan, warnings


def series_colors(keys: list[str], plan: Mapping) -> dict[str, str]:
    """Match seriesColors in the packaged renderer, including JS string sort order."""
    known = plan.get("measures", {})
    signals = {s.upper() for s in plan.get("signals", {}).values()}
    fallback = [c for c in SERIES_PALETTE if c not in signals]
    used = signals | {s.upper() for s in known.values()}
    colors = {}
    size = len(SERIES_PALETTE)
    for key in sorted(set(keys), key=lambda k: k.encode("utf-16-be")):
        if key in known:
            colors[key] = known[key]
            continue
        slot = 0
        for c in key:
            slot = (31 * slot + ord(c)) & 0xFFFFFFFF
        candidates = (SERIES_PALETTE[(slot + i * 5) % size] for i in range(size))
        colors[key] = next((c for c in candidates if c not in used), fallback[slot % len(fallback)])
        used.add(colors[key])
    return colors


def wizard_colors(result: dict, plan: Mapping) -> None:
    """Project just the relevant domain. Explicit native styling takes precedence."""
    if not plan or any(key in result for key in ("gradient", "dimension_colors", "measure_colors", "palette")):
        return
    roles = result.get("roles", {})
    if not isinstance(roles, Mapping):
        return
    visual = result.get("visualization")
    if visual in {"flat_table", "pivot_table"}:
        return
    by = roles.get("colors", [])
    if by:
        if isinstance(by, list) and len(by) == 1 and isinstance(by[0], str):
            colors = plan["dimensions"].get(by[0])
            if colors:
                result["dimension_colors"] = deepcopy(colors)
        return
    if visual == "indicator":
        ids = roles.get("measures", [])
        if isinstance(ids, list) and len(ids) == 1 and isinstance(ids[0], str) and ids[0] in plan["measures"]:
            style = result.setdefault("indicator_style", {})
            if isinstance(style, dict):
                style.setdefault("color", plan["measures"][ids[0]])
    if visual not in SERIES_CHARTS:
        return
    keys = [roles.get(measure_axis(visual), []), roles.get("y2", [])]
    if all(isinstance(part, list) for part in keys):
        ids = keys[0] + keys[1]
        if ids and all(isinstance(g, str) and g in plan["measures"] for g in ids):
            result["measure_colors"] = {g: plan["measures"][g] for g in ids}
