"""Exercise revision-addressed reports and private preview handling over both typed clients."""

from copy import deepcopy

import pytest

from datalens_dev_mcp.server import list_tools


def page():
    return {
        "counter": 3,
        "salt": "synthetic-salt",
        "slides": [{"id": "slide"}],
        "slidesOrder": ["slide"],
        "slideSettings": {"slide": {"theme": "light"}},
        "visualSettings": {},
        "slideGroups": [
            {
                "id": "slide",
                "aliases": {},
                "connections": [],
                "items": [{"id": "t", "type": "text", "namespace": "default", "data": {"text": "Original"}}],
                "layout": [{"i": "t", "w": 12, "h": 4, "x": 0, "y": 0}],
            }
        ],
    }


def report_site(installation, edition="yacloud", **config):
    site = installation(edition, **config)
    doc = site.sample("getReport")["entry"]
    doc.update(
        data=page(),
        entryId="report",
        savedId="draft",
        publishedId="live",
        revId="draft",
        meta={"manual": True},
        workbookId="book",
        collectionId=None,
        key="Summary",
    )
    if site.config.api_version == "2":
        doc["data"]["version"] = 1
    doc["data"]["slideGroups"][0]["items"][0]["data"]["future"] = {"value": 0}

    def read(body):
        assert not (set(body) - {"entryId", "revId"})
        return {"entry": {**doc, "revId": body.get("revId", doc["savedId"])}}

    def mutate(body):
        if body.get("mode") == "publish":
            assert body["revId"] == doc["savedId"]
            doc["publishedId"] = body["revId"]
        else:
            assert "revId" not in body
            doc.update(savedId="draft2", revId="draft2", data=body["data"], meta=body["meta"])
            if "annotation" in body:
                doc["annotation"] = body["annotation"]
        return {"entry": doc}

    site.routes.update(getReport=read, updateReport=mutate, createReport=mutate, deleteReport={})
    return site, doc


@pytest.mark.parametrize("edition", ["enterprise", "yacloud"])
def test_title_alignment_is_checked_only_when_changed(installation, edition):
    site, doc = report_site(installation, edition)
    heading = doc["data"]["slideGroups"][0]["items"][0]
    heading.update(type="title")
    heading["data"]["size"] = "m"
    target = {"object_type": "report", "object_id": "report"}
    edit = {"group_id": "slide", "item_id": "t", "data": {"horizontalAlignment": "center"}}
    patch = {"edits": [edit]}
    diff = site.invoke("object_diff", **target, report_patch=patch)
    change = {**target, "expected_revision": "draft", "report_patch": patch}
    saved = site.invoke("object_update", changes=[change], operation_id="align")
    if edition == "yacloud":
        assert diff["ok"] and saved["results"][0]["write_verified"]
        data = doc["data"]["slideGroups"][0]["items"][0]["data"]
        assert data == {**heading["data"], "horizontalAlignment": "center"}
    else:
        assert not diff["ok"] and "native_feature_unavailable" in diff["error"]
        assert saved["results"][0]["dispatch_state"] == "not_dispatched"
        assert all(method == "getReport" for method, _ in site.calls)
        # An unknown setting already on a self-managed instance survives a text edit.
        heading["data"]["horizontalAlignment"] = "center"
        edit["data"] = {"text": "Current"}
        assert site.invoke("object_diff", **target, report_patch=patch)["ok"]


@pytest.mark.parametrize("edition", ["enterprise", "yacloud"])
def test_report_branch_rereads_published_revision_and_preserves_manual_state(installation, edition):
    site, doc = report_site(installation, edition)
    target = {"object_type": "report", "object_id": "report"}
    live = site.invoke("object_get", **target, branch="published")
    assert live["ok"], live
    assert live["identity"]["revision_id"] == "live"
    assert site.calls == [("getReport", {"entryId": "report"}), ("getReport", {"entryId": "report", "revId": "live"})]
    assert site.invoke("object_get", **target, revision_id="old")["identity"]["revision_id"] == "old"
    patch = {"edits": [{"group_id": "slide", "item_id": "t", "data": {"text": "After"}}]}
    diff = site.invoke("object_diff", **target, report_patch=patch)
    assert diff["ok"] and diff["changed_field_count"] == 1, diff
    assert not site.invoke(
        "object_update",
        changes=[{**target, "expected_revision": "stale", "report_patch": patch}],
        operation_id="report-stale",
    )["ok"]
    assert not any(m == "updateReport" for m, _ in site.calls)
    saved = site.invoke(
        "object_update",
        changes=[{**target, "expected_revision": "draft", "report_patch": patch}],
        operation_id="report-edit",
    )
    assert saved["ok"], saved
    assert doc["data"]["slideGroups"][0]["items"][0]["data"] == {"text": "After", "future": {"value": 0}}
    assert doc["meta"] == {"manual": True}
    assert doc["publishedId"] == "live"
    published = site.invoke(
        "object_publish", targets=[{**target, "expected_saved_revision": "draft2"}], operation_id="report-publish"
    )
    assert published["ok"] and doc["publishedId"] == "draft2", published
    assert len([m for m, _ in site.calls if m == "updateReport"]) == 2


@pytest.mark.parametrize("edition", ["enterprise", "yacloud"])
def test_report_create_validates_slides_and_order(installation, edition):
    site, doc = report_site(installation, edition)
    draft = {
        "client_ref": "deck",
        "object_type": "report",
        "name": "Summary",
        "report": {"data": page(), "description": "Synthetic report"},
    }
    kwargs = {"drafts": [draft], "destination": {"workbook_id": "book"}}
    for i, bad in enumerate(
        [
            {"slidesOrder": ["orphan"]},
            {"slides": []},
            {"slideSettings": {"missing": {}}},
            {"version": 1},
            {"schemeVersion": 1},
        ]
    ):
        invalid = deepcopy(kwargs)
        invalid["drafts"][0]["report"]["data"].update(bad)
        result = site.invoke("object_create", **invalid, operation_id=f"invalid-{i}")
        assert not result["ok"] and not site.calls
    report = site.invoke("object_create", **kwargs, operation_id="create")
    assert report["ok"], report
    method, body = site.calls[0]
    assert method == "createReport"
    assert body == {
        "workbookId": "book",
        "name": "Summary",
        "data": page(),
        "meta": None,
        "annotation": {"description": "Synthetic report"},
    }
    assert doc["data"] == page()
    assert site.invoke("object_create", **kwargs, operation_id="create")["ok"]
    assert sum(m == "createReport" for m, _ in site.calls) == 1


def test_no_substitution_of_saved_for_missing_published(installation):
    site, doc = report_site(installation)
    doc["publishedId"] = None
    response = site.invoke("object_get", object_type="report", object_id="report", branch="published")
    assert not response["ok"] and response.get("code") == "revision_unavailable", response


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_scope_and_exact_preview_options(installation, edition):
    site = installation(edition)
    site.routes["getHtmlPagePreviewUrl"] = {"url": "https://synthetic.invalid/render?signature=private"}
    args = {"entry_id": "html", "theme": "light-hc", "lang": "en", "revision_id": "A"}
    result = site.invoke("html_page_preview", **args)
    assert result["ok"] and result["url"].startswith("https://"), result
    assert site.calls == [
        ("getHtmlPagePreviewUrl", {"entryId": "html", "theme": "light-hc", "lang": "en", "revId": "A"})
    ]
    assert not site.invoke("html_page_preview", branch="published", **args)["ok"]
    assert len(site.calls) == 1


def test_navigation_and_transfer_owners_present():
    exposed = {t["name"] for t in list_tools()}
    assert {
        "dl_navigation",
        "dl_collections",
        "dl_container_preview",
        "dl_container_apply",
        "dl_entry_lock",
        "dl_workbook_export",
        "dl_workbook_import",
        "dl_workbook_transfer_status",
    } <= exposed


@pytest.mark.parametrize("edition", ["enterprise", "yacloud"])
def test_chart_filters_in_reports_use_tab_ids_and_respect_non_targets(installation, edition):
    site, doc = report_site(installation, edition)
    data = page()
    group = data["slideGroups"][0]
    for idx, key in enumerate(("source", "dest", "other")):
        group["items"].append(
            {
                "type": "widget",
                "id": key,
                "namespace": "default",
                "data": {
                    "hideTitle": False,
                    "tabs": [
                        {
                            "chartId": "chart-" + key,
                            "id": "tab-" + key,
                            "title": key,
                            "params": {"period": ["1"]},
                            "enableHint": True,
                            "hint": "Scenario",
                        }
                    ],
                },
            }
        )
        group["layout"].append({"i": key, "w": 8, "x": 8 * idx, "y": 4, "h": 6})
    choices = {"tab-source": ["dest"], "tab-dest": ["source"]}
    spec = {"data": data, "filter_targets": {"slide": choices}}
    draft = {"client_ref": "deck", "object_type": "report", "name": "Summary", "report": spec}
    create = {"drafts": [draft], "destination": {"workbook_id": "book"}}
    assert not site.invoke("object_create", **create, operation_id="cycle")["ok"]
    assert not site.calls
    del choices["tab-dest"]
    reply = site.invoke("object_create", **create, operation_id="directed")
    assert reply["ok"], reply
    slide = doc["data"]["slideGroups"][0]
    assert slide["connections"] == [{"from": "tab-other", "kind": "ignore", "to": "tab-source"}]
    assert slide["items"][1]["data"]["tabs"][0]["enableActionParams"] is True
    edit = {"group_id": "slide", "item_id": "dest", "tab_id": "tab-dest", "data": {"hint": "Updated"}}
    result = site.invoke(
        "object_update",
        operation_id="edit",
        changes=[
            {
                "object_type": "report",
                "object_id": "report",
                "expected_revision": doc["savedId"],
                "report_patch": {"edits": [edit]},
            }
        ],
    )
    assert result["ok"], result
    native = doc["data"]["slideGroups"][0]
    assert native["items"][2]["data"]["tabs"][0]["hint"] == "Updated"
    assert native["items"][2]["data"]["tabs"][0]["params"] == {"period": ["1"]}
    assert native["connections"] == slide["connections"]


def test_report_identity_mismatch_is_never_treated_as_a_success(installation):
    site, doc = report_site(installation)
    site.routes["getReport"] = {"entry": {**doc, "entryId": "wrong"}}
    result = site.invoke("object_get", object_type="report", object_id="report")
    assert not result["ok"] and result["code"] == "identity_mismatch", result


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_v2_report_translates_legacy_version_only_on_confirmed_api(installation, edition):
    site, doc = report_site(installation, edition, api_version="2")
    draft = {"client_ref": "legacy", "name": "Summary", "object_type": "report", "report": {"data": page()}}
    created = site.invoke("object_create", drafts=[draft], destination={"workbook_id": "book"}, operation_id="v2-new")
    assert created["ok"], created
    assert site.calls[0][1]["data"]["version"] == 1
    assert "version" not in draft["report"]["data"]
    result = site.invoke("object_get", object_type="report", object_id="report", branch="saved")
    assert result["ok"] and result["object"]["data"]["version"] == 1, result
    edit = {"group_id": "slide", "item_id": "t", "data": {"text": "Updated"}}
    result = site.invoke(
        "object_update",
        changes=[
            {
                "object_type": "report",
                "object_id": "report",
                "expected_revision": doc["savedId"],
                "report_patch": {"edits": [edit]},
            }
        ],
        operation_id="v2-change",
    )
    assert result["ok"], result
    assert doc["data"]["version"] == 1 and doc["data"]["slideGroups"][0]["items"][0]["data"]["text"] == "Updated"
    published = site.invoke(
        "object_publish",
        targets=[{"object_type": "report", "object_id": "report", "expected_saved_revision": doc["savedId"]}],
        operation_id="v2-pub",
    )
    assert published["ok"], published
    assert [body["data"]["version"] for m, body in site.calls if m == "updateReport"] == [1, 1]
