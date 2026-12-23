"""Connector-specific checks for new arguments and existing snapshots."""
from __future__ import annotations

import re
from copy import deepcopy
from typing import Any

from datalens_dev_mcp.api.errors import InputContractError
from datalens_dev_mcp.api.schemas import OperationRegistry, ProviderValidator, resolve

CREDENTIAL_KEYS = frozenset({
    "password", "passwd", "secret", "token", "iam_token", "access_token", "refresh_token", "jwt",
    "oauth_token", "api_key", "apikey", "private_key", "client_secret", "credentials", "privatekey",
    "authorization", "cookie", "cookies", "secure_params", "auth_header", "ssl_ca", "client_key",
    "clientsecret", "accesstoken", "refreshtoken", "locktoken", "satoken",
})


def clean_connection(snapshot: dict, *, current: dict | None = None, reading: bool = False) -> dict:
    """Never echo credentials, match masked secrets as values, or copy saved placeholders into writes."""
    result = {}
    for key, value in snapshot.items():
        if key.lower() in CREDENTIAL_KEYS:
            if reading or (current is not None and key in current and current[key] == value):
                continue
            if value == {"$protected_value": "unverifiable"} or (
                isinstance(value, str) and re.fullmatch(
                    r"(?i)(?:[*•●]{2,}|<redacted>|\[redacted\]|redacted|<hidden>|__hidden__|__masked__)", value.strip())
            ):
                raise InputContractError(f"connection/{key}: masked credential is not a writable value")
        if isinstance(value, dict):
            previous = current.get(key) if isinstance(current, dict) else None
            value = clean_connection(value, current=previous if isinstance(previous, dict) else None, reading=reading)
        elif isinstance(value, list):
            value = [clean_connection(item, reading=reading) if isinstance(item, dict) else item for item in value]
        result[key] = value
    return result


def connection_parameters(specification: dict[str, Any], name: str, registry: OperationRegistry) -> dict:
    """Only the destination can supply location and the outer draft can supply the new name."""
    if not isinstance(specification, dict) or set(specification) != {"type", "parameters"}:
        raise InputContractError("connection requires type and parameters")
    kind, parameters = specification["type"], specification["parameters"]
    if not isinstance(kind, str) or not isinstance(parameters, dict):
        raise InputContractError("connection/type must be a string and parameters an object")
    shape = resolve(registry.get("createConnection")["request_schema"], registry.schemas)
    ref = shape.get("discriminator", {}).get("mapping", {}).get(kind)
    if not ref:
        raise InputContractError("connection/type is not available in this installation")
    contract = resolve({"$ref": ref}, registry.schemas)
    properties = contract["properties"]
    if kind == "ydb" and properties.get("ssl_enable", {}).get("default") == "off" and "ssl_enable" not in parameters:
        raise InputContractError("connection/parameters/ssl_enable: choose TLS explicitly on this installation")
    reserved = {"type", "name", "key", "id", "dir_path", "collection_id", "workbook_id", "meta"}
    if "dir_path" in contract.get("required", []):
        reserved.discard("dir_path")
    for key in parameters:
        if key not in properties or key in reserved or properties[key].get("readOnly"):
            raise InputContractError(f"connection/parameters/{key}: unavailable or managed field")
    inputs = {"name": name, "type": kind, **clean_connection(deepcopy(parameters))}
    # In the older Enterprise contract dir_path is required even when the
    # location is supplied by the owner's SDK converter. Check the actual location at dispatch.
    partial = {**contract, "required": [k for k in contract.get("required", []) if k not in reserved and k != "dir_path"]}
    validator = ProviderValidator({"components": {"schemas": registry.schemas}, "allOf": [partial]})
    error = next(validator.iter_errors(inputs), None)
    if error:
        path = "/".join(str(item) for item in error.absolute_path)
        if error.validator == "required":
            path = next((key for key in error.validator_value if key not in inputs), path)
        raise InputContractError(f"connection/parameters/{path}: {error.validator}")
    return inputs


def prepare_connection(draft: dict, name: str, location, registry: OperationRegistry, *, installation: str):
    """Use the SDK where its serialized request exactly represents the typed connector."""
    from datalens_sdk.converter.connection import ConnectionConverter
    from datalens_sdk.domain.specs.raw_resource import RawCreateSpec

    if "snapshot" in draft:
        raise InputContractError("Use either connection or a compatible source snapshot")
    inputs = connection_parameters(draft["connection"], name, registry)
    key = {"collection": "collection_id", "path": "dir_path", "workbook": "workbook_id"}[location.kind]
    if key in inputs and inputs[key] != location.value:
        raise InputContractError("connection/parameters/dir_path conflicts with destination.path")
    wire = {**inputs, key: location.value}
    mapping = resolve(registry.get("createConnection")["request_schema"], registry.schemas)["discriminator"]["mapping"]
    contract = resolve({"$ref": mapping[inputs["type"]]}, registry.schemas)
    if "dir_path" in contract.get("required", []) and not wire.get("dir_path"):
        raise InputContractError("connection/parameters/dir_path is required for this connector and API version")
    registry.validate("createConnection", wire)
    # SDK raw imports require a source identity, never transmitted in a create request.
    snapshot = {**inputs, "id": "typed-connection-template"}
    if inputs["type"] not in OperationRegistry.load(installation).schemas["ConnectionCreate"]["discriminator"]["mapping"]:
        return None, wire
    sdk_wire = ConnectionConverter.from_raw_create(
        RawCreateSpec(response_snapshot=snapshot, name=name, location=location),
        overrides=None, installation=installation,
    ).to_payload()
    return (snapshot if sdk_wire == wire else None), wire


def connection_update_fields(latest: dict, proposed: dict, registry: OperationRegistry) -> dict:
    """Send the requested delta plus only fields required by the active connector."""
    kind = latest.get("type")
    if proposed.get("type") != kind:
        raise InputContractError("Connection type cannot change in an existing connector")
    if kind not in registry.schemas.get("ConnectionCreate", {}).get("discriminator", {}).get("mapping", {}):
        raise InputContractError("The selected installation does not confirm the connector type")
    contract = registry.connection_update_schema(kind)
    changed = {key: value for key, value in proposed.items() if key != "name"
               and (key not in latest or value != latest[key] or type(latest[key]) is not type(value))}
    if not changed:
        return {}
    reserved = {"id", "key", "workbook_id", "collection_id", "dir_path", "created_at", "updated_at", "meta"}
    for key in changed:
        prop = contract["properties"].get(key)
        if prop is None or prop.get("readOnly") or key in reserved:
            raise InputContractError(f"connection/{key}: unsupported update field")
    for key in contract.get("required", []):
        if key not in changed:
            if key in reserved or key.lower() in CREDENTIAL_KEYS or key not in latest:
                raise InputContractError(f"connection/{key}: required for this connector update")
            changed[key] = latest[key]
    registry.validate("updateConnection", {"connectionId": latest["id"], "data": changed}, connector_type=kind)
    return changed


# Dataset source discriminators differ from connection discriminators. Intersect
# these families with the selected schema; a DTO alone does not authorize access.
_SOURCE_PREFIX = {
    "clickhouse": "CH", "postgres": "PG", "greenplum": "GP", "chyt": "CHYT_YTSAURUS",
    "ch_billing_analytics": "CH_BILLING_ANALYTICS", "ch_ya_music_podcast_stats": "CH_YA_MUSIC_PODCAST_STATS",
    "usage_analytics_detailed": "CH_USAGE_TRACKING", "usage_analytics_light": "CH_USAGE_TRACKING_AGG",
    "bitrix24": "BITRIX_GDS", "equeo": "EQUEO_CH", "extractor1c": "EXTRACTOR_1C_CH",
    "moysklad": "MOYSKLAD_CH", "kontur_market": "KONTUR_MARKET_CH", "smb_heatmaps": "CH_SMB_HEATMAPS",
}
QL_ONLY = {"promql": "promql", "monitoring": "monitoringql", "monitoring_ext": "monitoringql"}


def connector_features(kind: str, registry: OperationRegistry) -> dict:
    """Separate advertised SQL levels from the actual level selected on a connection."""
    root = registry.schemas.get("ConnectionCreate", {})
    ref = root.get("discriminator", {}).get("mapping", {}).get(kind)
    if not ref:
        return {"type": kind, "status": "not_in_schema"}
    create = resolve({"$ref": ref}, registry.schemas)
    props = create.get("properties", {})
    allowed = registry.schemas.get("DataSourceStrict", {}).get("discriminator", {}).get("mapping", {})
    prefix = _SOURCE_PREFIX.get(kind, kind.upper())
    aliases = {prefix + suffix for suffix in ("", "_TABLE", "_TABLE_LIST", "_TABLE_RANGE", "_SUBSELECT")}
    sources = sorted(aliases.intersection(allowed)) if kind not in QL_ONLY else []
    levels = resolve(props.get("raw_sql_level", {}), registry.schemas).get("enum", [])
    ql_language = QL_ONLY.get(kind, "sql" if "dashsql" in levels else None)
    return {"type": kind, "status": "schema_available", "sources": sources,
            "dataset": bool(sources) if sources or kind in QL_ONLY else None,
            "required": sorted(create.get("required", [])), "parameters": sorted(props),
            "modes": props.get("mode", {}).get("enum", []), "sql_levels": levels,
            "ql_language": ql_language, "source_access": "requires_verification",
            "ai_access_levels": props.get("ai_access_level", {}).get("enum", []),
            "extract": False if kind in QL_ONLY else None}


def validate_dataset_source(connection, source_type: str, registry: OperationRegistry) -> None:
    kind = getattr(connection, "type", "")
    if kind in QL_ONLY:
        raise InputContractError("Monium and Prometheus require a QL chart, not a Dataset")
    features = connector_features(kind, registry)
    if not isinstance(source_type, str) or source_type.upper() not in features.get("sources", ()):
        raise InputContractError("The dataset source type is unavailable for this connector")
    raw = getattr(connection, "raw", {})
    if raw.get("options", {}).get("allow_dataset_usage") is False:
        raise InputContractError("connection.options.allow_dataset_usage disables Dataset creation")
    if source_type.upper().endswith("_SUBSELECT") and raw.get("raw_sql_level") == "off":
        raise InputContractError("connection.raw_sql_level disables subqueries")
