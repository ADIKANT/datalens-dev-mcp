"""Round-trip saves with actual SDK builders and independent per-edition responses."""

from copy import deepcopy

import pytest
from test_public_provider_objects import BOTH, _install, supported_objects
from test_typed_dashboard_graph import DATASET_SPEC, _dataset_validation

from datalens_dev_mcp.api.policy import OBJECTS


def _draft(family):
    common = {"object_type": OBJECTS[family], "client_ref": "target", "name": "Page"}
    types = {
        "Workbook": {"description": "Description"},
        "Dashboard": {
            "dashboard": {
                "tabs": [
                    {
                        "title": "Details",
                        "tab_id": "tab",
                        "items": [{"kind": "text", "item_id": "info", "text": "Description", "at": [0, 0, 36, 4]}],
                    }
                ]
            }
        },
        "WizardChart": {
            "wizard": {"dataset_id": "dataset", "visualization": "flat_table", "roles": {"columns": ["field"]}}
        },
        "EditorChart": {"variant": "table_node", "tabs": {"prepare.js": "module.exports = [];"}},
        "HtmlPage": {"content": "<html><body>Example</body></html>"},
        "Connection": {
            "connection": {
                "type": "clickhouse",
                "parameters": {"host": "example.invalid", "port": 8443, "username": "reader"},
            }
        },
        "Dataset": {"dataset": {**deepcopy(DATASET_SPEC), "connection_id": "connection"}},
        "QLChart": {
            "ql": {
                "visualization": "line",
                "language": "sql",
                "connection_id": "connection",
                "query": "SELECT day, count(*) AS n FROM events GROUP BY day",
                "roles": {"x": [{"name": "day", "cast": "genericdatetime"}], "y": [{"name": "n", "cast": "integer"}]},
            }
        },
    }
    return {**common, **types[family]}


def _stub(site, family, creating, monkeypatch):
    # Response-only fields never go back in a caller-generated patch.
    verb = "create" if creating else "update"
    method = verb + family
    if family in ("Dataset", "QLChart"):
        _install(site, "Connection")
    if family == "WizardChart":
        _install(site, "Dataset")
    if family == "Dataset":
        site.routes["validateDataset"] = _dataset_validation
    state = _install(site, family)
    row = state.get("entry", state)
    source = ["<html><body>Original</body></html>"]
    if family == "HtmlPage" and site.config.api_version == "3":
        site.routes["getHtmlPagePreviewUrl"] = {"url": "https://synthetic.invalid/content"}
        monkeypatch.setattr("datalens_dev_mcp.maintenance.read_html_preview", lambda url: source[0])
    if family == "QLChart" and not creating:
        row["data"] = {
            "chartType": "sql",
            "connection": {"entryId": "connection", "type": "clickhouse"},
            "query": "SELECT 1",
        }

    def change(payload):
        data = payload.get("entry", payload)
        if family == "Workbook":
            row.update({k: data[k] for k in ("title", "description") if k in data})
            reply = {
                **site.sample(method),
                **{k: row[k] for k in ["workbookId", "title", "description", "collectionId"]},
            }
            if creating:
                reply["operation"]["done"] = row.get("status") != "creating"
            return reply
        if family == "Connection":
            args = data if creating else data["data"]
            assert "password" not in args
            row.update({k: v for k, v in args.items() if k in site.registry.schemas["clickhouse1"]["properties"]})
            return {"id": row["id"]} if creating else {}
        if family == "Dataset":
            dataset = data["dataset"] if creating else data["data"]["dataset"]
            row.update(dataset=deepcopy(dataset), name=data.get("name", row["name"]))
        elif family == "HtmlPage":
            source[0] = data["content"]
            if site.config.api_version == "2":
                row["data"] = {"content": data["content"]}
        else:
            for key in ("data", "annotation", "meta", "links"):
                if key in data:
                    row[key] = deepcopy(data[key])
            if family == "QLChart" and creating:
                row["name"] = data["name"]
        row.update(revId="next", savedId="next")
        return {"entry": row, "warnings": []} if family == "HtmlPage" else state

    def rename(payload):
        assert payload["entryId"] == row["entryId"]
        row["key"] = payload["name"]
        if "name" in row:
            row["name"] = row["key"]
        return [
            dict(
                site.sample("renameEntry")[0],
                entryId=row["entryId"],
                key=row["key"],
                scope=row["scope"],
                type=row["type"],
            )
        ]

    site.routes.update({method: change, "renameEntry": rename})
    return state


def _assert_success(site, result, method):
    assert result.get("ok"), (str(result)[:930], [m for m, _ in site.calls])
    assert [m for m, _ in site.calls].count(method) == 1
    assert method in site.validated, (method, [v for m, v in site.calls if m == method])
    for name, body in site.calls:
        site.check_request(name, body)
    assert result["status"] == "completed"


@pytest.mark.parametrize("edition,family,installation", supported_objects(writes=True), indirect=["installation"])
def test_create_with_registered_provider_contract(installation, edition, family, monkeypatch):
    site = installation(edition)
    if family == "QLChart":
        site.verify_export(["getQLChart", "getConnection", "createQLChart"], reviewed_writes=["createQLChart"])
    _stub(site, family, True, monkeypatch)
    location = {"collection_id": "collection"} if family == "Workbook" else {"workbook_id": "book"}
    if family == "Connection" and edition == "enterprise":
        location = {"path": "Examples/"}
    result = site.invoke("object_create", drafts=[_draft(family)], destination=location, operation_id="create")
    _assert_success(site, result, "create" + family)


@pytest.mark.parametrize(
    "edition,family,installation", supported_objects(writes=True, update=True), indirect=["installation"]
)
def test_update_with_registered_provider_contract(installation, edition, family, monkeypatch):
    site = installation(edition)
    if family == "QLChart":
        site.verify_export(["getQLChart", "getConnection", "updateQLChart"], reviewed_writes=["updateQLChart"])
    state = _stub(site, family, False, monkeypatch)
    if family == "HtmlPage" and edition == "yacloud":
        state["entryId"] = "a" * 13
    kind = OBJECTS[family]
    patches = {
        "Connection": {"host": "another.example.invalid"},
        "Dataset": {"dataset": {"description": "Changed"}},
        "EditorChart": {"data": {"prepare": "module.exports = [1];"}},
        "WizardChart": {"annotation": {"description": "Changed"}},
        "QLChart": {"annotation": {"description": "Changed"}},
        "Dashboard": {"entry": {"annotation": {"description": "Changed"}}},
        "HtmlPage": {"content": "<html><body>Changed</body></html>"},
        "Workbook": {"description": "Changed"},
    }
    change = {"object_type": kind, "object_id": kind, "patch": patches[family]}
    if family == "HtmlPage":
        change["object_id"] = state["entryId"]
    if family not in ("Connection", "Workbook"):
        change["expected_revision"] = "saved"
    result = site.invoke("object_update", changes=[change], operation_id="edit")
    _assert_success(site, result, "update" + family)


@pytest.mark.parametrize("edition", BOTH)
@pytest.mark.parametrize("installation", ["3", "2"], indirect=True, ids=["v3", "v2"])
def test_public_rename_accepts_acknowledgment_array_and_checks_name(installation, edition, monkeypatch):
    site = installation(edition)
    _stub(site, "EditorChart", False, monkeypatch)
    change = {
        "object_type": "editor_chart",
        "object_id": "editor_chart",
        "expected_revision": "saved",
        "patch": {"name": "Updated"},
    }
    result = site.invoke("object_update", changes=[change], operation_id="rename")
    _assert_success(site, result, "renameEntry")
    assert "updateEditorChart" not in [m for m, _ in site.calls]


@pytest.mark.parametrize("edition", BOTH)
@pytest.mark.parametrize("alias", ["title", "name"])
def test_workbook_rename_does_not_write_untouched_description(installation, edition, alias, monkeypatch):
    site = installation(edition)
    row = _stub(site, "Workbook", False, monkeypatch)
    row["description"] = None
    patch = {"object_type": "workbook", "object_id": "workbook", "patch": {alias: "Amended"}}
    diff = site.invoke("object_diff", **patch)
    assert diff["changes"] == [{"path": "/title", "before": "Book", "after": "Amended"}]
    result = site.invoke("object_update", changes=[patch], operation_id="rename-workbook")
    _assert_success(site, result, "updateWorkbook")
    assert row["title"] == "Amended" and row["description"] is None
    assert [body for m, body in site.calls if m == "updateWorkbook"] == [{"title": "Amended", "workbookId": "workbook"}]
    patch["patch"].update(title="Amended", name="Amended")
    again = site.invoke("object_update", changes=[patch], operation_id="no-change")
    assert again["ok"]
    assert sum(m == "updateWorkbook" for m, _ in site.calls) == 1


@pytest.mark.parametrize(
    "patch", [{"name": "One", "title": "Two"}, {"description": None}, {"collectionId": "elsewhere"}]
)
def test_workbook_ambiguous_or_unrelated_settings_block_before_write(installation, patch, monkeypatch):
    site = installation()
    _stub(site, "Workbook", False, monkeypatch)
    change = {"object_type": "workbook", "object_id": "workbook", "patch": patch}
    result = site.invoke("object_update", changes=[change], operation_id="unsafe")
    assert not result["ok"]
    assert all(m != "updateWorkbook" for m, _ in site.calls)


@pytest.mark.parametrize("edition", BOTH)
def test_workbook_validation_matches_create_without_entry_name_rules(installation, monkeypatch, edition):
    site = installation(edition)
    _stub(site, "Workbook", True, monkeypatch)
    title = "Проект [%] / 2027"
    draft = {**_draft("Workbook"), "name": title}
    for alias in ("name", "title"):
        named = {alias: title, "client_ref": alias, "object_type": "workbook"}
        review = site.invoke("editor_validate", drafts=[named])
        assert review["ok"] and review["provider_writes"] == 0
        assert review["items"][0]["status"] == "valid"
        assert not site.calls
    draft["title"] = draft.pop("name")
    result = site.invoke("object_create", drafts=[draft], destination={"collection_id": "collection"},
                         operation_id="workbook-title")
    _assert_success(site, result, "createWorkbook")
    for alias in ({"name": title}, {"name": title, "title": title}):
        replay = site.invoke("object_create", drafts=[{**_draft("Workbook"), **alias}],
                             destination={"collection_id": "collection"}, operation_id="workbook-title")
        assert replay["ok"]
    assert draft.get("title") == title and "name" not in draft
    sent, = [body for method, body in site.calls if method == "createWorkbook"]
    assert sent["title"] == title and sent["collectionId"] == "collection"


def test_invalid_workbook_stops_batch_before_first_write(installation, monkeypatch):
    site = installation("enterprise")
    _stub(site, "Workbook", True, monkeypatch)
    good = _draft("Workbook")
    for n, problem in enumerate(({"name": " "}, {"description": 9}, {"title": "Conflicting name"})):
        drafts = [good, {**good, "client_ref": "next", **problem}]
        review = site.invoke("editor_validate", drafts=drafts)
        assert [q["status"] for q in review["items"]] == ["valid", "invalid"]
        result = site.invoke("object_create", drafts=drafts, destination={"collection_id": "collection"},
                             operation_id=f"invalid-workbook-{n}")
        assert not result["ok"] and result["results"][1]["status"] != "uncertain"
    for n, destination in enumerate(({"workbook_id": "nested"}, {"path": "Elsewhere/"}, {"collection_id": "  "})):
        result = site.invoke("object_create", drafts=[good], destination=destination, operation_id=f"bad-parent-{n}")
        assert not result["ok"] and result["results"][0]["status"] != "uncertain"
    assert not any(m == "createWorkbook" for m, _ in site.calls)


def test_workbook_creation_checks_background_readiness_and_placement(installation, monkeypatch):
    site = installation()
    row = _stub(site, "Workbook", True, monkeypatch)
    row["status"] = "creating"
    result = site.invoke(
        "object_create",
        drafts=[_draft("Workbook")],
        destination={"collection_id": "collection"},
        operation_id="creating",
    )
    assert not result["ok"] and result["results"][0]["code"] == "workbook_operation_incomplete"
    row["status"] = "active"
    row["collectionId"] = "other"
    assert not site.invoke("operation_reconcile", operation_id="creating")["ok"]
    assert sum(m == "createWorkbook" for m, _ in site.calls) == 1


@pytest.mark.parametrize(
    "problem", ["missing_fields", "invalid_source", "changed_formula", "other_connection", "duplicate_guid"]
)
def test_incomplete_validation_blocks_dataset_creation(installation, monkeypatch, problem):
    site = installation()
    _stub(site, "Dataset", True, monkeypatch)

    def missing(payload):
        answer = _dataset_validation(payload)
        dataset = answer["dataset"]
        if problem == "missing_fields":
            dataset["result_schema"] = []
        if problem == "duplicate_guid":
            dataset["result_schema"].append(dataset["result_schema"][0])
        if problem == "invalid_source":
            dataset["sources"][0]["valid"] = False
        if problem == "other_connection":
            dataset["sources"][0]["connection_id"] = "another"
        if problem == "changed_formula":
            dataset["result_schema"][-1]["formula"] = "AVG([x])"
        return answer

    site.routes["validateDataset"] = missing
    result = site.invoke(
        "object_create", drafts=[_draft("Dataset")], destination={"workbook_id": "book"}, operation_id="validate"
    )
    assert not result["ok"] and result["results"][0]["dispatch_state"] == "not_dispatched"
    assert not any(m == "createDataset" for m, _ in site.calls)


@pytest.mark.parametrize("edition", BOTH)
def test_connection_validation_is_bound_to_observed_connector(installation, edition, monkeypatch):
    site = installation(edition)
    row = _stub(site, "Connection", False, monkeypatch)
    row["unknown_setting"] = {"saved": True}
    change = {"object_type": "connection", "object_id": "connection", "patch": {"host": "changed.invalid"}}
    result = site.invoke("object_update", changes=[change], operation_id="one")
    _assert_success(site, result, "updateConnection")
    body = next(p for m, p in site.calls if m == "updateConnection")
    assert body == {
        "connectionId": "connection",
        "data": {"host": "changed.invalid", **({"port": 8443} if edition == "enterprise" else {})},
    }
    assert row["unknown_setting"] == {"saved": True}
    from datalens_dev_mcp.api.errors import InputContractError

    with pytest.raises(InputContractError):
        site.registry.validate(
            "updateConnection",
            {
                "connectionId": "connection",
                "data": {"host": "example.invalid", "port": 8443, "enforce_collate": "auto"},
            },
            connector_type="clickhouse",
        )
    with pytest.raises(InputContractError):
        site.registry.validate("updateConnection", body, connector_type="unavailable")


@pytest.mark.parametrize("edition", BOTH)
def test_connection_drift_between_preparation_and_dispatch_blocks_write(installation, edition, monkeypatch):
    site = installation(edition)
    row = _stub(site, "Connection", False, monkeypatch)

    def drift(_payload):
        if len(site.calls) > 1:
            row["port"] = 1234
        return row

    site.routes["getConnection"] = drift
    change = {"object_type": "connection", "object_id": "connection", "patch": {"host": "changed.invalid"}}
    result = site.invoke("object_update", changes=[change], operation_id="one")
    assert not result["ok"]
    assert all(m != "updateConnection" for m, _ in site.calls)


def test_archived_publication_can_select_but_not_overwrite_an_unreadable_html_revision(installation):
    site = installation("yacloud", api_version="2")
    row = _install(site, "HtmlPage")
    row["entryId"] = "a" * 13
    target = {"object_type": "html_page", "object_id": row["entryId"]}
    result = site.invoke("object_get", **target)
    assert result["ok"] and result["metadata_verified"] and not result["full_state"]
    assert [m for m, _ in site.calls] == ["getHtmlPage"]
    change = {**target, "patch": {"content": "<p>Other</p>"}, "expected_revision": "saved"}
    assert not site.invoke("object_update", changes=[change], operation_id="replace")["ok"]
    assert not any(m.startswith("update") for m, _ in site.calls)

    def promote(p):
        assert p == {"entryId": row["entryId"], "mode": "publish", "revId": "saved"}
        row.update(publishedId="saved")
        return {"entry": row, "warnings": []}

    site.routes["updateHtmlPage"] = promote
    result = site.invoke(
        "object_publish", targets=[{**target, "expected_saved_revision": "saved"}], operation_id="select"
    )
    _assert_success(site, result, "updateHtmlPage")
    assert result["results"][0]["evidence"] == "published_revision_pointer"


@pytest.mark.parametrize("source", [None, "<html><body>Changed</body></html>"])
def test_v2_missing_or_changed_created_source_is_inconclusive(installation, monkeypatch, source):
    site = installation("yacloud", api_version="2")
    state = _stub(site, "HtmlPage", True, monkeypatch)

    def read(_):
        return {**state, "data": {"content": source} if source else {}}

    site.routes["getHtmlPage"] = read
    for _ in range(2):
        result = site.invoke(
            "object_create",
            drafts=[_draft("HtmlPage")],
            destination={"workbook_id": "book"},
            operation_id="create-html",
        )
        assert not result["ok"] and result["results"][0]["status"] == "uncertain", result
    assert [m for m, _ in site.calls].count("createHtmlPage") == 1
    assert "getHtmlPagePreviewUrl" not in [m for m, _ in site.calls]
