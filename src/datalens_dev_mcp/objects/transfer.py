"""Provider-native workbook transfer. Process status, transport integrity and readback are separate."""

from __future__ import annotations

import os
from collections import Counter
from pathlib import Path

from datalens_dev_mcp.api.discovery import unavailable
from datalens_dev_mcp.api.errors import DataLensApiError, DataLensSafetyError, InputContractError, safe_diagnostic_id
from datalens_dev_mcp.api.evidence import json_bytes, private_result
from datalens_dev_mcp.api.private import check_portable, private_json
from datalens_dev_mcp.objects.inventory import (
    destination,
    external_links,
    fingerprint,
    permission,
    structure,
    workbook_entries,
)
from datalens_dev_mcp.objects.navigation import invalid, navigation, tenant_details
from datalens_dev_mcp.objects.relations import object_identity
from datalens_dev_mcp.operation_store import OperationStore

# Documented transfer exclusions. Other connector availability is resolved on the destination.
_EXCLUDED = {
    "ydb",
    "metrika_api",
    "appmetrica_api",
    "ch_ya_music_podcast_stats",
    "ch_billing_analytics",
    "usage_analytics_detailed",
    "usage_analytics_light",
    "speechsense",
    "extractor1c",
    "moysklad",
    "equeo",
    "kontur_market",
}
_CREATORS = {
    "dataset": "createDataset",
    "editor_chart": "createEditorChart",
    "wizard_chart": "createWizardChart",
    "ql_chart": "createQLChart",
    "connection": "createConnection",
    "dashboard": "createDashboard",
    "report": "createReport",
    "html_page": "createHtmlPage",
    "sql_query": "createSqlQuery",
}


def _member(row):
    return {
        "scope": row["scope"],
        "type": row["type"],
        "family": object_identity(row)[1],
        "name": (row.get("displayKey") or row.get("key") or "").rsplit("/", 1)[-1],
    }


def _members(entries):
    return {k: _member(row) for k, row in sorted(entries.items())}


def _configuration(runtime, entries, *, aliases=None):
    """Compare saved documents without storing their data or treating new native entry IDs as edits."""
    aliases = aliases or {}

    def normalize(value):
        if isinstance(value, str):
            return aliases.get(value, value)
        if isinstance(value, list):
            return [normalize(x) for x in value]
        if isinstance(value, dict):
            return {aliases.get(k, k): normalize(v) for k, v in value.items()}
        return value

    keys = sorted(key for key, row in entries.items() if row["scope"] != "connection")
    signatures = {}
    for offset in range(0, len(keys), 50):
        batch = keys[offset : offset + 50]
        request = {"ids": batch, "includeData": True, "includeLinks": True, "pageSize": 50}
        visited = set()
        for _ in range(50):
            raw = runtime.api.read("getEntries", request)
            for row in raw["entries"]:
                key = row["entryId"]
                if key not in batch or key in signatures:
                    raise invalid("Unexpected or repeated entry in settings comparison")
                if row.get("isLocked") or row.get("savedId") != entries[key].get("savedId"):
                    raise DataLensSafetyError("Entry changed during workbook configuration review")
                if "data" in row:
                    # Connections are intentionally excluded. Credentials require separate setup.
                    document = {"data": row["data"], "links": row.get("links")}
                    signatures[key] = fingerprint(normalize(document))
            token = raw.get("nextPageToken")
            if not token:
                break
            if token in visited:
                raise invalid("Settings comparison cursor cycle")
            request["pageToken"] = token
            visited.add(token)
        else:
            raise DataLensSafetyError("Incomplete settings review")
    return signatures


def _manifest(runtime, workbook_id):
    book = structure(runtime, "workbook", workbook_id)
    permission(book, "view")
    if book.get("status", "active") != "active":
        raise DataLensSafetyError("Only an active workbook can be transferred")
    entries = workbook_entries(runtime, workbook_id)
    links = external_links(runtime, entries)
    revisions = {
        k: [row.get(f) for f in ("savedId", "publishedId", "revId", "updatedAt")] for k, row in entries.items()
    }
    return {
        "version": 1,
        "edition": runtime.config.installation,
        "scope": runtime.config.scope_id(),
        "api_version": runtime.config.api_version,
        "workbook_id": workbook_id,
        "title": book["title"],
        "description": book["description"],
        "updated_at": book["updatedAt"],
        "entries": _members(entries),
        "revisions": revisions,
        "links": links,
        "configuration": _configuration(runtime, entries),
    }


def _risks(manifest):
    return sorted(
        key
        for key, row in manifest["entries"].items()
        if row["scope"] == "connection"
        and row["type"] in _EXCLUDED
        or manifest["edition"] == "enterprise"
        and row["family"] == "html_page"
    )


def _export_plan(runtime, workbook_id):
    caps = runtime.api.capabilities
    if caps:
        caps.require("startWorkbookExport")
    registry = caps.registry if caps else runtime.api.operation_registry
    if "getTenantDetails" in registry.catalog()["operations"]:
        settings = tenant_details(runtime)["settings"]
        if settings.get("workbookFileExportProhibited") is True:
            raise unavailable("feature_disabled", "Workbook file export is disabled on this installation")
    source = _manifest(runtime, workbook_id)
    return {
        "ok": True,
        "provider_scope": source["scope"],
        "workbook_id": workbook_id,
        "preview_digest": fingerprint(["export", source]),
        "entry_count": len(source["entries"]),
        "required_role": "datalens.admin",
        "permission_verified": False,
        "authorization_check": "The provider verifies the tenant export role at start",
        "external_links": source["links"],
        "omission_risks": _risks(source),
        "connections_to_reconfigure": [k for k, row in source["entries"].items() if row["scope"] == "connection"],
    }


def _source(runtime, options):
    path = Path(options["artifact_path"])
    digest = options["artifact_sha256"]
    limit = runtime.config.max_response_bytes
    data = private_json(path, limit=limit, sha256=digest)
    manifest = private_json(path.with_suffix(".manifest.json"), limit=limit)
    if (
        set(data) != {"export", "hash"}
        or not isinstance(data["export"], dict)
        or not data["hash"]
        or manifest.get("artifact_sha256") != digest
        or manifest.get("version") != 1
    ):
        raise InputContractError("Supply the native result and corresponding manifest from this export")
    if manifest.get("scope") != runtime.config.scope_id() and not options.get("cross_installation"):
        raise unavailable("scope_mismatch", "This artifact requires an explicit cross-installation import")
    check_portable(data)
    check_portable(manifest)
    receipt = OperationStore().get(manifest.get("start_operation_id", ""))
    if receipt and (
        receipt["effect"] != "workbook_export"
        or receipt["provider_scope"] != manifest["scope"]
        or receipt["progress"].get("manifest_digest") != fingerprint(manifest)
    ):
        raise DataLensSafetyError("Export manifest disagrees with the retained export receipt")
    if not receipt and not options.get("cross_installation"):
        raise DataLensSafetyError("No local receipt for this export. Verify the transfer source")
    return data, manifest


def _import_plan(runtime, options):
    data, source = _source(runtime, options)
    caps = runtime.api.capabilities
    if caps:
        caps.require("startWorkbookImport")
    dest = destination(runtime, "workbook", options["collection_id"], [options["title"]])
    registry = caps.registry if caps else runtime.api.operation_registry
    available = registry.catalog()["operations"]
    connectors = registry.schemas.get("ConnectionCreate", {}).get("discriminator", {}).get("mapping", {})
    missing = set(source["omissions"])
    unsupported = []
    for key, row in source["entries"].items():
        if key in missing:
            continue
        method = _CREATORS.get(row["family"])
        if (
            method not in available
            or caps
            and caps.state(method) not in {"available", "unverified"}
            or row["family"] == "connection"
            and (row["type"] in _EXCLUDED or row["type"] not in connectors)
        ):
            unsupported.append(key)
    dependencies = {r["entryId"]: r for r in source["links"]["dependencies"]}
    mapping = dict(options.get("reference_mapping", {}))
    if mapping.keys() - dependencies.keys():
        raise InputContractError("Mappings must identify shared references in this export")
    if source["scope"] == runtime.config.scope_id():
        mapping = {**{key: key for key in dependencies}, **mapping}
    unbound = set(dependencies) - mapping.keys()
    for origin, target in mapping.items():
        items = navigation(runtime, "entries", ids=[target], include_permissions=True)["items"]
        if (
            len(items) != 1
            or items[0].get("isLocked")
            or not items[0].get("permissions", {}).get("read")
            or any(items[0][field] != dependencies[origin][field] for field in ("scope", "type"))
        ):
            unbound.add(origin)
    scope = runtime.config.scope_id()
    connections = [k for k, row in source["entries"].items() if row["scope"] == "connection" and k not in missing]
    review = {
        "ok": True,
        "provider_scope": scope,
        "source_edition": source["edition"],
        "destination_edition": runtime.config.installation,
        "unsupported": sorted(unsupported),
        "omissions": sorted(missing),
        "omission_risks": _risks(source),
        "inventory_status": source["inventory_status"],
        "can_import": not unbound and not unsupported,
        "unresolved_references": sorted(unbound),
        "reference_mapping": mapping,
        "connections_to_reconfigure": connections,
        "next_action": "Mappings are checked on readback. Reconnect credentials and verify RLS after import.",
        "preview_digest": fingerprint(["import", scope, source, options, dest, mapping, unsupported, sorted(unbound)]),
    }
    return review, data, source


def preview(runtime, action: str, **options) -> dict:
    if action == "export":
        return _export_plan(runtime, options["workbook_id"])
    return _import_plan(runtime, options)[0]


def _checked(runtime, scope, digest, current):
    if scope != runtime.config.scope_id():
        raise unavailable("scope_mismatch", "Transfer preview belongs to a different installation")
    if not digest or digest != current["preview_digest"]:
        raise DataLensSafetyError("Workbook, source or destination changed. Refresh the transfer preview")


def _notifications(raw):
    return [
        {
            "level": n["level"],
            "code": safe_diagnostic_id(n["code"]) or "provider_notice",
            **({"entry_id": n["entryId"]} if "entryId" in n else {}),
        }
        for n in raw.get("notifications") or []
    ]


def _check_export(runtime, record):
    export_id = record["progress"]["export_id"]
    raw = runtime.api.read("getWorkbookExportStatus", {"exportId": export_id})
    if raw["exportId"] != export_id:
        raise invalid("Export status belongs to another export")
    return raw


def export_workbook(
    runtime,
    action,
    operation_id=None,
    workbook_id=None,
    preview_digest=None,
    provider_scope=None,
    start_operation_id=None,
):
    store = OperationStore()
    scope = runtime.config.scope_id()
    if action == "cancel":
        original = store.scoped(start_operation_id, scope, effect="workbook_export")
        if original.get("status") != "running" or _check_export(runtime, original)["status"] != "pending":
            raise DataLensSafetyError("Only a pending export may be cancelled")
        process = original["progress"]["export_id"]
        with store.domain_claim(
            scope, operation_id, "workbook_export_cancel", {"export_id": process}, targets=("export:" + process,)
        ) as (record, prior):
            if prior:
                return prior
            result = runtime.api.write("cancelWorkbookExport", {"exportId": process})
            if result["exportId"] != process:
                raise invalid("Provider returned a different export identity")
            original["status"] = "cancel_requested"
            store.put(original)
            return store.finish_domain(
                record,
                {"export_id": process},
                status="accepted",
                next_action="Check export status. Cancellation is not yet verified.",
            )
    if provider_scope != scope:
        raise unavailable("scope_mismatch", "Use the same connection that produced the export preview")
    current = _export_plan(runtime, workbook_id)
    _checked(runtime, provider_scope, preview_digest, current)
    with store.domain_claim(
        scope, operation_id, "workbook_export", {"workbook_id": workbook_id}, targets=("export:" + workbook_id,)
    ) as (record, prior):
        if prior:
            return prior
        raw = runtime.api.write("startWorkbookExport", {"workbookId": workbook_id})
        if not raw.get("exportId"):
            raise invalid("Missing export process ID")
        return store.finish_domain(
            record,
            {
                "export_id": raw["exportId"],
                "workbook_id": workbook_id,
                "permission_verified": True,
                "preview_digest": preview_digest,
            },
            status="running",
            next_action="Use dl_workbook_transfer_status with action=result",
        )


def import_workbook(runtime, provider_scope, preview_digest, operation_id=None, accepted_omissions=None, **options):
    store = OperationStore()
    if provider_scope != runtime.config.scope_id():
        raise unavailable("scope_mismatch", "Use the same connection that produced the import preview")
    review, data, manifest = _import_plan(runtime, options)
    _checked(runtime, provider_scope, preview_digest, review)
    if not review["can_import"] or sorted(accepted_omissions or []) != review["omissions"]:
        raise DataLensSafetyError("Resolve incompatible dependencies and review the exact omission set")
    body = {"title": options["title"], "collectionId": options["collection_id"], "data": data}
    if "description" in options:
        body["description"] = options["description"]
    expected = {k: fingerprint(row) for k, row in manifest["entries"].items() if k not in review["omissions"]}
    intent = {"artifact": options["artifact_sha256"], "title": options["title"], "collection": options["collection_id"]}
    with store.domain_claim(provider_scope, operation_id, "workbook_import", intent) as (record, prior):
        if prior:
            return prior
        raw = runtime.api.write("startWorkbookImport", body)
        if not raw.get("importId") or not raw.get("workbookId"):
            raise invalid("Missing import or destination workbook ID")
        progress = {
            "import_id": raw["importId"],
            "workbook_id": raw["workbookId"],
            "destination": options["collection_id"],
            "title_digest": fingerprint(body["title"]),
            "expected": expected,
            "references": review["reference_mapping"],
            "omissions": review["omissions"],
            "connections": review["connections_to_reconfigure"],
            "configuration": {key: digest for key, digest in manifest["configuration"].items() if key in expected},
        }
        if "description" in body:
            progress["description_digest"] = fingerprint(body["description"])
        return store.finish_domain(
            record, progress, status="running", next_action="Use dl_workbook_transfer_status with action=import"
        )


def _coverage(source, data):
    # The interior of export is intentionally opaque in OpenAPI. Recognize an explicit
    # entry index only. Never treat a row count, opaque file, or hash as completeness proof.
    entries = data.get("entries")
    if isinstance(entries, dict):
        ids = set(entries)
    elif isinstance(entries, list) and all(isinstance(x, dict) and isinstance(x.get("entryId"), str) for x in entries):
        ids = {x["entryId"] for x in entries}
    else:
        return "inconclusive", []
    omitted = sorted(set(source["entries"]) - ids)
    if omitted:
        return "partial", omitted
    if len(ids) != len(entries) or ids != set(source["entries"]):
        return "inconclusive", []
    return "matched", []


def _download(runtime, store, record, notices):
    details = record["progress"]
    raw = runtime.api.read("getWorkbookExportResult", {"exportId": details["export_id"]})
    if raw["exportId"] != details["export_id"] or raw["status"] != "success":
        raise invalid("Completed export result does not match the requested process")
    source = _manifest(runtime, details["workbook_id"])
    if fingerprint(["export", source]) != details["preview_digest"]:
        raise DataLensSafetyError("Workbook changed after export. Inventory completeness is inconclusive")
    data = raw["data"]
    check_portable(data)
    check_portable(source)
    state, missing = _coverage(source, data["export"])
    if any(n["level"] == "critical" for n in notices):
        raise DataLensSafetyError("Critical provider notices prevent transfer. Inspect the export status")
    if not data["hash"]:
        raise invalid("Missing native workbook export hash")
    file = private_result(json_bytes(data), "json", record["provider_scope"])
    source.update(
        start_operation_id=record["operation_id"],
        omissions=missing,
        inventory_status=state,
        artifact_sha256=file["sha256"],
    )
    path = Path(file["artifact_path"]).with_suffix(".manifest.json")
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
        stream.write(json_bytes(source))
    details.update(
        manifest_digest=fingerprint(source),
        artifact_sha256=file["sha256"],
        inventory_status=state,
        omissions=missing,
        notifications=notices,
    )
    result = store.finish_domain(record, details, verified=state == "matched")
    return {
        **result,
        "artifact_path": file["artifact_path"],
        "manifest_path": str(path),
        "bytes": file["bytes"],
        "complete": state == "matched",
    }


def _import_readback(runtime, store, record, notices):
    details = record["progress"]
    workbook = details["workbook_id"]
    mismatches, compared = [], 0
    try:
        doc = structure(runtime, "workbook", workbook)
        permission(doc, "view")
        rows = workbook_entries(runtime, workbook)
        members = {k: fingerprint(row) for k, row in _members(rows).items()}
        signatures = Counter(members.values())
        expected = details["expected"]
        lookup = {v: k for k, v in members.items() if signatures[v] == 1}
        entry_mapping = {k: lookup[v] for k, v in expected.items() if v in lookup}
        links = external_links(runtime, rows)
        aliases = {dest: origin for origin, dest in {**details["references"], **entry_mapping}.items()}
        if details.get("configuration"):
            actual = _configuration(runtime, rows, aliases=aliases)
            for key, digest in details["configuration"].items():
                if actual.get(entry_mapping.get(key)) != digest:
                    mismatches.append(key)
                else:
                    compared += 1
        consistent = (
            not mismatches
            and doc.get("status", "active") == "active"
            and doc["collectionId"] == details["destination"]
            and fingerprint(doc["title"]) == details["title_digest"]
            and (
                "description_digest" not in details or fingerprint(doc["description"]) == details["description_digest"]
            )
            and Counter(expected.values()) == signatures
            and len(entry_mapping) == len(expected)
            and {x["entryId"] for x in links["dependencies"]} == set(details["references"].values())
            and not any(x["level"] == "critical" for x in notices)
        )
    except (DataLensApiError, DataLensSafetyError, ValueError, KeyError, TypeError):
        consistent, entry_mapping = False, {}
    details.update(
        entry_mapping=entry_mapping,
        notifications=notices,
        settings_verified=consistent and compared == len(details["expected"]) and compared > 0,
        configuration_mismatches=mismatches,
        compared_documents=compared,
        requires_connection_review=bool(details["connections"]),
        rls_verified=False,
    )
    if not consistent:
        return store.finish_domain(
            record,
            details,
            status="inconclusive",
            next_action="Inspect the imported workbook and missing or ambiguous references. Do not repeat import.",
        )
    return store.finish_domain(
        record,
        details,
        verified=True,
        next_action="Inventory and references verified. Review unverified settings, RLS and connection readiness.",
    )


def status(runtime, action: str, start_operation_id: str) -> dict:
    store = OperationStore()
    importing = action == "import"
    record = store.scoped(
        start_operation_id, runtime.config.scope_id(), effect="workbook_import" if importing else "workbook_export"
    )
    if not record.get("progress"):
        raise DataLensSafetyError("No accepted provider process ID. Do not repeat start")
    details = record["progress"]
    if importing:
        raw = runtime.api.read("getWorkbookImportStatus", {"importId": details["import_id"]})
        if raw["importId"] != details["import_id"] or raw["workbookId"] != details["workbook_id"]:
            raise invalid("Import status refers to a different process or workbook")
    else:
        raw = _check_export(runtime, record)
    notices = _notifications(raw)
    if raw["status"] == "success":
        if importing:
            return _import_readback(runtime, store, record, notices)
        if action == "result":
            return _download(runtime, store, record, notices)
    state = {"pending": "running", "success": "completed", "error": "provider_failed"}[raw["status"]]
    # A previously submitted cancellation must not authorize another cancel while the job is pending.
    if record.get("status") == "cancel_requested" and state == "running":
        state = "cancel_requested"
    info = {**details, "provider_status": raw["status"], "progress": raw["progress"], "notifications": notices}
    return store.finish_domain(record, info, status=state, verified=record.get("readback_verified", False))
