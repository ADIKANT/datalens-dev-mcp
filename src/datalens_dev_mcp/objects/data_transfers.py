"""Review one transfer against the current source, destination and collection."""

from __future__ import annotations

from datalens_dev_mcp.api.errors import DataLensSafetyError, InputContractError
from datalens_dev_mcp.api.private import check_portable
from datalens_dev_mcp.objects import catalogs, environments, platform_operations, transfer_inventory
from datalens_dev_mcp.objects.access import effective
from datalens_dev_mcp.objects.inventory import fingerprint, require_right
from datalens_dev_mcp.objects.platform_access import (
    authorized,
    inventory,
    matches,
    permission,
    projected,
    require,
    unique_name,
)
from datalens_dev_mcp.objects.preview import check_scope, preview_result
from datalens_dev_mcp.objects.transfer_rules import (
    CONNECTORS,
    MODES,
    mode_config,
    normalized,
    select_tables,
    wire_config,
)
from datalens_dev_mcp.operation_store import OperationStore

_ACTIONS = {
    "create": "createDataTransfer",
    "update": "updateDataTransfer",
    "activate": "activateDataTransfer",
    "deactivate": "deactivateDataTransfer",
    "delete": "deleteDataTransfer",
}
_CONFIG = {"mode", "tables", "all_tables", "schedule_utc", "time_zone", "incremental_tables"}
_ACTIVE = {"RUNNING", "SNAPSHOTTING", "PREPARING"}


def _inventory(runtime, collection):
    require(runtime, "listDataTransfers")
    rows = inventory(
        lambda opts: runtime.api.read("listDataTransfers", opts),
        "transfers",
        {"collectionId": collection, "pageSize": "100"},
    )
    if any(row["collectionId"] != collection for row in rows.values()):
        raise DataLensSafetyError("Data transfer inventory includes another collection")
    return rows


def _source(runtime, connection_id, database):
    request = {"connectionId": connection_id}
    raw = runtime.api.read("getConnection", request)
    registry = runtime.api.capabilities.registry if runtime.api.capabilities else runtime.api.operation_registry
    connector = registry.connection_kind(raw, request)
    if connector not in CONNECTORS or raw.get("id") != connection_id:
        raise DataLensSafetyError("Check the connection ID and supported transfer source")
    if raw.get("db_name") and raw["db_name"] != database:
        raise DataLensSafetyError("The selected database differs from the reviewed connection")
    permissions = runtime.api.read("getEntriesPermissions", {"entryIds": [connection_id]})
    if (
        set(permissions) != {connection_id}
        or permissions[connection_id].get("permissions", {}).get("execute") is not True
    ):
        raise DataLensSafetyError("Source execution permission was not confirmed")
    return connector, fingerprint(
        {
            k: raw.get(k)
            for k in ("id", "type", "db_type", "db_name", "host", "port", "username", "mdb_cluster_id", "updated_at", "options")
        }
    )


def _configuration(runtime, change, row):
    previous = row.get("config")
    if previous:
        if (
            change["environment_id"] != row["cloudEnvironmentId"]
            or change["namespace_id"] != previous["destination"]["icebergNamespace"]["namespaceId"]
        ):
            raise DataLensSafetyError("Transfer environment or namespace does not match the reviewed destination")
        endpoint = previous["source"]["endpoint"]
        selected = previous["source"][endpoint]
        kind, signature = _source(runtime, selected["connectionId"], selected["database"])
        if endpoint != kind + "Connection":
            raise DataLensSafetyError("Transfer source type changed")
        config = wire_config(previous)
    else:
        kind, signature = _source(runtime, change["connection_id"], change["database"])
        selected = {"connectionId": change["connection_id"], "database": change["database"]}
        if "slot_byte_lag_limit" in change:
            selected["slotByteLagLimit"] = str(change["slot_byte_lag_limit"])
        if "collapse_inherit_table" in change:
            selected["collapseInheritTable"] = change["collapse_inherit_table"]
        config = {
            "source": {kind + "Connection": selected},
            "destination": {"icebergNamespace": {"namespaceId": change["namespace_id"]}},
        }
    tables = select_tables(change, previous)
    mode = mode_config(change, previous, tables, kind)
    if tables or previous:
        config["tables"] = tables
    config["type"] = mode
    env = environments.get(runtime, change["environment_id"], ready=True)
    catalog = catalogs.all_catalogs(runtime, env["id"]).get(change["catalog_id"])
    if not catalog:
        raise DataLensSafetyError("Verify the destination REST catalog in the selected environment")
    permission(catalog, "edit")
    return (
        config,
        kind,
        [signature, env["id"], env["updatedAt"], catalog["id"], catalog.get("permissions"), catalog.get("updatedAt")],
    )


def _review(runtime, change):
    action = change["action"]
    method = _ACTIONS[action]
    registry = require(runtime, method, mutate=True)
    check_portable(change)
    key = change.get("transfer_id")
    row = transfer_inventory.get(runtime, key) if key else {}
    collection = row.get("collectionId") or change["collection_id"]
    rights = effective(runtime, "entry" if key else "collection", key or collection)
    if key:
        role = "delete" if action == "delete" else "update"
        if "edit" in rights:
            role = "admin" if action == "delete" else "edit"
        require_right(rights, role)
    else:
        require_right(rights, "createSharedEntry")
    state = row.get("status")
    if state in ("DELETING", "CREATING", "STOPPING", "TRANSFER_STATUS_UNSPECIFIED", "UNKNOWN"):
        raise DataLensSafetyError("Wait for a stable data transfer before changing it")
    if action == "deactivate" and state not in _ACTIVE:
        raise DataLensSafetyError("There is no running data transfer to stop")
    if action == "activate" and state not in {"CREATED", "STOPPED", "PAUSED", "ERROR"}:
        raise DataLensSafetyError("A running or completed transfer cannot be started again implicitly")
    if (action == "delete" or action == "update" and _CONFIG.intersection(change)) and state in _ACTIVE:
        raise DataLensSafetyError("Stop the running copy before deletion or reconfiguration")
    config_change = bool(action in ("create", "activate") or action == "update" and _CONFIG.intersection(change))
    if action == "update" and (set(change) & {"catalog_id", "namespace_id", "environment_id"}) != (
        {"catalog_id", "namespace_id", "environment_id"} if config_change else set()
    ):
        raise InputContractError(
            "Specify environment, catalog and namespace for transfer settings, omit them for labels only"
        )
    current = row.get("config")
    source_evidence = None
    kind = None
    config = None
    needs = set()
    warnings = []
    if config_change:
        config, kind, source_evidence = _configuration(runtime, change, row)
        needs.update({"namespace_verified", "source_tables_verified"})
        warnings.append(
            "Verify the namespace in this catalog, actual tables, keys, filters, write mode and schema compatibility at the source and destination"
        )
        if not config.get("tables"):
            needs.add("allow_all_tables")
        if "increment" in config["type"]:
            needs.add("replication_verified")
            warnings.append(
                "Confirm CDC availability, primary key, replication role and WAL retention. Continuous changes exclude the initial snapshot"
            )
        if "regular" in config["type"]:
            if config["type"]["regular"].get("tables"):
                needs.add("cursor_verified")
                warnings.append(
                    "Verify each cursor exists, is monotone and never NULL. Rows at the preceding cursor value are excluded"
                )
            if action != "activate":
                needs.add("allow_schedule")
    if action == "activate":
        needs.update({"allow_destination_change", "allow_cost"})
    if action == "deactivate":
        needs.add("allow_disruption")
    if action == "delete":
        needs.add("allow_data_loss")
    others = _inventory(runtime, collection) if action in ("create", "delete") else {}
    if action == "create":
        unique_name(others, change["name"])
        body = {
            "name": change["name"],
            "collectionId": collection,
            "config": config,
            **{k: change[k] for k in ("labels", "description") if k in change},
        }
    else:
        body = {"id": key}
    if action == "delete" and (key not in others or others[key] != row):
        raise DataLensSafetyError("Transfer membership or status changed during deletion review")
    if action == "update":
        if {"labels", "remove_label_keys"}.intersection(change):
            labels = {**row["labels"], **change.get("labels", {})}
            for label in change.get("remove_label_keys", []):
                if label not in row["labels"] or label in change.get("labels", {}):
                    raise InputContractError("Review the exact labels to remove")
                del labels[label]
            if labels != row["labels"]:
                body["labels"] = labels
        if config is not None:
            old = wire_config(current)
            for field in ("tables", "type"):
                if config.get(field) != old.get(field):
                    body[field] = config[field]
        paths = sorted(set(body) - {"id"})
        if not paths:
            raise InputContractError("No data transfer change was found")
        body["updateMask"] = {"paths": paths}
    registry.validate(method, body)
    chosen = next(iter(config["type"])) if config else current["type"]["type"]
    mode = next(k for k, v in MODES.items() if v == chosen)
    preserved = sorted(set(others) - {key})
    summary = preview_result(
        runtime,
        change,
        evidence=[row, rights, source_evidence, body, preserved],
        current=row or None,
        mode=mode,
        source_type=kind,
        initial_snapshot=mode != "cdc",
        time_zone="UTC" if mode == "regular" else None,
        starts_copy=action == "activate",
        schedule_retained=action == "deactivate" and mode == "regular",
        cost_estimate=None,
        required_authority=sorted(needs),
        warnings=warnings,
        confirmed_delete=key if action == "delete" else None,
    )
    expected = {}
    if action != "delete":
        expected = {
            "collectionId": collection,
            "name": change.get("name", row.get("name")),
            "cloudEnvironmentId": change.get("environment_id", row.get("cloudEnvironmentId")),
            "config": normalized(config or current),
            "labels": body.get("labels", row.get("labels", {})),
        }
        if "description" in body or row:
            expected["description"] = body.get("description", row.get("description"))
    return summary, body, projected(expected), preserved


def preview(runtime, **change):
    return _review(runtime, change)[0]


def apply(runtime, change, provider_scope, preview_digest, operation_id=None, **grants):
    scope = check_scope(runtime, provider_scope)
    plan, body, expected, preserved = _review(runtime, change)
    authorized(plan, preview_digest, grants)
    action = change["action"]
    key = body.get("id")
    collection = body.get("collectionId") or plan["current"]["collectionId"]
    target = key or fingerprint([collection, body["name"].casefold()])
    with OperationStore().domain_claim(
        scope, operation_id, "data_transfer", change, targets=("transfer:" + target,)
    ) as (record, prior):
        if prior:
            return prior
        reply = runtime.api.write(_ACTIONS[action], body)
        return platform_operations.accepted(
            runtime,
            record,
            reply,
            resource_type="transfer",
            resource_id=key,
            collection_id=collection,
            action=action,
            expected=expected,
            preserved=preserved if action == "delete" else [],
        )


def _same(row, expected):
    return matches({**row, "config": normalized(row["config"])}, expected)


def observe(runtime, info):
    key = platform_operations.target(info, "transferId", "dataTransferId", "id", "resourceId")
    action = info["action"]
    if action == "delete":
        remaining = _inventory(runtime, info["collection_id"])
        ok = key not in remaining and set(info["preserved"]) <= set(remaining)
        return ("completed" if ok else "inconclusive"), {"absence_confirmed": ok}
    if not key and action == "create":
        rows = _inventory(runtime, info["collection_id"])
        found = [k for k, row in rows.items() if _same(row, info["expected"])]
        key = found[0] if len(found) == 1 else None
    if not key:
        return "inconclusive", {}
    row = transfer_inventory.get(runtime, key)
    state = row["status"]
    result = {"resource_id": key, "resource_status": state, "copy_complete": state == "DONE"}
    if state == "ERROR":
        return "failed", result
    if state in ("CREATING", "PREPARING", "STOPPING"):
        return "running", result
    if not _same(row, info["expected"]):
        return "inconclusive", result
    if action == "activate" and state not in ("RUNNING", "DONE", "SNAPSHOTTING"):
        return "inconclusive", result
    if action == "deactivate" and state not in ("STOPPED", "PAUSED"):
        return "inconclusive", result
    if action == "create" and state != "CREATED":
        return "inconclusive", result
    if state in ("UNKNOWN", "TRANSFER_STATUS_UNSPECIFIED", "DELETING"):
        return "inconclusive", result
    return "completed", result
