"""Comparison-only Enterprise v3 alternatives. No routes or credentials come from these models."""
from __future__ import annotations

from copy import deepcopy

from datalens_dev_mcp.api.contracts import REF, digest

# These matching public v3 DTOs differ from the Enterprise SDK subset.
# Never import Cloud endpoints, authorization, optional permissions or flags.
_SHARED = {
    "GetEditorChartArgs", "GetEditorChartResult", "GetQLChartArgs", "GetReportV2Args",
    "GetReportV2Result", "GetWorkbookEntriesEntry", "DatasetRead", "DatasetCreate", "ComponentError",
    "GetEditorChartDataResult",
    "GetStructureItemsResult", "SharedEntryPermissions", "GetLicensesArgs", "LicenseType",
    "LicenseWithLastLogin", "ListCatalogsArgs", "ListCatalogsResult",
}

# SDK 3.4.0 has the new line settings, without Cloud markers, area fills
# or same-weekday comparisons. Compare each complete model, including nested settings.
_SDK_WIZARD = {
    "WizardV1ConfigSchema": "4b57ba01bca4dcee3f7378d9c2c57879dbfd3c2c79144b7334f392ee81996a60",
    "WizardV1CombinedChartLayerSchema": "bf1016cb9339ebce5ce0735dc90fd70c7a27559a5b5fc217179a039a0946b7c3",
}


def entries_with_favorite_notice(original: dict) -> dict:
    expected = deepcopy(original)
    entry = expected["properties"]["entries"]["items"]["anyOf"][1]
    entry["properties"]["isFavorite"]["deprecated"] = True
    return expected


def _exact(active: dict, expected: dict) -> bool:
    # JSON equality distinguishes true from 1, including in policy fields.
    return all(name in active and digest(active[name]) == digest(shape) for name, shape in expected.items())


def enterprise_variants(reference: dict, active: dict, public: dict) -> None:
    """Adjust only the comparison copy. Dispatch still validates both directions against the installation."""
    for name in _SHARED.intersection(active):
        if _exact(active, {name: public[name]}):
            reference[name] = public[name]
    for name, checksum in _SDK_WIZARD.items():
        if name in active and digest(active[name]) == checksum:
            reference[name] = active[name]
    entries = "GetEntriesV2Result"
    if entries in active:
        expected = entries_with_favorite_notice(reference[entries])
        if _exact(active, {entries: expected}):
            reference[entries] = expected

    # Match the complete response, including both direct and inherited bindings.
    bindings = {key: public[key] for key in ("ListAccessBindingsResult", "SubjectWithBindings", "AccessBinding")}
    if _exact(active, bindings):
        reference.update(bindings)
        reference["ListIamAccessBindingsResult"] = bindings["ListAccessBindingsResult"]
    bulk = "GetPermissionsBulkResult"
    if bulk in active:
        expected = deepcopy(reference[bulk])
        expected["properties"]["entries"] = public[bulk]["properties"]["entries"]
        permissions = {bulk: expected, "SharedEntryPermissions": public["SharedEntryPermissions"]}
        if _exact(active, permissions):
            reference.update(permissions)
    _sources(reference, active, public)
    _connections(reference, active, public)


# The installed catalog may be smaller. Only these reviewed local branches
# participate in the new forms, with the connector tags kept distinct from source tags.
_CONNECTORS = frozenset({
    "appmetrica_api", "chyt", "clickhouse", "greenplum", "json_api", "metrika_api", "mssql",
    "mysql", "oracle", "postgres", "promql", "starrocks", "trino", "ydb",
})
_SOURCES = frozenset({
    "APPMETRICA_API", "JSON_API", "METRIKA_API", "PROMQL", "CHYT_YTSAURUS_TABLE_LIST", "CHYT_YTSAURUS_TABLE_RANGE",
    *(kind + "_" + mode for kind in ("CHYT_YTSAURUS", "CH", "GP", "MSSQL", "MYSQL", "ORACLE", "PG", "STARROCKS",
                                     "TRINO", "YDB") for mode in ("TABLE", "SUBSELECT")),
})
_MANAGED = {
    "connection_manager_cloud_id", "connection_manager_connection_id", "connection_manager_delegation_is_set",
    "connection_manager_folder_id", "dlp_managed_cloud_id", "dlp_managed_cluster_id",
    "dlp_managed_connection_manager_connection_id", "dlp_managed_connection_manager_delegation_is_set",
    "dlp_managed_connection_manager_delegation_is_set_current", "dlp_managed_folder_id",
    "mdb_cluster_id", "mdb_folder_id", "mode", "variant", "cloud_id", "folder_id", "service_account_id",
    "delegation_is_set", "cluster_entry_id", "form_fill_mode",
}


def _connector(public: dict, kind: str, suffix: str) -> dict:
    """Project a pinned DTO onto the local connector, including the partial update form."""
    base = "mysql" if kind == "starrocks" else kind
    schema = deepcopy(public[base + suffix])
    if base not in {"clickhouse", "mysql", "postgres", "greenplum", "ydb", "trino"}:
        return schema
    fields = schema["properties"]
    for key in _MANAGED:
        fields.pop(key, None)
    required = set(schema.get("required", [])) - _MANAGED
    if base in {"mysql", "postgres", "trino"}:
        keys = ("auth_type", "host", "port", "username") if base == "trino" else ("username", "password")
        for key in keys:
            fields[key]["type"] = "integer" if key == "port" else "string"
        required.update(keys)
    if base == "trino":
        fields["auth_type"]["enum"].remove(None)
    if base == "ydb":
        fields["ssl_enable"]["default"] = "off"
    if kind == "starrocks":
        del fields["enforce_collate"]
        fields["listing_sources"] = {"type": "string", "enum": ["off", "on"], "default": "on"}
        fields["password"]["type"] = ["string", "null"]
        required.remove("password")
        if suffix != "2":
            fields["type"]["const"] = kind
    if suffix != "2":
        last = "options" if suffix == "1" else "type"
        schema["required"] = [*sorted(required - {last}), last]
    return schema


def _variants(active: dict, name: str, kinds: frozenset[str], suffix: str) -> list[str]:
    """Reject duplicate, anonymous and unreviewed alternatives before comparing the whole union."""
    branches = active.get(name, {}).get("anyOf" if name == "ConnectionUpdate" else "oneOf")
    if not isinstance(branches, list) or not branches or len(branches) > len(kinds):
        return []
    known = {REF + kind + suffix: kind for kind in kinds}
    selected = []
    for item in branches:
        ref = item.get("$ref") if isinstance(item, dict) else None
        if not isinstance(ref, str) or ref not in known or known[ref] in selected:
            return []
        selected.append(known[ref])
    return selected


def _union(public: dict, name: str, kinds: list[str], suffix: str) -> dict:
    mapping = {kind: REF + kind + suffix for kind in kinds}
    branches = [{"$ref": ref} for ref in mapping.values()]
    if name == "ConnectionUpdate":
        return {"anyOf": branches}
    return {**public[name], "oneOf": branches,
            "discriminator": {**public[name]["discriminator"], "mapping": mapping}}


def _connections(reference: dict, active: dict, public: dict) -> None:
    for name, suffix in (("ConnectionCreate", ""), ("ConnectionRead", "1"), ("ConnectionUpdate", "2")):
        kinds = _variants(active, name, _CONNECTORS, suffix)
        if not kinds:
            continue
        expected = {name: _union(public, name, kinds, suffix)}
        expected.update({kind + suffix: _connector(public, kind, suffix) for kind in kinds})
        if name == "ConnectionRead":
            expected.update({k: public[k] for k in ("ConnectionOptions", "RequiredParameterInfo", "QueryTypeInfo")})
        if _exact(active, expected):
            reference.update(expected)
    created = "ConnectionCreateResponse"
    if _exact(active, {created: public[created]}):
        reference["CreateConnectionResult"] = public[created]


def _sources(reference: dict, active: dict, public: dict) -> None:
    for name, suffix in (("DataSource", "1"), ("DataSourceStrict", "")):
        kinds = _variants(active, name, _SOURCES, suffix)
        if not kinds:
            continue
        expected = {name: _union(public, name, kinds, suffix)}
        for tag in ("STARROCKS_SUBSELECT", "STARROCKS_TABLE"):
            if tag in kinds:
                model = deepcopy(public[tag.replace("STARROCKS", "PG") + suffix])
                model["properties"]["source_type"]["const"] = tag
                expected[tag + suffix] = model
        if _exact(active, expected):
            reference.update(expected)
    for name, field, allowed in (
        ("CompatConnectionTypeListItem", "conn_type", _CONNECTORS | {"unknown"}),
        ("CompatSourceTypeListItem", "source_type", _SOURCES),
    ):
        shape = active.get(name, {})
        properties = shape.get("properties")
        entry = properties.get(field) if isinstance(properties, dict) else None
        tags = entry.get("enum") if isinstance(entry, dict) else None
        if (isinstance(tags, list) and tags and all(isinstance(tag, str) and tag in allowed for tag in tags)
                and len(set(tags)) == len(tags)):
            expected = {"type": "object", "properties": {field: {"type": "string", "enum": tags}}}
            if _exact(active, {name: expected}):
                reference[name] = expected
