"""Shared, deterministic palette allocation for native and Editor charts."""
from __future__ import annotations

import colorsys
import re
from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from datalens_dev_mcp.assets.recipes import SERIES_PALETTE, SIGNALS
from datalens_dev_mcp.authoring.series import SERIES_CHARTS, measure_axis

# Saturation, mid lightness, lightness span for large marks.
_STYLES = {
    "muted": (.33, .52, .32),
    "pastel": (.51, .73, .25),
    "balanced": (.56, .50, .31),
    "vivid": (.74, .49, .23),
}
_KEYS = {"brand", "style", "measures", "dimensions", "signals", "seeds", "series_dimension"}
_PATH = "/presentation/color_plan"
INDICATOR_LIGHT = "#FFFFFF"
INDICATOR_DARK = "#343535"
LARGE_TEXT_MIN_CONTRAST = 3
TEXT_MIN_CONTRAST = 4.5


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
    if set(plan.get("signals", {})) - SIGNALS.keys():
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


def readable_mark(color: str) -> str:
    """Fit an automatic opaque mark to both backgrounds, retaining its hue.

    Leave headroom for 8-bit rounding and lightly tinted tracks. A single
    foreground cannot reach 4.5 on both surfaces. Small text follows the theme.
    """
    luminance = _contrast_luminance(color)
    lower, upper = _DARK * 3.25, _LIGHT / 3.45
    if lower <= luminance <= upper:
        return color.upper()
    target = max(lower, min(upper, luminance))
    hue, _, saturation = _hls(color)
    low, high = 0.0, 1.0
    for _ in range(10):
        mid = (low + high) / 2
        if _contrast_luminance(_swatch(hue, mid, saturation)) < target:
            low = mid
        else:
            high = mid
    return _swatch(hue, high, saturation)


def contrast_label(ratio: float, minimum: float = LARGE_TEXT_MIN_CONTRAST) -> str:
    places = 3
    while ratio < minimum <= round(ratio, places):
        places += 1
    return f"{ratio:.{places}f}:1".replace(".", ",")


def mark_warning(color: str, *, indicator: bool = False) -> str | None:
    """A suggestion for pinned colors, never a change to the caller's input."""
    if not isinstance(color, str) or not re.fullmatch(r"#[a-fA-F0-9]{6}", color):
        return None
    light, dark = indicator_contrast_ratios(color)
    if min(light, dark) >= LARGE_TEXT_MIN_CONTRAST:
        return None
    background = "светлом" if light < dark else "темном"
    role = "крупного текста" if indicator else "линий и значимых элементов графика"
    return (
        f"Контраст цвета {color} на {background} фоне ниже порога {LARGE_TEXT_MIN_CONTRAST}:1 для {role}. "
        f"Расчет на эталонных фонах дает {contrast_label(light)} на светлом {INDICATOR_LIGHT} "
        f"и {contrast_label(dark)} на темном {INDICATOR_DARK}. "
        f"Если цвет можно менять, попробуйте {readable_mark(color)}. Проверьте результат в обеих темах DataLens."
    )


def bar_text_contrast(color: str) -> tuple[float, float]:
    """Numeric labels over an opaque table bar, with reference primary ink at 85%."""
    base = _contrast_luminance(color)

    def over(ink):
        channels = (int(color[i:i + 2], 16) for i in (1, 3, 5))
        result = "#" + "".join(f"{round(.85 * ink + .15 * c):02X}" for c in channels)
        lum = _contrast_luminance(result)
        return max(base, lum) / min(base, lum)

    return over(0), over(255)


def _gap(a: float, b: float) -> float:
    return abs((a - b + .5) % 1 - .5)


def _hue(used: set[float], hints: list[float]) -> float:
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
        "signals": {**SIGNALS, **source.get("signals", {})},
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
    counts: dict[str, int] = {}
    used: dict[str, str] = {}
    reserved: set[float] = set()

    def warn(code, path, message):
        counts[code] = counts.get(code, 0) + 1
        if counts[code] <= 8:
            warnings.append({"code": code, "path": f"{_PATH}/{path}", "message": message})

    groups = {"signals": plan["signals"], "measures": plan["measures"]}
    groups.update((f"dimensions/{key}", dimensions[key]) for key in sorted(dimensions))
    # Reusing a resolved dictionary should cost a single pass. Compare the
    # focal colors in dense groups, but check exact duplicates and contrast on every key.
    focus = []
    for path, group in groups.items():
        if len(group) > 8:
            warn("color_domain_dense", path,
                 "Больше восьми значений. Подпишите ключевые ряды. Проверка близких оттенков "
                 "охватывает первые восемь ключей по алфавиту. Контраст и совпадения проверены для всех.")
        for idx, key in enumerate(sorted(group)):
            if group[key] is None:
                continue
            code = group[key].upper()
            group[key] = code
            if code in used:
                warn("color_role_collision", f"{path}/{key}",
                     f"Цвет {code} уже назначен {used[code]}. Добавьте подпись или выберите другой оттенок.")
            elif idx < 8:
                neighbor = next((other for other in focus if _similar(code, other)), None)
                if neighbor:
                    warn("color_roles_similar", f"{path}/{key}",
                         f"Цвет {code} близок к {neighbor} у {used[neighbor]}. Проверьте различимость подписей и серий.")
            if idx < 8:
                focus.append(code)
            used[code] = f"{path}/{key}"
            hue, _, saturation = _hls(code)
            if saturation > .12:
                reserved.add(hue)
            if message := mark_warning(code):
                warn("color_contrast_review", f"{path}/{key}", message)

    sat, mid, span = _STYLES[style]
    hints = [_hls(c)[0] for c in brand if _hls(c)[2] > .12] + [.59, .75, .48, .10]
    seeds = {name: _hls(color)[0] for name, color in plan["seeds"].items()}
    reserved.update(seeds.values())
    # Brand colors are anchors for null assignments, not replacements for pins.
    accents = [readable_mark(c) for c in brand]
    for path, group in list(groups.items())[1:]:
        dimension = path != "measures"
        name = path.removeprefix("dimensions/")
        hue = seeds[name] if dimension and name in seeds else _hue(reserved, hints)
        if dimension:
            reserved.add(hue)
        assigned = {value for value in group.values() if value}
        # A large domain needs a stable lookup, not a quadratic search for
        # hundreds of visually distinct hues. Separate the focal series first.
        focal = set(sorted(assigned)[:8]) | set(plan["signals"].values())
        anchors = iter(accents)
        for idx, key in enumerate(sorted(group)):
            if group[key] is not None:
                continue
            if dimension:
                rank = idx / (len(group) - 1) - .5 if len(group) > 1 else 0
                light = mid + span * rank
                tone = hue + .13 * rank
                code = readable_mark(_swatch(tone, light, sat))
            else:
                tone = _hue(reserved, hints) if idx < 8 else hue + idx * .618034
                light = min(mid, .48)
                code = next((c for c in anchors if c not in used and not any(nearby(c, other) for other in focal)),
                            readable_mark(_swatch(tone, light, sat)))
            offset = 0
            while (code in used or (dimension and code in brand)
                   or (idx < 8 and offset < 48 and any(nearby(code, c) for c in focal))):
                offset += 1
                if offset > 256:
                    raise ValueError(f"{_PATH}/{path}: split the domain or supply distinct explicit colors")
                # Vary saturation as well as hue. Lightness alone collapses
                # adjacent steps when fitted to the narrow common interval.
                step = ((offset + 1) // 2 * (1 if offset % 2 else -1) / 120
                        if offset < 9 else offset * .618034)
                shade = (.26, .78, sat, .44, .93)[offset % 5]
                code = readable_mark(_swatch(tone + step, light, shade))
            if not dimension:
                reserved.add(_hls(code)[0])
            if idx < 8:
                focal.add(code)
            group[key] = code
            used[code] = f"{path}/{key}"
    for code, count in counts.items():
        if count > 8:
            warnings.append({"code": code, "path": _PATH,
                             "message": f"Показаны первые 8 из {count} замечаний этого типа. "
                                        "Проверьте цвета видимых рядов после отбора."})
    return plan, warnings


def nearby(a: str, b: str) -> bool:
    """Guard against confusable series, not a color-vision simulation."""
    return all(abs(int(a[i:i + 2], 16) - int(b[i:i + 2], 16)) < 36 for i in (1, 3, 5))


def series_colors(keys: list[str], plan: Mapping) -> dict[str, str]:
    """Match seriesColors in the packaged renderer, including JS string sort order."""
    known = plan.get("measures", {})
    signals = {s.upper() for s in {**SIGNALS, **plan.get("signals", {})}.values()}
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
        candidates = [c for i in range(size) if (c := SERIES_PALETTE[(slot + i * 5) % size]) not in used]
        colors[key] = next((c for c in candidates if not any(nearby(c, v) for v in used)),
                           candidates[0] if candidates else fallback[slot % len(fallback)])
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
