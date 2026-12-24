"""A second metadata read must identify the requested revision before data access."""

from copy import deepcopy

import pytest
from test_public_provider_objects import _dataset


@pytest.mark.parametrize("branch", ["published", "saved"])
@pytest.mark.parametrize("reply", ["wrong_revision", "dropped_revision", "moved_branch", "missing_pointer"])
def test_preview_stops_when_dataset_read_cannot_prove_the_chosen_branch(installation, branch, reply):
    site = installation()
    site.verify_export(["getDataset", "getDatasetData"])
    initial = _dataset()
    other = "published" if branch == "saved" else "saved"
    initial["revId"] = other
    selected = deepcopy(initial)
    selected["revId"] = branch
    if reply == "wrong_revision":
        selected["revId"] = other
    elif reply == "dropped_revision":
        selected.pop("revId")
    elif reply == "moved_branch":
        selected[branch + "Id"] = "other-save"
    elif reply == "missing_pointer":
        selected.pop(branch + "Id")
    site.routes.update(
        getDataset=lambda body: selected if body.get("rev_id") else initial,
        getDatasetData={"schema": [{"guid": "field", "name": "Count", "type": "integer"}], "rows": [[1]]},
    )
    result = site.invoke("dataset_preview", dataset_id="dataset", columns=["field"], branch=branch)
    assert not result["ok"], result
    assert all(m == "getDataset" for m, _ in site.calls)
    assert len(site.calls) == 2


@pytest.mark.parametrize("branch", ["published", "saved"])
def test_preview_reads_the_revision_selected_by_the_branch(installation, branch):
    site = installation()
    site.verify_export(["getDataset", "getDatasetData"])
    initial = _dataset()
    initial["revId"] = "published" if branch == "saved" else "saved"
    site.routes.update(
        getDataset=lambda body: {**initial, "revId": body.get("rev_id", initial["revId"])},
        getDatasetData={"schema": [{"guid": "field", "name": "Count", "type": "integer"}], "rows": [[1]]},
    )
    result = site.invoke("dataset_preview", dataset_id="dataset", columns=["field"], branch=branch)
    assert result["ok"] and result["metadata_revision"] == branch, result
    assert site.calls[1][1].get("rev_id") == branch
    assert site.calls[2][1].get("branch") == branch


def test_historical_dataset_needs_explicit_returned_revision_even_if_pointer_matches(installation):
    site = installation()
    site.verify_export(["getDataset", "getDatasetData"])
    metadata = _dataset()
    metadata.pop("revId")
    site.routes.update(
        getDataset=metadata,
        getDatasetData={"schema": [{"guid": "field", "name": "Count", "type": "integer"}], "rows": [[1]]},
    )
    result = site.invoke("dataset_preview", dataset_id="dataset", columns=["field"], revision_id="saved")
    assert not result["ok"], result
    assert all(m == "getDataset" for m, _ in site.calls)


@pytest.mark.parametrize(
    "family,kind",
    [
        ("Dashboard", "dashboard"),
        ("WizardChart", "wizard_chart"),
        ("EditorChart", "editor_chart"),
        ("QLChart", "ql_chart"),
        ("HtmlPage", "html_page"),
    ],
)
def test_legacy_pointer_fallback_does_not_mask_wrong_selected_document(installation, family, kind):
    from test_public_provider_objects import _install

    site = installation()
    methods = ["get" + family]
    if family == "HtmlPage":
        methods.append("getHtmlPagePreviewUrl")
    site.verify_export(methods)
    raw = _install(site, family)
    received = raw.get("entry", raw)
    received.update(savedId="new", revId="old")
    result = site.invoke("object_get", object_type=kind, object_id=kind, branch="saved")
    assert not result["ok"], result
    assert [m for m, _ in site.calls] == ["get" + family]


def test_dataset_rejects_a_substituted_revision_even_if_new_pointer_matches(installation):
    site = installation()
    site.verify_export(["getDataset", "getDatasetData"])
    raw = _dataset()
    site.routes.update(
        getDataset=lambda body: {**raw, "revId": "swapped", "publishedId": "swapped"} if "rev_id" in body else raw,
        getDatasetData={"schema": [{"guid": "field", "name": "Count", "type": "integer"}], "rows": [[1]]},
    )
    result = site.invoke("dataset_preview", dataset_id="dataset", columns=["field"], branch="published")
    assert not result["ok"], result
    assert [method for method, _ in site.calls] == ["getDataset", "getDataset"]


def test_dataset_rejects_an_unrelated_pointer_before_following_it(installation):
    site = installation()
    site.verify_export(["getDataset"])
    site.routes["getDataset"] = {**_dataset(), "id": "other"}
    result = site.invoke("object_get", object_type="dataset", object_id="dataset", branch="published")
    assert not result["ok"], result
    assert len(site.calls) == 1


@pytest.mark.parametrize(
    "entry",
    [
        {"revId": None, "savedId": None},
        {"revId": "other"},
        {"savedId": "other"},
        {"publishedId": "other"},
        {"entryId": "other"},
        {"workbookId": "other"},
    ],
)
def test_patch_cannot_override_provider_owned_fields(installation, monkeypatch, entry):
    from test_public_provider_writes import _stub

    site = installation()
    _stub(site, "Dashboard", False, monkeypatch)
    site.verify_export(["getDashboard", "updateDashboard"])
    change = {
        "object_type": "dashboard",
        "object_id": "dashboard",
        "expected_revision": "saved",
        "patch": {"entry": {**entry, "annotation": {"description": "change"}}},
    }
    diff = site.invoke("object_diff", **{k: v for k, v in change.items() if k != "expected_revision"})
    out = site.invoke("object_update", changes=[change], operation_id="patch-identity")
    assert "updateDashboard" not in [m for m, _ in site.calls]
    assert not out["ok"] and not diff["ok"]


def test_open_ql_metadata_without_revision_cannot_replace_a_chart(installation, monkeypatch):
    from test_public_provider_writes import _stub

    site = installation()
    current = _stub(site, "QLChart", False, monkeypatch)
    site.verify_export(["getQLChart", "updateQLChart"], reviewed_writes=["updateQLChart"])
    row = current.get("entry", current)
    for key in ("savedId", "revId"):
        row.pop(key, None)
    change = {"object_type": "ql_chart", "object_id": "ql_chart", "patch": {"annotation": {"description": "Changed"}}}
    result = site.invoke("object_update", changes=[change], operation_id="missing-revision")
    assert not result["ok"], result
    assert all(name == "getQLChart" for name, _ in site.calls), site.calls


def test_identical_provider_fields_are_allowed_and_unrelated_values_are_unchanged(installation, monkeypatch):
    from test_public_provider_writes import _stub

    site = installation()
    state = _stub(site, "Dashboard", False, monkeypatch)
    site.verify_export(["getDashboard", "updateDashboard"])
    entry = state["entry"]
    original = deepcopy(entry["data"])
    patch = {"entry": {k: entry[k] for k in ("entryId", "workbookId", "revId", "savedId", "publishedId")}}
    patch["entry"]["annotation"] = {"description": "Revised"}
    change = {"object_type": "dashboard", "object_id": "dashboard", "patch": patch}
    diff = site.invoke("object_diff", **change)
    assert diff["ok"] and diff["changed_field_count"] == 1, diff
    result = site.invoke("object_update", changes=[{**change, "expected_revision": "saved"}], operation_id="preserve")
    assert result["ok"], result
    submitted = [data for method, data in site.calls if method == "updateDashboard"]
    assert len(submitted) == 1
    assert submitted[0]["entry"]["data"] == original


def test_historical_dataset_may_differ_from_both_current_pointers(installation):
    site = installation()
    site.verify_export(["getDataset", "getDatasetData"])
    site.routes.update(
        getDataset={**_dataset(), "revId": "earlier"},
        getDatasetData={"schema": [{"guid": "field", "name": "Count", "type": "integer"}], "rows": [[0]]},
    )
    preview = site.invoke("dataset_preview", dataset_id="dataset", columns=["field"], revision_id="earlier")
    assert preview["ok"] and preview["metadata_revision"] == "earlier", preview
    assert site.calls[0][1] == {"datasetId": "dataset", "rev_id": "earlier"}
    assert site.calls[1][1]["revId"] == "earlier"
    assert "branch" not in site.calls[1][1]
