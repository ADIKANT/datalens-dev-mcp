import hashlib
import json
from pathlib import Path

import pytest
from private_files import assert_private, link
from test_containers import book, structure

from datalens_dev_mcp.operation_store import OperationStore


def transfer_provider(site):
    _, books, entries = structure(site)
    row = dict(
        site.sample("getWorkbookEntries")["entries"][0],
        workbookId="first",
        entryId="report",
        isLocked=False,
        mirrored=False,
        scope="report",
        type="",
        displayKey="Report",
    )
    entries["first"].append(row)
    if "getTenantDetails" in site.registry.catalog()["operations"]:
        site.routes["getTenantDetails"] = {**site.sample("getTenantDetails"), "orgId": site.config.org_id}
    site.routes.update(
        startWorkbookExport={"exportId": "exported"},
        getWorkbookExportStatus={"exportId": "exported", "progress": 100, "status": "success"},
        getWorkbookExportResult={
            "exportId": "exported",
            "status": "success",
            "data": {"export": {"entries": [{"entryId": "report"}]}, "hash": "native-hash"},
        },
        getWorkbookImportStatus={
            "importId": "imported",
            "workbookId": "new",
            "status": "success",
            "progress": 100,
            "notifications": [],
        },
        cancelWorkbookExport={"exportId": "exported"},
    )

    def start(body):
        books["new"] = dict(book(site, "new", body["collectionId"]), title=body["title"])
        entries["new"] = [dict(row, entryId="new-report", workbookId="new")]
        return {"importId": "imported", "workbookId": "new"}

    site.routes["startWorkbookImport"] = start
    return books, entries


def export(site, operation="begin"):
    preview = site.invoke("workbook_transfer_preview", action="export", workbook_id="first")
    assert preview["ok"], preview
    result = site.invoke(
        "workbook_export",
        action="start",
        operation_id=operation,
        workbook_id="first",
        provider_scope=preview["provider_scope"],
        preview_digest=preview["preview_digest"],
    )
    assert result["ok"] and result["export_id"] == "exported", result
    assert result["status"] == "running" and result["operation_id"] == operation
    return result


def exported(site):
    export(site)
    result = site.invoke("workbook_transfer_status", action="result", start_operation_id="begin")
    assert result["ok"] and result["inventory_status"] == "matched", result
    path = Path(result["artifact_path"])
    assert_private(path)
    assert json.loads(path.read_bytes()) == site.routes["getWorkbookExportResult"]["data"]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == result["artifact_sha256"]
    assert "native-hash" not in json.dumps(result)
    return {k: result[k] for k in ("artifact_path", "artifact_sha256")}


def begin_import(site, artifact, cross=False):
    args = dict(**artifact, title="New", collection_id="z", cross_installation=cross)
    plan = site.invoke("workbook_transfer_preview", action="import", **args)
    assert plan["ok"], plan
    result = site.invoke(
        "workbook_import",
        **args,
        provider_scope=plan["provider_scope"],
        preview_digest=plan["preview_digest"],
        operation_id="import",
    )
    assert result["ok"] and result["import_id"] == "imported" and result["workbook_id"] == "new", result
    assert site.calls[-1][0] == "startWorkbookImport"
    assert site.calls[-1][1]["data"] == site.routes["getWorkbookExportResult"]["data"]


@pytest.mark.parametrize("edition", ["enterprise", "yacloud"])
@pytest.mark.parametrize("installation", ["3", "2"], indirect=True, ids=["v3", "v2"])
def test_portable_file_round_trip_and_remapped_ids(installation, edition):
    site = installation(edition)
    transfer_provider(site)
    artifact = exported(site)
    begin_import(site, artifact)
    result = site.invoke("workbook_transfer_status", action="import", start_operation_id="import")
    assert result["ok"] and result["readback_verified"], result
    assert result["entry_mapping"] == {"report": "new-report"}
    assert "native-hash" not in json.dumps(OperationStore().get("begin"))


def test_cross_installation_requires_the_private_artifact_and_explicit_selection(installation):
    source = installation()
    transfer_provider(source)
    artifact = exported(source)
    target = installation("enterprise")
    transfer_provider(target)
    assert (
        target.invoke("workbook_transfer_status", action="export", start_operation_id="begin")["code"]
        == "scope_mismatch"
    )
    assert not target.calls
    denied = target.invoke("workbook_transfer_preview", action="import", title="New", collection_id="z", **artifact)
    assert not denied["ok"]
    begin_import(target, artifact, cross=True)
    target.routes["getWorkbookEntries"] = {"entries": []}
    result = target.invoke("workbook_transfer_status", action="import", start_operation_id="import")
    assert not result["ok"] and not result["readback_verified"] and result["status"] == "inconclusive"


def test_no_export_when_disabled_or_wrong_file_or_modified_content(installation):
    site = installation()
    transfer_provider(site)
    site.routes["getTenantDetails"]["settings"] = {"workbookFileExportProhibited": True}
    result = site.invoke("workbook_transfer_preview", action="export", workbook_id="first")
    assert not result["ok"] and result["code"] == "feature_disabled"
    assert all(m.startswith("get") for m, _ in site.calls)
    site.routes["getTenantDetails"]["settings"] = {}
    artifact = exported(site)
    path = Path(artifact["artifact_path"])
    fake = path.with_name("renamed.json")
    link(fake, path)
    for p in (fake, path):
        if p == path:
            p.write_bytes(b"{}")
        result = site.invoke(
            "workbook_transfer_preview",
            action="import",
            collection_id=None,
            title="New",
            **{**artifact, "artifact_path": str(p)},
        )
        assert not result["ok"] and "native-hash" not in json.dumps(result)
    assert all(m != "startWorkbookImport" for m, _ in site.calls)


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
@pytest.mark.parametrize("installation", ["3", "2"], indirect=True, ids=["v3", "v2"])
def test_cancel_only_pending_owned_export_and_no_import_cancel(installation, edition):
    site = installation(edition)
    transfer_provider(site)
    export(site)
    assert not site.invoke("workbook_export", action="cancel", start_operation_id="begin")["ok"]
    site.routes["getWorkbookExportStatus"].update(status="pending", progress=40)
    pending = site.invoke("workbook_transfer_status", action="result", start_operation_id="begin")
    assert pending["status"] == "running" and pending["progress"] == 40
    assert "getWorkbookExportResult" not in [m for m, _ in site.calls]
    result = site.invoke("workbook_export", action="cancel", start_operation_id="begin")
    assert result["ok"] and result["status"] == "accepted", result
    assert not site.invoke("workbook_import", action="cancel", start_operation_id="begin")["ok"]
    assert site.calls[-1] == ("cancelWorkbookExport", {"exportId": "exported"})


def test_export_omissions_and_credentials_are_not_silently_passed(installation):
    site = installation("enterprise")
    _, entries = transfer_provider(site)
    entries["first"][0].update(scope="artifact", type="html-page")
    review = site.invoke("workbook_transfer_preview", action="export", workbook_id="first")
    assert review["omission_risks"] == ["report"]
    export(site)
    site.routes["getWorkbookExportStatus"]["notifications"] = [
        {"level": "warning", "entryId": "report", "code": "SKIPPED", "details": {"token": "private"}}
    ]
    site.routes["getWorkbookExportResult"]["data"]["export"] = {"entries": []}
    result = site.invoke("workbook_transfer_status", action="result", start_operation_id="begin")
    assert result["inventory_status"] == "partial" and "private" not in json.dumps(result)
    proposal = {k: result[k] for k in ["artifact_path", "artifact_sha256"]}
    preview = site.invoke("workbook_transfer_preview", action="import", title="New", collection_id=None, **proposal)
    assert preview["omissions"] == ["report"]
    denied = site.invoke(
        "workbook_import",
        title="New",
        collection_id=None,
        **proposal,
        provider_scope=preview["provider_scope"],
        preview_digest=preview["preview_digest"],
    )
    assert not denied["ok"]
    export(site, "start-another")
    site.routes["getWorkbookExportResult"]["data"]["export"] = {"private_key": "synthetic-private-material"}
    result = site.invoke("workbook_transfer_status", action="result", start_operation_id="start-another")
    assert not result["ok"] and "synthetic-private-material" not in json.dumps(result)
    assert "artifact_path" not in result


@pytest.mark.parametrize("drift", ["", "theme", "links"])
def test_transfer_compares_saved_configuration_and_mapped_links(installation, drift):
    site = installation()
    _, entries = transfer_provider(site)

    def metadata(body):
        assert body["includeData"] and body["includeLinks"]
        key = body["ids"][0]
        dest = key.startswith("new")
        workbook = "new" if dest else "first"
        row = entries[workbook][0]
        current = {
            k: row[k]
            for k in (
                "entryId",
                "collectionId",
                "createdBy",
                "createdAt",
                "savedId",
                "publishedId",
                "hidden",
                "key",
                "scope",
                "type",
                "meta",
                "updatedAt",
                "updatedBy",
                "workbookId",
                "isFavorite",
            )
        }
        current.update(
            name="Report",
            links={"a": "missing" if dest and drift == "links" else key},
            data={"visualSettings": {"theme": "light" if dest and drift == "theme" else "dark"}, "reference": key},
        )
        return {"entries": [current]}

    site.routes["getEntries"] = metadata
    artifact = exported(site)
    begin_import(site, artifact)
    result = site.invoke("workbook_transfer_status", action="import", start_operation_id="import")
    assert result["settings_verified"] is (not drift), result
    assert result["ok"] is (not drift), result
    if drift:
        assert result["configuration_mismatches"] == ["report"]
