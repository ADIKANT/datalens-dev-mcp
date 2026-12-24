"""Exercise actual public tools and the installed SDK on both editions. No network."""

import pytest

from datalens_dev_mcp.api.errors import DataLensApiError
from datalens_dev_mcp.api.policy import OBJECTS
from datalens_dev_mcp.api.schemas import example

FAMILIES = [name for name in OBJECTS if name != "Report"]
BOTH = ["yacloud", "enterprise"]


def supported_objects(*, writes=False, deletion=False, update=False):
    cases = []
    for edition in BOTH:
        for version in ("3", "2"):
            for family in OBJECTS if deletion else FAMILIES:
                if version == "2" and (
                    (family == "HtmlPage" and (edition == "enterprise" or update))
                    or (writes and family in {"Dashboard", "WizardChart"})
                ):
                    # The v2 writers have their own lifecycle and artifact checks.
                    continue
                cases.append(pytest.param(edition, family, version, id=f"{edition}-{family}-v{version}"))
    return cases


def _connection(site):
    raw = example(site.registry.schemas["clickhouse1"], site.registry.schemas)
    raw.update(
        id="connection",
        type="clickhouse",
        host="example.invalid",
        username="reader",
        port=8443,
        raw_sql_level="dashsql",
        name="Source",
        password="*****",
    )
    return raw


def _dataset():
    field = {
        "guid": "field",
        "title": "Count",
        "aggregation": "sum",
        "calc_mode": "direct",
        "type": "MEASURE",
        "cast": "integer",
        "data_type": "integer",
        "source": "count",
        "valid": True,
    }
    return {
        "id": "dataset",
        "name": "Table",
        "workbook_id": "book",
        "savedId": "saved",
        "publishedId": "published",
        "revId": "saved",
        "dataset": {
            "result_schema": [field],
            "description": "Original",
            "sources": [
                {
                    "id": "source",
                    "title": "Stock",
                    "source_type": "CH_TABLE",
                    "connection_id": "connection",
                    "valid": True,
                }
            ],
            "component_errors": {"items": []},
            "source_avatars": [],
            "avatar_relations": [],
            "revision_id": "version",
            "rls2": {},
            "obligatory_filters": [],
        },
    }


def _state(site, family):
    kind = OBJECTS[family]
    if family == "Connection":
        return _connection(site)
    if family == "Dataset":
        return _dataset()
    if family == "QLChart":
        return {
            "entryId": kind,
            "type": "graph_ql_node",
            "name": "Series",
            "key": "Series",
            "scope": "widget",
            "revId": "saved",
            "savedId": "saved",
            "publishedId": "published",
            "workbookId": "book",
            "data": {},
        }
    raw = site.sample("get" + family)
    if site.config.api_version == "2" and family == "WizardChart":
        raw = {"scope": "widget", "data": {"type": "datalens", "version": "15", "visualization": {"id": "line"}}}
    if family == "Workbook":
        raw.update(workbookId=kind, title="Book", collectionId="collection")
        return raw
    row = raw.get("entry", raw)
    row.update(entryId=kind, savedId="saved", revId="saved", publishedId="published", workbookId="book", key="Page")
    if family == "HtmlPage":
        row["collectionId"] = None
    if family == "EditorChart":
        row["data"] = {k: "" for k in row["data"]}
        row["data"].update(meta="{}", prepare="module.exports = [];")
    if family == "WizardChart":
        row.update(type="graph_wizard_node")
    if family == "Dashboard":
        row["data"]["tabs"][0]["connections"] = []
    return raw


def _install(site, family):
    raw = _state(site, family)
    site.registry.validate("get" + family, raw, response=True)
    if family == "HtmlPage":
        site.routes["getHtmlPagePreviewUrl"] = DataLensApiError("Metadata only", http_status=403)
    site.routes["get" + family] = raw
    return raw


@pytest.mark.parametrize("edition,family,installation", supported_objects(), indirect=["installation"])
def test_exact_object_identity_and_masked_credentials(installation, edition, family):
    site = installation(edition)
    _install(site, family)
    kind = OBJECTS[family]
    obj = site.invoke("object_get", object_type=kind, object_id=kind)
    assert obj["ok"] and obj["identity"]["object_id"] == kind, obj
    assert "*****" not in str(obj)
    assert site.calls[0][0] == "get" + family
    site.registry.validate(*site.calls[0])


@pytest.mark.parametrize("edition", BOTH)
@pytest.mark.parametrize("installation", ["3", "2"], indirect=True, ids=["v3", "v2"])
def test_dataset_validation_and_deterministic_source_preview(installation, edition):
    site = installation(edition)
    raw = _install(site, "Dataset")
    site.routes.update(
        validateDataset=raw,
        getDataset=lambda body: {**raw, "revId": body.get("rev_id", raw["revId"])},
        getDatasetData={"schema": [{"guid": "field", "name": "Count", "type": "integer"}], "rows": [[0], [1]]},
    )
    result = site.invoke("dataset_validate", dataset_id="dataset", provider=True)
    assert result["ok"], result
    assert dict(site.calls)["validateDataset"]["workbookId"] == raw["workbook_id"]
    if site.config.api_version == "2" and edition == "enterprise":
        assert not site.invoke("dataset_preview", dataset_id="dataset", columns=["field"])["ok"]
        assert all(name != "getDatasetData" for name, _ in site.calls)
        return
    opts = {"branch": "saved"} if edition == "yacloud" else {}
    result = site.invoke("dataset_preview", dataset_id="dataset", columns=["field"], limit=5, **opts)
    assert result["ok"] and result["rows"] == [[0], [1]], result
    for method, payload in site.calls:
        site.registry.validate(method, payload)


@pytest.mark.parametrize("edition,family,installation", supported_objects(deletion=True), indirect=["installation"])
def test_delete_through_exact_scoped_cleanup_with_independent_absence(installation, edition, family):
    from test_report_lifecycle import report_site

    if family == "Report":
        site, _ = report_site(installation, edition)
    else:
        site = installation(edition)
        _install(site, family)
    kind = OBJECTS[family]
    target = {"object_type": kind, "object_id": kind}

    def remove(body):
        assert kind in body.values()
        site.routes["get" + family] = DataLensApiError("gone", http_status=404, response_received=True)
        if family == "Workbook":
            return {**site.sample("deleteWorkbook"), "workbookId": kind}
        return {}

    site.routes.update(
        getEntries={"entries": []},
        getWorkbooksByIds=[],
        getEntriesRelations={"relations": []},
        getWorkbookEntries={"entries": []},
    )
    site.routes["delete" + family] = remove
    plan = site.invoke("cleanup_preview", candidates=[target], preserve_roots=[])
    assert plan.get("complete") and plan["delete"] == [target], str(plan)[:455]
    assert not site.invoke("cleanup_apply", preview=plan, confirmed_delete=[])["ok"]
    result = site.invoke("cleanup_apply", preview=plan, confirmed_delete=[target])
    assert result.get("ok"), str(result)[:640]
    assert [m for m, _ in site.calls].count("delete" + family) == 1
    assert site.calls[-1][0] == ("getWorkbooksByIds" if family == "Workbook" else "getEntries")
    for method, body in site.calls:
        site.registry.validate(method, body)
