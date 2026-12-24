"""Typed QL creation. Saving a query never executes or verifies it."""
from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy

import datalens_sdk as dl
from datalens_sdk.converter.ql_chart import QLChartConverter

from datalens_dev_mcp.api.connections import connector_features
from datalens_dev_mcp.api.errors import InputContractError
from datalens_dev_mcp.api.schemas import OperationRegistry, resolve
from datalens_dev_mcp.authoring.series import series_legend

VISUALIZATIONS = {"line", "area", "area_100p", "bar", "column", "bar_100p", "column_100p",
                  "pie", "donut", "scatter", "indicator", "treemap", "flat_table"}
ROLES = {"x", "y", "y2", "colors", "labels", "tooltips", "shapes", "dimensions", "measures",
         "points", "size", "flat_table_columns"}
LANGUAGES = {"sql", "promql", "monitoringql"}
POSITIONS = {"auto", "top", "bottom", "left", "right"}


def _text(value, path):
    if not isinstance(value, str) or not value.strip():
        raise InputContractError(f"ql/{path}: nonempty text required")
    return value


def _closed(value, keys, path):
    if not isinstance(value, dict) or set(value) - keys:
        raise InputContractError(f"ql/{path}: invalid object or unsupported field")


def _params(values):
    if not isinstance(values, list):
        raise InputContractError("ql/params must be a list")
    result = []
    for index, item in enumerate(values):
        _closed(item, {"name", "type", "default"}, f"params/{index}")
        name = _text(item.get("name"), f"params/{index}/name")
        default = item.get("default")
        if item.get("type") == "date-interval":
            _closed(default, {"from", "to"}, "params/default")
            for part in ("from", "to"):
                _text(default.get(part), "params/default/" + part)
        elif not isinstance(default, str) or item.get("type") not in {"string", "number"}:
            raise InputContractError("ql/params: string default required for number or string")
        if any(existing.name == name for existing in result):
            raise InputContractError("ql/params: duplicate parameter name")
        result.append(dl.QLParam(name, item["type"], default))
    return result


def _column(item):
    if isinstance(item, str):
        return dl.QLColumn(_text(item, "roles"))
    _closed(item, {"name", "cast"}, "roles")
    return dl.QLColumn(_text(item.get("name"), "roles/name"), cast=item.get("cast", "string"))


def ql_legend_positions(registry: OperationRegistry) -> list:
    """The public QL data schema can be opaque. Never borrow Wizard wire keys."""
    if "createQLChart" not in registry.catalog()["operations"]:
        return []
    request = resolve(registry.get("createQLChart")["request_schema"], registry.schemas)
    for part in request.get("allOf", [request]):
        current = part
        for field in ("data", "extraSettings", "legendPosition"):
            current = resolve(current, registry.schemas).get("properties", {}).get(field, {})
        if current:
            return sorted(POSITIONS.intersection(resolve(current, registry.schemas).get("enum", POSITIONS)))
    return []


def validate_source(connection, language, registry):
    features = connector_features(connection.type, registry)
    if features.get("ql_language") != language:
        raise InputContractError("ql/language: unsupported for the selected connector and installation")
    if language == "sql" and connection.raw.get("raw_sql_level") not in {"dashsql", "readwrite"}:
        raise InputContractError("ql/connection_id: verify SQL read permission and raw_sql_level on the source")


def prepare_ql(client, specification: Mapping, *, name, location, registry: OperationRegistry, connection=None):
    _closed(specification, {"connection_id", "language", "query", "queries", "params", "visualization", "roles",
                            "legend_position", "description"}, "")
    cid = _text(specification.get("connection_id"), "connection_id")
    language = _text(specification.get("language"), "language")
    kind = _text(specification.get("visualization"), "visualization")
    if language not in LANGUAGES or kind not in VISUALIZATIONS:
        raise InputContractError("Unsupported ql/language or ql/visualization")
    if connection is None:
        # This object is used only in the pure static preview. Dispatch re-reads the actual connection.
        types = registry.schemas.get("ConnectionCreate", {}).get("discriminator", {}).get("mapping", {})
        preferred = {"sql": "postgres", "promql": "promql", "monitoringql": "monitoring"}[language]
        connector = next((key for key in (preferred, *types)
                          if connector_features(key, registry).get("ql_language") == language), None)
        if connector is None:
            raise InputContractError("ql/language: unavailable in this edition")
        connection = dl.Connection(id=cid, type=connector)
    else:
        if connection.id != cid:
            raise InputContractError("ql/connection_id differs from the selected source")
        validate_source(connection, language, registry)
    builder = getattr(client.create.ql_chart, kind)(name=name, location=location).connection(connection)
    builder.params(_params(specification.get("params", [])))
    if "description" in specification:
        builder.description(_text(specification["description"], "description"))
    if language == "sql":
        if "queries" in specification:
            raise InputContractError("SQL charts require one query")
        builder.query(_text(specification.get("query"), "query"))
    else:
        queries = specification.get("queries")
        if not isinstance(queries, list) or not queries or "query" in specification:
            raise InputContractError("Prometheus and Monium require named queries")
        outputs = []
        for item in queries:
            _closed(item, {"name", "value", "params", "hidden"}, "queries")
            if type(item.get("hidden", False)) is not bool:
                raise InputContractError("ql/queries/hidden: expected boolean")
            row = {"queryName": _text(item.get("name"), "queries/name"),
                   "value": _text(item.get("value"), "queries/value"),
                   "params": [dict(p.to_mapping()) for p in _params(item.get("params", []))]}
            if any(previous["queryName"] == row["queryName"] for previous in outputs):
                raise InputContractError("ql/queries: duplicate query name")
            if "hidden" in item:
                row["hidden"] = item["hidden"]
            outputs.append(row)
        builder.data({"queries": outputs, "queryValue": "", "chartType": language})
    roles = specification.get("roles")
    _closed(roles, ROLES, "roles")
    for role, values in roles.items():
        if not isinstance(values, list) or not values or not callable(getattr(builder, role, None)):
            raise InputContractError(f"ql/roles/{role}: unsupported or empty section")
        getattr(builder, role)([_column(item) for item in values])
    if kind in {"line", "column", "column_100p", "area", "area_100p"} and not (roles.get("y") or roles.get("y2")):
        raise InputContractError("ql/roles/y: a measure is required")
    if kind in {"bar", "bar_100p"} and not roles.get("x"):
        raise InputContractError("ql/roles/x: a measure is required")
    visual = deepcopy(QLChartConverter.from_domain_create(builder.to_spec()).to_payload()["data"]["visualization"])
    for placeholder in visual["placeholders"]:
        items = placeholder.get("items", [])
        if placeholder.get("required") and not items:
            raise InputContractError(f"ql/roles/{placeholder['id']}: required section")
        capacity = placeholder.get("capacity")
        if isinstance(capacity, int) and capacity > 0 and len(items) > capacity:
            raise InputContractError("ql/roles: section capacity exceeded")
        settings = placeholder.get("settings") or {}
        if "grid" in settings:
            settings["grid"] = "off"
    legend = series_legend(kind, roles)
    if legend is None:
        multi = roles.get("colors") or len(roles.get("y", [])) + len(roles.get("y2", [])) > 1
        legend = "show" if multi else "hide"
    extra = {"titleMode": "hide", "legendMode": legend}
    if "legend_position" in specification:
        position = specification["legend_position"]
        if position not in ql_legend_positions(registry):
            raise InputContractError("native_feature_unavailable: ql/legend_position requires confirmed extraSettings")
        extra.update(legendMode="show", legendPosition=position)
    builder.data({"visualization": visual, "extraSettings": extra})
    payload = QLChartConverter.from_domain_create(builder.to_spec()).to_payload()
    registry.validate("createQLChart", payload)
    return builder, payload
