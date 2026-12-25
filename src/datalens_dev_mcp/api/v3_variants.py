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


# Older public v2/v3 installs may still serve the reviewed pre-segmented
# controls, HTML envelopes and Wizard settings. Keep the selected wire schema.
_CLOUD = {
    "2": {
        "CreateHtmlPageArgs": "22751c818049e4a9b618bbe1580beaad2a7f600c4113ff98f3943976ea9033d8",
        "DashControlElement": "2b03c1c92c2d5e2288c38860c7f5cb513526e5b6c317a5cfc2b75b6bc5fc3757",
        "GetHtmlPageArgs": "8d2aa2394eea905b1cf018a9388123587e8cfd164f6b750dc913694e2cdc1231",
        "UpdateHtmlPageArgs": "f9307101d773ae66ae98b47c83ddbc94c641b4c61bb4ca732e16bbb358e813a6"
    },
    "3": {
        "CreateHtmlPageArgs": "22751c818049e4a9b618bbe1580beaad2a7f600c4113ff98f3943976ea9033d8",
        "DashControlElementV2": "86aff08134536c94660efe19c5b57df26d328edfbd0691c9d6b371eb773ee264",
        "DataCatalogSearchObjectsArgs": "254d02315e7a0c532e02aec582980aa8a3a714372c5b9b0bd48d12d4c26f63a7",
        "GetHtmlPageArgs": "8d2aa2394eea905b1cf018a9388123587e8cfd164f6b750dc913694e2cdc1231",
        "UpdateHtmlPageArgs": "f9307101d773ae66ae98b47c83ddbc94c641b4c61bb4ca732e16bbb358e813a6",
        "WizardV1CombinedChartLayerSchema": "5ca246addc36ccd7a456305b86693e17a8731e99fa7cb65dc18d5957474022a4",
        "WizardV1ConfigSchema": "5bf08c51788504af82cf7cad7fb252fb03d6176422e37edc3d11cb84bd0e7ed9"
    }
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
