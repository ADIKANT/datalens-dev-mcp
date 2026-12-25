"""Read-only confirmation of an acknowledged deletion. No second mutation for delayed visibility."""
from copy import deepcopy

import pytest
from test_containers import apply, book, structure

from datalens_dev_mcp.api.errors import DataLensApiError
from datalens_dev_mcp.operation_store import OperationStore


def _inventory(site, *, n=2, count=1):
    _, books, rows = structure(site)
    keys = ["first", "second"] + [f"temp-{i}" for i in range(2, n)]
    for key in keys[2:]:
        books[key], rows[key] = book(site, key, "a"), []
    template = site.sample("getWorkbookEntries")["entries"][0]
    for i in range(count):
        workbook = keys[i % n]
        rows[workbook].append(dict(template, entryId=f"i-{i}", workbookId=workbook, isLocked=False,
                                   hidden=False, scope="widget", type="table_node"))
    rows["keep"] = [dict(template, entryId="untouched", workbookId="keep", isLocked=False, hidden=False,
                         scope="widget", type="table_node", meta={"private": "no-raw-metadata"})]
    plan = site.invoke("container_preview", action="delete_workbooks", workbook_ids=keys,
                       preserve=[{"object_type": "workbook", "object_id": "keep"}])
    assert plan["ok"], plan
    return plan, books, rows


def _delete_then(site, after):
    remove = site.routes["deleteWorkbooks"]

    def delete(body):
        result = remove(body)
        after()
        return result

    site.routes["deleteWorkbooks"] = delete


@pytest.mark.parametrize("edition", ["enterprise", "yacloud"])
def test_one_parent_read_for_shared_parent_and_all_entry_chunks_on_reconcile(installation, edition):
    site = installation(edition)
    plan, books, rows = _inventory(site, n=18, count=785)
    parent = site.routes["getCollectionContent"]
    before = deepcopy(parent({"collectionId": "a"}))
    _delete_then(site, lambda: site.routes.update(getCollectionContent=before))
    result = apply(site, plan, operation_id="lag")
    assert result["status"] == "inconclusive" and not result["readback_verified"]
    assert result["effect_outcome"] == "applied" and result["readback"]["code"] == "parent_membership_visible"
    receipt = site.invoke("operation_get", operation_id="lag")
    assert receipt["progress"]["readback"] == result["readback"]
    assert "no-raw-metadata" not in str(site.invoke("operation_get", operation_id="lag", include_detail=True))
    site.routes["getCollectionContent"] = parent
    offset = len(site.calls)
    verified = site.invoke("operation_reconcile", operation_id="lag")
    assert verified["status"] == "completed" and verified["readback_verified"], verified
    assert verified["readback"]["code"] == "absence_verified" and verified["readback"]["preserved_count"] == 2
    assert verified["readback"]["attempt"] == 2 and not verified["write_replayed"]
    reads = site.calls[offset:]
    assert sum(m == "getCollectionContent" for m, _ in reads) == 1
    assert [len(v["ids"]) for m, v in reads if m == "getEntries"] == [200, 200, 200, 185]
    assert len(next(v["workbookIds"] for m, v in reads if m == "getWorkbooksByIds")) == 18
    assert all(m.startswith("get") for m, _ in reads)
    count = len(site.calls)
    again = site.invoke("operation_reconcile", operation_id="lag")
    assert again["readback_verified"] and not again["write_replayed"]
    assert apply(site, plan, operation_id="lag")["reused_receipt"]
    assert len(site.calls) == count and sum(m == "deleteWorkbooks" for m, _ in site.calls) == 1
    assert set(books) == {"keep"} and rows["keep"][0]["entryId"] == "untouched"


@pytest.mark.parametrize("field,value,code", [
    ("savedId", "new", "preserve_revision_changed"), ("publishedId", "new", "preserve_revision_changed"),
    ("revId", "new", "preserve_revision_changed"), ("meta", {"isFavorite": True}, "preserve_metadata_changed"),
    ("updatedAt", "different", "preserve_metadata_changed"), ("entryId", "different", "preserve_membership_changed"),
    ("isFavorite", True, "absence_verified"),
])
def test_personal_favorite_is_not_a_saved_revision_but_no_other_difference_is_hidden(
    installation, field, value, code
):
    site = installation()
    plan, _, rows = _inventory(site)
    source = rows["keep"][0]
    source_copy = deepcopy(source)
    if field == "isFavorite":
        value = not source.get("isFavorite", False)
    _delete_then(site, lambda: source.update({field: value}))
    result = apply(site, plan, operation_id="protect")
    assert result["readback"]["code"] == code
    assert result["readback_verified"] == (code == "absence_verified")
    if not result["readback_verified"]:
        assert not site.invoke("operation_reconcile", operation_id="protect")["readback_verified"]
        rows["keep"][0] = source_copy
        assert site.invoke("operation_reconcile", operation_id="protect")["readback_verified"]
    assert sum(m == "deleteWorkbooks" for m, _ in site.calls) == 1


def test_each_absence_check_and_preserve_must_pass_together(installation):
    site = installation("enterprise")
    plan, books, rows = _inventory(site)
    first = deepcopy(books["first"])
    healthy = dict(site.routes)
    error = DataLensApiError("private provider text", http_status=404, response_received=True)
    _delete_then(site, lambda: site.routes.update(getCollectionContent=error))
    result = apply(site, plan, operation_id="delayed")
    assert result["readback"]["code"] == "parent_inventory_unavailable"
    assert "private provider text" not in str(result)
    for method, reply, expected in [
        ("getWorkbookEntries", error, "preserve_unavailable"),
        ("getWorkbooksByIds", [first], "workbooks_visible"),
        ("getEntries", {"entries": [], "nextPageToken": "later"}, "entries_incomplete"),
        ("getEntries", error, "entries_unavailable"),
    ]:
        site.routes[method] = reply
        site.routes["getCollectionContent"] = healthy["getCollectionContent"]
        outcome = site.invoke("operation_reconcile", operation_id="delayed")
        assert outcome["readback"]["code"] == expected and not outcome["readback_verified"], outcome
        site.routes[method] = healthy[method]
    rows["keep"].clear()
    assert not site.invoke("operation_reconcile", operation_id="delayed")["readback_verified"]
    assert sum(m == "deleteWorkbooks" for m, _ in site.calls) == 1


@pytest.mark.parametrize("damage", ["missing", "shortened", "scope", "unacknowledged"])
def test_legacy_or_damaged_receipt_never_authorizes_a_weaker_recheck(installation, damage):
    site = installation()
    plan, _, _ = _inventory(site)
    _delete_then(site, lambda: site.routes.update(getCollectionContent=DataLensApiError("denied", http_status=403)))
    assert apply(site, plan, operation_id="old")["status"] == "inconclusive"
    store = OperationStore()
    record = store.get("old")
    if damage == "missing":
        record.pop("container_check", None)
    elif damage == "shortened":
        record["write_targets"].pop()
    elif damage == "scope":
        record["provider_scope"] = "other"
    else:
        record["effect_outcome"] = "unknown"
    store.put(record)
    site.calls.clear()
    result = site.invoke("operation_reconcile", operation_id="old")
    assert not result["ok"] and not result.get("readback_verified") and not site.calls
    if damage in ("missing", "shortened"):
        assert result["readback"]["code"] == "deletion_evidence_incomplete"


def test_duplicate_entry_in_another_workbook_cannot_disappear_from_the_review(installation):
    site = installation("enterprise")
    _, _, rows = _inventory(site)
    rows["second"] = [dict(rows["first"][0], workbookId="second")]
    preview = site.invoke("container_preview", action="delete_workbooks", workbook_ids=["first", "second"])
    assert not preview["ok"] and preview["code"] == "safety_precondition_failed", preview
    assert not any(method.startswith("delete") for method, _ in site.calls)


def test_full_preserve_scope_fits_default_budget_and_verifies_every_workbook(installation, monkeypatch):
    from datalens_dev_mcp.api.budget import check_dispatch, operation_budget

    site = installation("enterprise")
    small, books, rows = _inventory(site, n=18, count=785)
    keep = ["keep"] + [f"base-{i}" for i in range(35)]
    for key in keep[1:]:
        books[key], rows[key] = book(site, key, "a"), []
    template = rows["keep"][0]
    for i in range(1569):
        key = keep[i % len(keep)]
        rows[key].append(dict(template, entryId=f"saved-{i}", workbookId=key))
    plan = site.invoke("container_preview", **{**small["change"], "preserve": [
        {"object_type": "workbook", "object_id": key} for key in keep]})
    assert plan["ok"]
    site.calls.clear()
    original = site.call

    def budgeted(method, payload, headers):
        check_dispatch(readonly=method.startswith("get"))
        return original(method, payload, headers)

    monkeypatch.setattr(site, "call", budgeted)
    with operation_budget() as budget:
        result = apply(site, plan, operation_id="large")
    assert result["readback_verified"], (budget.progress(), result.get("readback"))
    assert result["readback"]["preserved_count"] == 1606
    before = [m for m, _ in site.calls].index("deleteWorkbooks")
    reads = site.calls[before + 1:]
    assert {p["workbookId"] for m, p in reads if m == "getWorkbookEntries"} == set(keep)
    assert not any(m == "getWorkbook" for m, _ in reads)
    assert budget.calls <= 200 and budget.effects == 1
    assert sum(m == "getCollectionContent" for m, _ in reads) == 1


def test_readback_after_call_limit_identifies_stage_and_can_resume_without_another_deletion(installation):
    site = installation()
    plan, _, _ = _inventory(site)
    healthy = site.routes["getEntries"]
    _delete_then(site, lambda: site.routes.update(getEntries=DataLensApiError(
        "sensitive test value", remote_code="operation_budget_exhausted", dispatch_state="not_dispatched")))
    result = apply(site, plan, operation_id="budget")
    assert result["readback"]["code"] == "entries_budget_exhausted" and not result["readback_verified"]
    assert result["effect_outcome"] == "applied" and "sensitive test value" not in str(result)
    site.routes["getEntries"] = healthy
    assert site.invoke("operation_reconcile", operation_id="budget")["readback_verified"]
    assert sum(m == "deleteWorkbooks" for m, _ in site.calls) == 1


def test_parent_readback_rechecks_workbook_metadata_permissions_and_non_public_fields(installation):
    site = installation()
    plan, books, _ = _inventory(site)
    original = deepcopy(books["keep"])
    _delete_then(site, lambda: books["keep"].update(meta={"importId": "sensitive-workbook-identifier"}))
    result = apply(site, plan, operation_id="preserve-meta")
    assert result["readback"]["code"] == "preserve_metadata_changed"
    assert "sensitive-workbook-identifier" not in str(result)
    listing = site.invoke("collections", action="content", collection_id="a", include_permissions=True)
    assert listing["ok"] and "sensitive-workbook-identifier" not in str(listing)
    books["keep"] = deepcopy(original)
    books["keep"]["permissions"]["update"] = not original["permissions"]["update"]
    assert site.invoke("operation_reconcile", operation_id="preserve-meta")["readback"]["code"] == (
        "preserve_permissions_changed")
    books["keep"] = original
    content = site.routes["getCollectionContent"]
    site.routes["getCollectionContent"] = {"items": [
        {k: v for k, v in item.items() if k != "permissions"} for item in content({"collectionId": "a"})["items"]]}
    offset = len(site.calls)
    assert site.invoke("operation_reconcile", operation_id="preserve-meta")["readback_verified"]
    assert any(m == "getWorkbook" and p["workbookId"] == "keep" for m, p in site.calls[offset:])
    assert sum(m == "deleteWorkbooks" for m, _ in site.calls) == 1
