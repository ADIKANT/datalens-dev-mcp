"""Independent v2 discovery, writes, readback and no-replay checks with synthetic data."""

from copy import deepcopy

import pytest
from test_public_provider_objects import BOTH, _dataset
from test_public_provider_writes import _draft

from datalens_dev_mcp.api.policy import OBJECTS

FAMILIES = ("WizardChart", "Dashboard")


def legacy_site(installation, edition, family, *, drift=None):
    routes = ["get" + family, "create" + family, "update" + family]
    if family == "WizardChart":
        routes.append("getDataset")
    writes = ("createWizardChart", "updateWizardChart") if family == "WizardChart" else ()
    export = {"routes": routes, "drift": drift, "reviewed_writes": writes}
    site = installation(edition, api_version="2", v2_export=export)
    if family == "WizardChart":
        site.routes["getDataset"] = _dataset()
    return site


def provider(site, family):
    state = (
        site.sample("getDashboard")["entry"]
        if family == "Dashboard"
        else {
            "type": "table_wizard_node",
            "scope": "widget",
            "template": "datalens",
            "version": 2,
            "data": {
                "version": "15",
                "type": "datalens",
                "datasetsIds": ["dataset"],
                "datasetsPartialFields": [[{"guid": "field", "title": "Count", "calc_mode": "direct"}]],
                "visualization": {"id": "flatTable", "type": "table", "placeholders": []},
            },
        }
    )
    state.update(
        entryId="target", revId="saved", savedId="saved", publishedId="previous", key="Page", workbookId="book"
    )
    if family == "Dashboard":
        state["data"]["tabs"][0]["connections"] = []

    def reply():
        return {"entry": state} if family == "Dashboard" else state

    def write(body):
        entry = body.get("entry", body)
        if "mode" in body:
            assert entry["entryId"] == "target"
        if body.get("mode") == "publish":
            if family == "Dashboard":
                assert entry["revId"] == state["savedId"]
            assert entry["data"] == state["data"]
            state.update(publishedId=state["savedId"])
        else:
            assert "revId" not in entry
            for key in ("data", "annotation", "meta"):
                if key in entry:
                    state[key] = deepcopy(entry[key])
            rev = "next" if "mode" in body else "new"
            state.update(revId=rev, savedId=rev)
        return reply()

    site.routes.update({"get" + family: lambda p: reply(), "create" + family: write, "update" + family: write})
    return state


@pytest.mark.parametrize("edition", BOTH)
@pytest.mark.parametrize("family", FAMILIES)
def test_legacy_saved_and_published_content(installation, edition, family):
    site = legacy_site(installation, edition, family)
    state = provider(site, family)
    draft = _draft(family)
    if family == "Dashboard":
        draft["dashboard"]["description"] = "Metrics"
    created = site.invoke("object_create", drafts=[draft], destination={"workbook_id": "book"}, operation_id="create")
    assert created["ok"], created
    body = next(p for m, p in site.calls if m == "create" + family)
    entry = body.get("entry", body)
    data = entry["data"]
    assert entry["workbookId"] == "book" and entry["name"] == "Page"
    if family == "Dashboard":
        assert entry["meta"]["datalens_dev_mcp_create_id"]
        assert data["schemeVersion"] == 8 and data["description"] == "Metrics"
        assert "annotation" not in entry
        assert data["tabs"][0]["layout"] == [{"i": "info", "x": 0, "y": 0, "w": 36, "h": 4}]
    else:
        assert entry["template"] == "datalens"
        assert data["version"] == "15" and "sources" not in data
        assert data["datasetsIds"] == ["dataset"]
        assert data["datasetsPartialFields"] == [[{"guid": "field", "title": "Count", "calc_mode": "direct"}]]
        col = data["visualization"]["placeholders"][0]["items"][0]
        assert col["guid"] == "field" and col["datasetId"] == "dataset" and col["id"] == "measure-0"
    target = {"object_type": OBJECTS[family], "object_id": "target"}
    state["data"]["manual"] = {"preserved": True}
    patch = (
        {"data": {"description": "Changed"}} if family == "Dashboard" else {"annotation": {"description": "Changed"}}
    )
    saved = site.invoke(
        "object_update", changes=[{**target, "patch": patch, "expected_revision": "new"}], operation_id="edit"
    )
    assert saved["ok"], saved
    published = site.invoke(
        "object_publish", targets=[{**target, "expected_saved_revision": "next"}], operation_id="publish"
    )
    assert published["ok"], published
    assert state["publishedId"] == "next" and state["data"]["manual"] == {"preserved": True}
    assert [p["mode"] for m, p in site.calls if m == "update" + family] == ["save", "publish"]
    assert (
        "get" + family,
        {"dashboardId" if family == "Dashboard" else "chartId": "target", "branch": "published"},
    ) in site.calls
    for m, p in site.calls:
        site.registry.validate(m, p)


@pytest.mark.parametrize("edition", BOTH)
@pytest.mark.parametrize("family", FAMILIES)
def test_legacy_schema_change_blocks_only_that_route(installation, edition, family):
    site = legacy_site(installation, edition, family, drift="create" + family)
    caps = site.runtime.capabilities
    assert caps.state("get" + family) == "available"
    assert caps.state("update" + family) == "available"
    assert caps.state("create" + family) == "schema_mismatch"
    result = site.invoke(
        "object_create", drafts=[_draft(family)], destination={"workbook_id": "book"}, operation_id="create"
    )
    assert not result["ok"] and not site.calls


@pytest.mark.parametrize("family", FAMILIES)
def test_legacy_second_read_must_match_saved_branch(installation, family):
    site = legacy_site(installation, "enterprise", family)
    state = provider(site, family)

    def race(body):
        if len(site.calls) > 1:
            state.update(revId="concurrent", savedId="concurrent")
        return {"entry": state} if family == "Dashboard" else state

    site.routes["get" + family] = race
    target = {"object_type": OBJECTS[family], "object_id": "target"}
    result = site.invoke(
        "object_update",
        changes=[{**target, "patch": {"annotation": {"description": "Edit"}}, "expected_revision": "saved"}],
        operation_id="race",
    )
    assert not result["ok"] and "concurrent" == state["savedId"], result
    assert [m for m, _ in site.calls] == ["get" + family] * 2


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("problem", ["missing_revision", "bad_identity", "v3", "unknown", "replace_content"])
def test_legacy_edit_is_narrow_and_requires_revision(installation, family, problem):
    site = legacy_site(installation, "enterprise", family)
    state = provider(site, family)
    target = {"object_type": OBJECTS[family], "object_id": "target"}
    patches = {
        "missing_revision": {"annotation": {"description": "Changed"}},
        "bad_identity": {"entryId": "other"},
        "v3": {"data": {"sources": {"datasetsIds": ["other"]}}} if family == "WizardChart" else {"version": 2},
        "unknown": {"data": {"extraSettings": {"unsupported": True}}}
        if family == "WizardChart"
        else {"data": {"settings": {"futureOption": True}}},
        "replace_content": {"data": {"datasetsIds": ["new"]}}
        if family == "WizardChart"
        else {"data": {"tabs": [{**state["data"]["tabs"][0], "title": "Missing siblings"}]}},
    }
    patch = patches[problem]
    if problem != "missing_revision":
        diff = site.invoke("object_diff", **target, patch=patch)
        assert not diff["ok"], diff
    change = {**target, "patch": patch}
    if problem != "missing_revision":
        change["expected_revision"] = "saved"
    edit = site.invoke("object_update", changes=[change], operation_id="legacy-invalid")
    assert not edit["ok"], edit
    assert all(m == "get" + family for m, _ in site.calls)


@pytest.mark.parametrize("family", FAMILIES)
def test_v2_branch_pointer_mismatch_never_verifies_published(installation, family):
    site = legacy_site(installation, "yacloud", family)
    provider(site, family)
    result = site.invoke("object_get", object_type=OBJECTS[family], object_id="target", branch="published")
    assert not result["ok"], result
    assert [m for m, _ in site.calls] == ["get" + family]


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("failure", ["timeout", "malformed", "misdirected"])
def test_legacy_uncertain_writes_are_not_repeated(installation, family, failure):
    site = legacy_site(installation, "enterprise", family)
    provider(site, family)
    method = "update" + family
    original = site.routes[method]

    def mutate(body):
        entry = original(body)
        if failure == "timeout":
            raise TimeoutError
        if failure == "misdirected":
            entry = deepcopy(entry)
            entry.get("entry", entry)["entryId"] = "other"
            return entry
        return {"success": True}

    site.routes[method] = mutate
    change = {
        "object_type": OBJECTS[family],
        "object_id": "target",
        "expected_revision": "saved",
        "patch": {"annotation": {"description": "Updated"}},
    }
    for _ in range(2):
        result = site.invoke("object_update", changes=[change], operation_id="uncertain")
        assert not result["ok"] and result["results"][0]["status"] == "uncertain", result
    assert [m for m, _ in site.calls].count(method) == 1


@pytest.mark.parametrize("family", FAMILIES)
def test_v2_never_dispatches_unreviewed_artifacts_or_versions(installation, family):
    site = legacy_site(installation, "yacloud", family)
    state = provider(site, family)
    draft = {"object_type": OBJECTS[family], "name": "Example", "client_ref": "entry", "snapshot": state}
    create = site.invoke("object_create", drafts=[draft], destination={"workbook_id": "book"}, operation_id="copy")
    assert not create["ok"] and not site.calls, create
    site.runtime.capabilities.status = "unverified"
    site.runtime.capabilities.available = None
    result = site.invoke(
        "object_create", drafts=[_draft(family)], destination={"workbook_id": "book"}, operation_id="not-verified"
    )
    assert not result["ok"] and not site.calls, result


def test_v2_dashboard_by_native_id_and_wizard_table_option(installation):
    for family in FAMILIES:
        site = legacy_site(installation, "yacloud", family)
        state = provider(site, family)
        target = {"object_type": OBJECTS[family], "object_id": "target", "expected_revision": "saved"}
        if family == "Dashboard":
            tab = state["data"]["tabs"][0]
            tab["hidden"] = True
            target["dashboard_patch"] = {"tabs": [{"id": tab["id"], "patch": {"title": "Changed"}}]}
        else:
            target["patch"] = {"data": {"extraSettings": {"pagination": "on", "limit": 200}}}
        saved = site.invoke("object_update", changes=[target], operation_id="valid-edit-" + family)
        assert saved["ok"], saved
        if family == "Dashboard":
            assert state["data"]["tabs"][0]["title"] == "Changed"
            assert state["data"]["tabs"][0]["hidden"] is True
        else:
            assert state["data"]["extraSettings"]["limit"] == 200
