from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from dataclasses import replace
from math import ceil
from typing import Any

from datalens_sdk import DashboardChartTab, DashboardTab, Dataset
from datalens_sdk.converter.dashboard import DashboardConverter

from datalens_dev_mcp.api.private import persistent_asset_url
from datalens_dev_mcp.api.schemas import OperationRegistry
from datalens_dev_mcp.assets.hints import hint_text
from datalens_dev_mcp.authoring.profiles import _deep_merge, get_authoring_defaults, normalize_presentation
from datalens_dev_mcp.dashboard.adaptive import adapt_dashboard, single_list_load
from datalens_dev_mcp.dashboard.native import PAGE_SETTINGS, STYLES, complete_tab, item_style, page_settings

_DATASET_KINDS = frozenset({"dimension", "measure"})


class _DashboardCreateWithPlacement:
    """Complete native placement through the same typed SDK spec for validation and creation."""

    def __init__(
        self,
        builder: Any,
        client: Any,
        *,
        name: str,
        location: Any,
        defaults_by_item: Mapping[tuple[int, str], Mapping[str, Any]],
        settings: dict, original_tabs: list, registry: OperationRegistry,
        widths: Mapping[tuple[int, str], dict[str, str]],
        native: Mapping[tuple[int, str, str], dict[str, Any]],
        adaptive_layout: dict | None = None,
    ) -> None:
        self._builder = builder
        self._client = client
        self._name = name
        self._location = location
        self._settings = settings
        self._original_tabs = original_tabs
        self._registry = registry
        self._widths = widths
        self._native = native
        self._adaptive_layout = adaptive_layout
        self._defaults_by_item = {key: deepcopy(dict(value)) for key, value in defaults_by_item.items()}

    def to_spec(self) -> Any:
        spec = self._builder.to_spec()
        tabs = []
        for index, tab in enumerate(spec.tabs):
            items = []
            for item in tab.items:
                widths = self._widths.get((index, item.id))
                if widths:
                    item = replace(item, members=tuple(
                        replace(member, placement_mode="%", width=widths[member.id]) for member in item.members))
                items.append(item)
            tabs.append(replace(tab, items=tuple(items)))
        return replace(spec, tabs=tuple(tabs))

    @property
    def response_snapshot(self) -> dict[str, Any]:
        payload = DashboardConverter.from_domain_create(self.to_spec()).to_payload()
        entry = deepcopy(payload["entry"])
        entry["data"]["settings"].update(self._settings)
        for index, tab in enumerate(entry["data"]["tabs"]):
            complete_tab(tab, self._original_tabs[index], self._registry)
            for item in [*tab["items"], *tab.get("globalItems", [])]:
                for member in item.get("data", {}).get("group", []):
                    source = self._native.get((index, item.get("id"), member.get("id")))
                    if source:
                        if source.get("elementType") == "segmented":
                            # The SDK select carrier supplies native bindings and defaults.
                            # Only segmented controls omit its select-only flag.
                            member["source"].pop("multiselectable", None)
                            options = member["source"].get("acceptableValues")
                            if isinstance(options, list):
                                values = [option["value"] for option in options]
                                default = source["defaultValue"]
                                chosen = default if isinstance(default, list) else [default]
                                if len(set(values)) != len(values) or not set(chosen) <= set(values):
                                    raise ValueError("segmented requires distinct options containing the default values")
                        member["source"].update(source)
                defaults = self._defaults_by_item.get((index, item.get("id")))
                if defaults is not None:
                    if item.get("type") != "control" or (item.get("data") or {}).get("sourceType") != "external":
                        raise ValueError("external selector defaults resolved to a non-external dashboard item")
                    item["defaults"] = deepcopy(defaults)
        if self._adaptive_layout is not None:
            adapt_dashboard(entry["data"], self._adaptive_layout, self._registry, typed=True)
        # Raw SDK create accepts a captured response snapshot and discards this
        # synthetic source identity while preserving the typed data payload.
        entry["entryId"] = "typed-dashboard-template"
        return {"entry": entry}

    def build(self) -> Any:
        return self._client.raw.create.dashboard(
            response_snapshot=self.response_snapshot,
            name=self._name,
            location=self._location,
        ).build()


def _dataset_source(client, connection, row, registry):
    from datalens_dev_mcp.api.connections import validate_dataset_source

    alias, source_type = row["alias"], row["source_type"].upper()
    parameters = dict(row.get("parameters", {}))
    if registry:
        validate_dataset_source(connection, source_type, registry)
    if source_type in {"STARROCKS_TABLE", "STARROCKS_SUBSELECT"}:
        from uuid import uuid4

        from datalens_sdk import Source

        if (not registry or not registry.metadata.get("installation_verified")
                or connection.installation != "enterprise" or connection.type != "starrocks"):
            raise ValueError("StarRocks requires a matching Enterprise connection and installation Swagger")
        # SDK 3.4.0 has the public Source type but its builder predates these two variants.
        return Source(id=str(uuid4()), source_type=source_type, title=alias,
                      connection_id=connection.id, connection_type=connection.type, parameters=parameters)
    return client.create.source(using=connection).raw(alias=alias, source_type=source_type, parameters=parameters)


def dataset_builder(client: Any, connection: Any, specification: Mapping[str, Any], *, name: str, location: Any,
                    registry: OperationRegistry | None = None) -> Any:
    """Configure the SDK builder. The caller owns the single mutation and readback."""
    from datalens_sdk import JoinCondition

    from datalens_dev_mcp.dataset.parameters import typed_parameters
    from datalens_dev_mcp.dataset.sources import DATASET_SETTINGS, source_issues

    if set(specification) - DATASET_SETTINGS:
        raise ValueError(f"unsupported Dataset settings: {sorted(set(specification) - DATASET_SETTINGS)}")
    connection_id = specification.get("connection_id")
    if not isinstance(connection_id, str) or not connection_id or str(getattr(connection, "id", "")) != connection_id:
        raise ValueError("Dataset connection_id must match the fetched connection")
    if errors := source_issues(specification):
        raise ValueError(f"{errors[0]['path']}: {errors[0]['message']}")
    rows = specification["sources"] if "sources" in specification else [specification["source"]]
    sources = {row["alias"]: _dataset_source(client, connection, row, registry) for row in rows}
    builder = client.create.dataset(name=name, location=location)
    if "relations" in specification:
        left = sources[specification["relations"][0]["left"]]
        builder.add_source(left)
        for relation in specification["relations"]:
            builder.add_source(sources[relation["right"]])
        # SDK 3.4 serializes drop_duplicates as AvatarRelation.required, without inversion.
        for relation in specification["relations"]:
            builder.add_relation(type=relation["join_type"], conditions=[JoinCondition(**c) for c in relation["conditions"]],
                                 left_source=left, right_source=sources[relation["right"]],
                                 drop_duplicates=relation["required"])
    else:
        builder.add_source(sources[specification["source"]["alias"]])
    if specification.get("description") is not None:
        builder.description(str(specification["description"]))
    fields = specification.get("fields") or []
    if not isinstance(fields, list) or not fields:
        raise ValueError("Dataset fields must be a nonempty list")
    seen: set[str] = set()
    for index, field in enumerate(fields):
        if not isinstance(field, Mapping):
            raise TypeError(f"Dataset field {index} must be an object")
        guid = field.get("guid")
        title = field.get("title") or field.get("name")
        kind = str(field.get("kind") or field.get("type") or "").lower()
        if kind not in _DATASET_KINDS:
            raise ValueError(f"Dataset field {index} kind must be dimension or measure")
        if not isinstance(guid, str) or not guid or guid in seen or not isinstance(title, str) or not title:
            raise ValueError("Dataset fields require unique GUIDs and nonempty titles")
        seen.add(guid)
        if field.get("formula") is not None:
            formula = field["formula"]
            if not isinstance(formula, str) or not formula:
                raise ValueError(f"Dataset calculation {guid} requires a formula")
            kwargs: dict[str, Any] = {
                "name": title,
                "formula": formula,
                "kind": kind,
                "guid": guid,
            }
            if "aggregation" in field:
                kwargs["aggregation"] = field["aggregation"]
            if field.get("cast"):
                kwargs["cast"] = field["cast"]
            builder.add_calculation(**kwargs)
            if "hidden" in field or "description" in field:
                builder.update_field(field=guid, hidden=field.get("hidden"), description=field.get("description"))
            continue
        source_name = field.get("source")
        if not isinstance(source_name, str) or not source_name:
            raise ValueError(f"Dataset direct field {guid} requires source")
        alias = field["source_alias"] if "sources" in specification else specification["source"]["alias"]
        kwargs = {
            "title": title,
            "source": source_name,
            "kind": kind,
            "avatar_id": sources[alias].id,
            "guid": guid,
        }
        for key in ("aggregation", "cast", "description", "hidden"):
            if key in field:
                kwargs[key] = field[key]
        builder.add_field(**kwargs)
    parameters = typed_parameters(specification)
    if "template_enabled" in specification:
        builder.update_setting(name="template_enabled", value=specification["template_enabled"])
    for parameter in parameters:
        builder.add_parameter(name=parameter["name"], type=parameter["type"],
                              default=parameter["default"], guid=parameter.get("guid"))
    return builder


def control_options(registry: OperationRegistry, element: str) -> dict[str, Any]:
    root = registry.schemas.get("DashControlElementV2", registry.schemas.get("DashControlElement", {}))
    for branch in root.get("oneOf", root.get("anyOf", [])):
        properties = branch.get("properties", {})
        if element in properties.get("elementType", {}).get("enum", []):
            return properties
    return {}


def _segmented(kwargs, registry):
    fields = control_options(registry, "segmented")
    if not fields:
        raise ValueError("native_feature_unavailable: the selected dashboard contract lacks segmented controls")
    default = kwargs.get("default_value")
    values = default if isinstance(default, list) else [default]
    if (any(not isinstance(v, str) or not v for v in values) or len(set(values)) != len(values)
            or kwargs.get("multiselect")):
        raise ValueError("segmented requires a string or array of distinct nonempty strings, without multiselect")
    source = {"elementType": "segmented", "defaultValue": deepcopy(default)}
    if "all_option" in kwargs:
        if kwargs.pop("all_option") != "include" or "include" not in fields.get("allOption", {}).get("enum", ()):
            raise ValueError("segmented all_option must be include where supported")
        source["allOption"] = "include"
    if "all_option_index" in kwargs:
        index = kwargs.pop("all_option_index")
        if ("allOption" not in source or "allOptionIndex" not in fields or type(index) is not int or index < 0):
            raise ValueError("segmented all_option_index requires all_option=include and a nonnegative integer")
        source["allOptionIndex"] = index
    kwargs["element"] = "select"
    return source


def chart_presentation(specification: Mapping, item: Mapping) -> dict:
    return get_authoring_defaults(
        project_root=specification.get("project_root"), family=item.get("family", specification.get("family")),
        explicit=_deep_merge(normalize_presentation(specification.get("presentation") or {}),
                             normalize_presentation(item.get("presentation") or {})),
    )["values"]


def dashboard_builder(client: Any, specification: Mapping[str, Any], *, name: str, location: Any,
                      registry: OperationRegistry | None = None, adaptive_layout: dict | None = None) -> Any:
    """Build dashboard tabs/widgets using the official DashboardTab surface."""
    allowed = {"tabs", "settings", "description", "project_root", "family", "presentation"}
    if set(specification) - allowed:
        raise ValueError(
            f"unsupported dashboard settings: {sorted(set(specification) - allowed)}"
        )
    profile = get_authoring_defaults(project_root=specification.get("project_root"),
                                     family=specification.get("family"), explicit=specification.get("presentation"))
    tabs = specification.get("tabs")
    if not isinstance(tabs, list) or not tabs:
        raise ValueError("dashboard.tabs must be a nonempty list")
    builder = client.create.dashboard(name=name, location=location)
    external_defaults: dict[tuple[int, str], dict[str, Any]] = {}
    registry = registry or OperationRegistry.load()
    has_extensions = False
    widths: dict[tuple[int, str], dict[str, str]] = {}
    native: dict[tuple[int, str, str], dict[str, Any]] = {}
    if specification.get("description") is not None:
        builder.description(str(specification["description"]))
    for tab_index, raw_tab in enumerate(tabs):
        if not isinstance(raw_tab, Mapping) or not isinstance(raw_tab.get("title"), str) or not raw_tab["title"]:
            raise ValueError("dashboard tab requires a title")
        unknown = set(raw_tab) - {"title", "tab_id", "hidden", "items", "aliases", "connections", "fixed_header_collapsed_default"}
        if unknown:
            raise ValueError(f"dashboard/tab unsupported fields: {sorted(unknown)}")
        tab = DashboardTab(
            str(raw_tab["title"]),
            tab_id=str(raw_tab["tab_id"]) if raw_tab.get("tab_id") else None,
            hidden=bool(raw_tab.get("hidden", False)),
        )
        has_extensions |= "fixed_header_collapsed_default" in raw_tab
        items = raw_tab.get("items") or []
        if not isinstance(items, list) or not items:
            raise ValueError("dashboard tab requires items")
        for item in items:
            if not isinstance(item, Mapping):
                raise TypeError("dashboard item must be an object")
            kind = item.get("kind")
            if kind != "selector_group":
                allowed_item = {"kind", "at", "item_id", "title"} | {
                    "chart": {"chart_id", "family", "presentation", "show_title", "hint", "size", "auto_height", "params", "enable_action_params", "filter_targets"} | STYLES,
                    "chart_group": {"charts", "show_title", "size"} | STYLES,
                    "external_selector": {"chart_id", "defaults", "show_on_tabs", "consumers"},
                    "neuro_widget": {"prompt", "sources", "show_title", "show_actions"} | STYLES,
                    "title": {"text_color", "size", "show_in_toc", "hint", "auto_height", "horizontal_alignment"} | STYLES,
                    "text": {"text", "size", "auto_height"} | STYLES,
                    "image": {"src", "alt", "preserve_aspect_ratio", "size"} | STYLES,
                }.get(kind, set())
                if set(item) - allowed_item:
                    raise ValueError(f"dashboard/item unsupported fields: {sorted(set(item) - allowed_item)}")
            if kind in {"chart", "chart_group"}:
                has_extensions |= any(isinstance(chart, Mapping) and "filter_targets" in chart
                                      for chart in item.get("charts", [item]))
            position = item.get("at")
            if kind == "selector_group" and isinstance(position, (tuple, list)) and len(position) == 3:
                position = [*position, 2]
            at = _tuple(position, length=4, name="item.at")
            item_id = str(item["item_id"]) if item.get("item_id") else None
            title = item.get("title")
            if kind == "chart":
                chart_id = item.get("chart_id")
                if not isinstance(chart_id, str) or not chart_id or not isinstance(title, str) or not title:
                    raise ValueError("dashboard chart requires chart_id and title")
                presentation = chart_presentation(specification, item)
                selected_title = presentation["visible_title"]
                selected_hint = presentation["hint"]
                show_title = bool(selected_title.get("visible", True)) and selected_title.get("owner") == "widget"
                hint = item.get("hint", selected_hint.get("text"))
                if selected_hint.get("enabled") and selected_hint.get("owner") == "widget":
                    if not isinstance(hint, str) or not hint.strip():
                        hint = None
                else:
                    hint = None
                tab.add_chart(
                    chart_id,
                    title=title,
                    item_id=item_id,
                    at=at,
                    size=_tuple(item.get("size"), length=2, name="item.size", optional=True),
                    show_title=bool(item.get("show_title", show_title)),
                    auto_height=bool(item.get("auto_height", False)),
                    hint=hint_text(hint),
                    params=item.get("params"),
                    enable_action_params=item.get("enable_action_params", "filter_targets" in item), **item_style(item),
                )
            elif kind == "neuro_widget":
                if not isinstance(item.get("item_id"), str) or not item["item_id"].strip():
                    raise ValueError("neuro_widget requires a stable item_id")
                # SDK 3.4.0 has no insight builder. Reserve only geometry and style through the SDK
                # so placement conflicts and duplicate IDs are checked along with ordinary items.
                # Complete the native item once generated chart-tab IDs are available, before dispatch.
                has_extensions = True
                tab.add_text(item_id, item_id=item_id, at=at, **item_style(item), auto_height=False)
            elif kind == "chart_group":
                _add_chart_group(tab, item, at=at)
            elif kind == "selector_group":
                widths[(tab_index, item_id)] = _add_selector_group(
                    tab, item, at=at, presentation=profile["values"], registry=registry or OperationRegistry.load(),
                    tab_index=tab_index, native=native)
            elif kind == "external_selector":
                chart_id = item.get("chart_id")
                if not isinstance(chart_id, str) or not chart_id or not isinstance(title, str) or not title:
                    raise ValueError("external selector requires chart_id and title")
                defaults = item.get("defaults")
                if not isinstance(defaults, Mapping) or not defaults:
                    raise ValueError("external selector requires nonempty defaults")
                if item_id is None:
                    raise ValueError("external selector defaults require an explicit item_id")
                normalized_defaults: dict[str, Any] = {}
                for param_name, value in defaults.items():
                    if not isinstance(param_name, str) or not param_name:
                        raise ValueError("external selector default names must be nonempty strings")
                    values = value if isinstance(value, list) else [value]
                    if any(not isinstance(entry, (str, int, float, bool)) for entry in values):
                        raise TypeError("external selector defaults must contain scalar values")
                    normalized_defaults[param_name] = [str(entry) for entry in values]
                external_defaults[(tab_index, item_id)] = normalized_defaults
                scope = item.get("show_on_tabs", "current")
                tab.add_selector(chart=chart_id, title=title, item_id=item_id, at=at,
                                 show_on_tabs=tuple(scope) if isinstance(scope, list) else scope)
            elif kind == "title":
                if not isinstance(title, str) or not title:
                    raise ValueError("dashboard title item requires title")
                has_extensions |= "horizontal_alignment" in item
                tab.add_title(title, item_id=item_id, at=at, **item_style(item),
                              **{k: hint_text(item[k]) if k == "hint" else item[k]
                                 for k in ("size", "show_in_toc", "hint", "auto_height") if k in item})
            elif kind == "text":
                text = item.get("text")
                if not isinstance(text, str) or not text:
                    raise ValueError("dashboard text item requires text")
                tab.add_text(text, item_id=item_id, at=at, **item_style(item),
                             auto_height=item.get("auto_height", True),
                             size=_tuple(item.get("size"), length=2, name="item.size", optional=True))
            elif kind == "image":
                src = item.get("src")
                if not persistent_asset_url(src):
                    raise ValueError("dashboard image requires a stable HTTPS src without credentials or signatures")
                tab.add_image(src=src, alt=item.get("alt"), preserve_aspect_ratio=item.get("preserve_aspect_ratio", True),
                              item_id=item_id, at=at, **item_style(item),
                              size=_tuple(item.get("size"), length=2, name="item.size", optional=True))
            else:
                raise ValueError(f"unsupported dashboard item kind: {kind}")
        for alias in raw_tab.get("aliases", []):
            if not isinstance(alias, list) or any(not isinstance(field, str) for field in alias):
                raise ValueError("dashboard tab aliases must be arrays of field GUIDs/parameter names")
            tab.add_alias(*alias)
        for connection in raw_tab.get("connections", []):
            if not isinstance(connection, Mapping) or set(connection) - {"from", "to", "mutual"}:
                raise ValueError("dashboard tab connections require from/to and optional mutual")
            tab.add_connection(from_item=connection["from"], to_item=connection["to"],
                               mutual=connection.get("mutual", False))
        builder.add_tab(tab)
    settings = specification.get("settings") or {}
    if not isinstance(settings, Mapping):
        raise TypeError("dashboard settings must be an object")
    options = {**profile["values"]["dashboard"], **dict(settings)}
    additions = page_settings(options, registry)
    builder.settings(**{k: v for k, v in options.items() if k not in PAGE_SETTINGS})
    if external_defaults or widths or additions or has_extensions or adaptive_layout is not None:
        return _DashboardCreateWithPlacement(
            builder,
            client,
            name=name,
            location=location,
            defaults_by_item=external_defaults, widths=widths, native=native,
            settings=additions, original_tabs=tabs, registry=registry, adaptive_layout=adaptive_layout,
        )
    return builder


def _tuple(value: Any, *, length: int, name: str, optional: bool = False) -> tuple[int, ...] | None:
    if value is None and optional:
        return None
    if not isinstance(value, (list, tuple)) or len(value) != length or any(type(item) is not int for item in value):
        raise ValueError(f"{name} must contain {length} integers")
    return tuple(value)


def _add_chart_group(tab: DashboardTab, item: Mapping[str, Any], *, at: tuple[int, ...]) -> None:
    raw = item.get("charts")
    if not isinstance(raw, list) or not raw:
        raise ValueError("chart_group requires nonempty charts")
    fields = {"chart_id", "title", "hint", "params", "main", "default", "order", "auto_height",
              "enable_action_params", "filter_targets", "description"}
    charts = []
    for index, chart in enumerate(raw):
        if not isinstance(chart, Mapping) or set(chart) - fields:
            raise ValueError(f"chart_group/charts/{index}: unsupported fields")
        if not all(isinstance(chart.get(key), str) and chart[key].strip() for key in ("chart_id", "title")):
            raise ValueError(f"chart_group/charts/{index}: chart_id and title are required")
        if type(chart.get("order", index)) is not int:
            raise ValueError("chart_group order must be an integer")
        if any(type(chart[key]) is not bool for key in ("main", "default", "auto_height", "enable_action_params") if key in chart):
            raise ValueError("chart_group flags must be booleans")
        if "main" in chart and "default" in chart:
            raise ValueError("Choose main or default")
        charts.append((chart.get("order", index), DashboardChartTab(
            chart=chart["chart_id"], title=chart["title"], hint=hint_text(chart.get("hint")), params=chart.get("params"),
            description=chart.get("description"), default=chart.get("main", chart.get("default", False)),
            auto_height=chart.get("auto_height", False), enable_action_params=chart.get("enable_action_params", "filter_targets" in chart))))
    tab.add_chart_group([chart for _, chart in sorted(charts, key=lambda pair: pair[0])],
                        item_id=item.get("item_id"), at=at, show_title=item.get("show_title", True), **item_style(item),
                        size=_tuple(item.get("size"), length=2, name="item.size", optional=True))


def selector_buttons(item: Mapping, policy: Mapping) -> dict[str, bool]:
    """Resolve settings once for both native placement and the row-width advisory."""
    return {f"{name}_button": item.get(f"{name}_button", policy.get(name, False))
            for name in ("apply", "reset")}


def selector_layout(
    members: list, columns: int, *, apply_button: bool, reset_button: bool, policy: Mapping
) -> tuple[list, dict[str, str], dict[int, int], int]:
    """Allocate percent widths, reserving native pixel-sized actions on the last row."""
    if type(columns) is not int or not 1 <= columns <= 36:
        raise ValueError("selector group width must be between 1 and 36 columns")
    # The desktop grid has 1,060 px including its last gutter, with 8 px of gutter
    # and 20 px of group padding. Russian actions including gaps measure 95.1/84.3 px.
    inner = max(1, 1060 * columns // 36 - 28)
    actions = (96 if apply_button else 0) + (85 if reset_button else 0)
    rows: dict[int, list] = {}
    for member in members:
        if not isinstance(member, Mapping) or not isinstance(member.get("item_id"), str):
            raise TypeError("selector members require item_id")
        row = member.get("row", 1)
        width = member.get("width_percent")
        if type(row) is not int or not 1 <= row <= 100:
            raise ValueError("selector row must be a positive integer")
        if width is not None and (type(width) not in {int, float} or not 0 < width <= 100):
            raise ValueError("width_percent must be greater than 0 and at most 100")
        rows.setdefault(row, []).append(member)
    order, widths, budgets = [], {}, {}
    row_count = len(rows)
    last = max(rows, default=1)
    for row in sorted(rows):
        group = rows[row]
        order.extend(group)
        # Leave one percentage point for subpixel rounding. Hints live inside the field.
        budgets[row] = max(0, 99 - (ceil(100 * actions / inner) if row == last else 0))
        manual = sum(member.get("width_percent", 0) for member in group)
        automatic = [member for member in group if "width_percent" not in member]
        if row == last and actions and automatic and (
            (budgets[row] - manual) * inner < 100 * 96 * len(automatic)
        ):
            # Keep at least a button's width per automatic field. Native actions can wrap.
            budgets[row] = 99
            row_count += 2 if apply_button and reset_button and actions > inner else 1
        remaining = budgets[row] - manual
        weights = []
        for m in automatic:
            options = m.get("options") or [m.get("default_value", "")]
            longest = max((len(str(v.get("title", "")) if isinstance(v, Mapping) else str(v))
                           for v in options), default=0)
            title = len(str(m.get("title", ""))) if m.get("show_title", policy["show_title"]) else 0
            if m.get("element") == "date" and (m.get("is_range") or isinstance(m.get("default_value"), Mapping)):
                longest = max(longest, 19)
            # With the title above the field the value has the full row.
            # Reserve room for a dropdown value even before its list loads.
            top = m.get("title_placement", policy["title_placement"]) == "top"
            text = max(14, title, longest) if top else title + longest
            weights.append(max(14, min(48, text + (3 if m.get("hint") else 0) + 6)))
        remaining = max(remaining, len(automatic))
        total_weight = sum(weights)
        for m, weight in zip(automatic, weights):
            available = remaining - len(weights)
            value = 1 + int(available * weight / total_weight)
            widths[m["item_id"]] = str(value)
        if automatic:
            # Give the longest value any integer rounding remainder.
            biggest = automatic[weights.index(max(weights))]["item_id"]
            extra = int(remaining) - sum(int(widths[m["item_id"]]) for m in automatic)
            widths[biggest] = str(int(widths[biggest]) + extra)
        for member in group:
            if "width_percent" in member:
                widths[member["item_id"]] = f"{member['width_percent']:g}"
    return order, widths, budgets, row_count


def selector_height(members: list, row_count: int, policy: Mapping) -> int:
    top_rows = {member.get("row", 1) for member in members
                if member.get("title_placement", policy["title_placement"]) == "top"
                and member.get("show_title", policy["show_title"])}
    return 2 * row_count + len(top_rows)


def _add_selector_group(tab: DashboardTab, item: Mapping[str, Any], *, at: tuple[int, ...],
                        presentation: Mapping[str, Any], registry: OperationRegistry, tab_index: int,
                        native: dict[tuple[int, str, str], dict[str, Any]]) -> dict[str, str]:
    """Compose native SDK members and their wrapper without replacing other tab items."""
    allowed = {"kind", "item_id", "at", "members", "apply_button", "reset_button", "update_on_change",
               "show_group_name", "show_on_tabs", "auto_height", "size"}
    if set(item) - allowed:
        raise ValueError(f"selector_group unsupported fields: {sorted(set(item) - allowed)}")
    members = item.get("members")
    group = item.get("item_id")
    if not isinstance(group, str) or not group or not isinstance(members, list) or not members:
        raise ValueError("selector_group requires item_id and nonempty members")
    policy = presentation["selector"]
    buttons = selector_buttons(item, policy)
    members, widths, _, row_count = selector_layout(members, at[2], policy=policy, **buttons)
    height = selector_height(members, row_count, policy) if len(item["at"]) == 3 else 2 * row_count
    at = (*at[:3], max(at[3], height))
    member_keys = {"item_id", "title", "dataset_id", "field", "param_name", "element", "default_value",
                   "multiselect", "is_range", "options", "operation", "required", "show_title",
                   "title_placement", "inner_title", "hint", "affects", "row", "width_percent", "field_type",
                   "all_option", "all_option_index"}
    for member in members:
        if not isinstance(member, Mapping) or set(member) - member_keys:
            raise ValueError("selector_group/member has unsupported fields")
        if not member.get("item_id") or not member.get("title"):
            raise ValueError("selector_group/member requires stable item_id and title")
        kwargs = deepcopy(dict(member))
        if "hint" in kwargs:
            kwargs["hint"] = hint_text(kwargs["hint"])
        kwargs.pop("row", None)
        kwargs.pop("width_percent", None)
        dataset_id = kwargs.pop("dataset_id", None)
        member_key = (tab_index, group, member["item_id"])
        if kwargs.get("element") == "segmented":
            native[member_key] = _segmented(kwargs, registry)
        elif "all_option" in kwargs or "all_option_index" in kwargs:
            raise ValueError("Only segmented controls support all_option and all_option_index")
        if kwargs.get("element") == "switch":
            # SDK 3.4.0 knows checkbox defaults and dependencies. The V3 switch
            # shares the exact string wire format but has no typed SDK setter.
            state = kwargs.get("default_value")
            if isinstance(state, str) and state in ("true", "false"):
                state = state == "true"
            if type(state) is not bool:
                raise ValueError("switch requires a true or false default_value")
            if control_options(registry, "switch"):
                native[member_key] = {"elementType": "switch"}
            elif not control_options(registry, "checkbox"):
                raise ValueError("native_feature_unavailable: no binary selector in this edition")
            kwargs.update(element="checkbox", default_value=state)
        if "field_type" in kwargs:
            field_type = kwargs.pop("field_type")
            supported = control_options(registry, "date").get("fieldType", {}).get("enum", [])
            if (dataset_id is not None or kwargs.get("element") != "date" or field_type not in supported
                    or field_type not in {"date", "genericdatetime", "datetimetz"}):
                raise ValueError("field_type requires a supported manual date selector")
            native[member_key] = {"fieldType": field_type}
        if dataset_id is not None:
            field = kwargs.get("field")
            if not isinstance(field, Mapping) or not all(field.get(key) for key in ("guid", "data_type", "type")):
                raise ValueError("selector_group/member/field requires guid, data_type and type from Dataset readback")
            kwargs["dataset"] = Dataset(id=dataset_id, result_schema=(dict(field),))
            kwargs["field"] = field["guid"]
        default = kwargs.get("default_value")
        if isinstance(default, Mapping):
            from datalens_sdk.domain.dashboard_types import DateInterval, RelativeDateInterval

            if set(default) - {"start", "end", "relative"} or not {"start", "end"} <= set(default):
                raise ValueError("selector_group/member/default_value requires start/end and optional relative")
            if kwargs.get("is_range") is False:
                raise ValueError("selector_group/member/is_range conflicts with an interval default_value")
            kwargs.setdefault("is_range", True)
            interval = RelativeDateInterval if default.get("relative") else DateInterval
            kwargs["default_value"] = interval(start=default["start"], end=default["end"])
        if isinstance(kwargs.get("affects"), list):
            kwargs["affects"] = tuple(kwargs["affects"])
        kwargs.setdefault("title_placement", policy["title_placement"])
        kwargs.setdefault("show_title", policy["show_title"])
        tab.add_selector(**kwargs, group=group)
    options = {key: item[key] for key in ("update_on_change", "show_group_name", "show_on_tabs", "auto_height")
               if key in item}
    options.update(buttons)
    if single_list_load(registry, apply=buttons["apply_button"], dataset_list=any(
        m.get("dataset_id") and m.get("element", "select") == "select" for m in members
    )):
        options.setdefault("update_on_change", False)
    if isinstance(options.get("show_on_tabs"), list):
        options["show_on_tabs"] = tuple(options["show_on_tabs"])
    tab.add_group_selector(group=group, item_id=group, at=at,
                           size=_tuple(item.get("size"), length=2, name="selector_group.size", optional=True), **options)
    return widths
