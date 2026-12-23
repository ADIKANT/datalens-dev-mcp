"""Reviewed schema differences. Never replace the installed schema used for dispatch."""
from __future__ import annotations

from copy import deepcopy

from datalens_dev_mcp.api.contracts import digest

# Optional properties absent in earlier Enterprise documents. These objects
# are open in Swagger, so guard against silently sending an unsupported option.
_WIZARD = {"paletteManualValues", "labelsDisplayMode", "labelsSelectionRules", "legendPosition",
           "barSettings", "minRadius", "maxRadius"}
_OPTIONAL = {
    "DatasetContentInternal": {"rls"},
    "DashTabControlItemV2": {"hiddenOnMobile"},
    "DashTabGroupControlItemV2": {"hiddenOnMobile"},
    "DashTabItemV2": {"hiddenOnMobile"},
    **{name: _WIZARD for name in ("WizardFieldSchema", "WizardPseudoFieldSchema", "WizardV1ConfigSchema",
                                  "WizardV1GeolayerLayerSchema", "WizardV1CombinedChartLayerSchema")},
}
_UNIONS = {"ConnectionCreate", "ConnectionRead", "ConnectionUpdate", "DataSourceStrict", "DataSource"}
_CONNECTORS = {"clickhouse", "greenplum", "mysql", "postgres", "trino", "ydb"}


def _omit_optional(old, new, fields, guarded):
    """Match only named optional properties at their original schema locations."""
    if isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
        for left, right, target in zip(old, new, guarded):
            _omit_optional(left, right, fields, target)
    if not isinstance(old, dict) or not isinstance(new, dict):
        return
    if isinstance(new.get("properties"), dict) and isinstance(old.get("properties"), dict):
        for key in fields.intersection(old["properties"]) - new["properties"].keys():
            if key not in old.get("required", ()):
                del old["properties"][key]
                guarded["properties"][key] = False
    for key in old.keys() & new.keys():
        _omit_optional(old[key], new[key], fields, guarded[key])


def _subset(old: dict, new: dict) -> None:
    """A smaller connector catalog must retain each surviving tag and its original target."""
    branches = new.get("oneOf")
    if not isinstance(branches, list) or not branches:
        return
    if not all(isinstance(v, dict) and set(v) == {"$ref"} and isinstance(v["$ref"], str) for v in branches):
        return
    refs = {v["$ref"] for v in branches}
    if len(refs) != len(branches) or not refs < {v["$ref"] for v in old["oneOf"]}:
        return
    mapping = {k: ref for k, ref in old["discriminator"]["mapping"].items() if ref in refs}
    if set(mapping.values()) != refs or new.get("discriminator") != {**old["discriminator"], "mapping": mapping}:
        return
    old["oneOf"] = [v for v in old["oneOf"] if v["$ref"] in refs]
    old["discriminator"]["mapping"] = mapping


def local_connector(name: str, original: dict) -> dict:
    """Self-managed connectors lack cloud folders and managed credentials."""
    schema = deepcopy(original)
    kind = name.rstrip("12")
    if kind not in _CONNECTORS:
        return schema
    properties = schema["properties"]
    required = set(schema["required"])
    managed = {"mdb_cluster_id", "mdb_folder_id", "connection_manager_cloud_id", "connection_manager_folder_id",
               "connection_manager_connection_id", "connection_manager_delegation_is_set"}
    if kind in {"trino", "ydb"}:
        managed.update({"cloud_id", "folder_id", "service_account_id", "delegation_is_set"})
    for key in managed:
        properties.pop(key, None)
    required -= managed
    if kind in {"mysql", "postgres", "trino"}:
        for key in (("username", "port") if kind == "trino" else ("username", "password")):
            properties[key]["type"] = "integer" if key == "port" else "string"
            required.add(key)
    if kind == "trino":
        required.add("auth_type")
    if kind == "ydb":
        properties["ssl_enable"]["default"] = "off"
    schema["required"] = sorted(required - {"dir_path"}) + (["dir_path"] if "dir_path" in required else [])
    return schema


# These complete public components have independent synthetic contract tests.
# Both versions add the segmented selector and split revision publication from
# HTML content saves. A v2 publication still cannot overwrite unreadable content.
_CLOUD_HTML_UPDATE = "289db89c9b070099ccab5953e2d75096bbb11a7844d5fb5257afae17cd98cf4b"
_CLOUD = {
    "2": {
        "DashControlElement": "f74894f813188b9cd7c0269defc9afd8e30f99f530334b9dbe2f2a7d6014ddb4",
        "GetHtmlPageArgs": "9cdb4ac4c649e23d1c77c9ef2498fceaa01f306437155eb8f38098b424fdbc37",
        "CreateHtmlPageArgs": "6181a4deaeb5805b44254f5cdb30ebb3512b66b378846e4cabbe1c0d0dfc0a8b",
        "UpdateHtmlPageArgs": _CLOUD_HTML_UPDATE,
    },
    "3": {
        "DashControlElementV2": "c445767792b899c440b7097dc4967ce3a59b9025e50f0d902fa456bf5cbce9ec",
        "UpdateHtmlPageArgs": _CLOUD_HTML_UPDATE,
        "WizardV1ConfigSchema": "385da636430c5714497e9364c92b7f85f22e2767a582995439460da0ca66ba6d",
    },
}


def comparison_schemas(edition: str, packaged: dict, active: dict, *, version: str = "3") -> tuple[dict, dict]:
    """Prepare the comparison baseline and request-only guards without changing either catalog."""
    reference = dict(packaged)
    guards = {}
    if edition == "yacloud":
        for name, checksum in _CLOUD.get(version, {}).items():
            if name in active and digest(active[name]) == checksum:
                reference[name] = active[name]
        return reference, guards
    if version != "3":
        return reference, guards

    for name in packaged.keys() & active.keys():
        actual = active[name]
        if packaged[name] == actual:
            continue
        if name in _OPTIONAL:
            expected, guarded = deepcopy(packaged[name]), deepcopy(actual)
            _omit_optional(expected, actual, _OPTIONAL[name], guarded)
            reference[name] = expected
            if guarded != actual:
                guards[name] = guarded
        elif name == "EntryLocationIdentifiers":
            expected = deepcopy(packaged[name])
            del expected["properties"]["key"]
            expected["required"] = ["workbookId", "name"]
            if actual in (expected, {**expected, "required": ["name", "workbookId"]}):
                reference[name] = expected
                guards[name] = {**actual, "properties": {**actual["properties"], "key": False}}
        elif name == "DashControlElementV2":
            expected = deepcopy(packaged[name])
            expected["oneOf"] = [v for v in expected["oneOf"]
                                 if v["properties"]["elementType"]["enum"] != ["switch"]]
            if actual == expected:
                reference[name] = expected
        elif name in {"GetDashboardV2Args", "GetDashboardV2Result", "GetWizardChartV1Args", "GetWizardChartV1Result"}:
            field = "includeFavorite" if name.endswith("Args") else "isFavorite"
            if isinstance(actual.get("properties"), dict) and actual["properties"].get(field) == {"type": "boolean"}:
                reference[name] = deepcopy(packaged[name])
                reference[name]["properties"][field].pop("deprecated", None)
        elif name in _UNIONS:
            reference[name] = deepcopy(packaged[name])
            _subset(reference[name], actual)
        elif name.rstrip("12") in _CONNECTORS:
            expected = local_connector(name, packaged[name])
            if actual == expected:
                reference[name] = expected
    return reference, guards
