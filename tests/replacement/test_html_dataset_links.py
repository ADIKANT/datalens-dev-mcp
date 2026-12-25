"""Host datasets are explicit per-page choices, never copied from arbitrary links."""
from copy import deepcopy

import pytest
from test_public_provider_writes import _assert_success, _draft, _stub

PAGE = "p" * 13
TARGET = {"object_type": "html_page", "object_id": PAGE}
A, B = "a" * 13, "b" * 13


def _save(site, patch, operation, rev="saved"):
    return site.invoke("object_update", changes=[{**TARGET, "expected_revision": rev, "patch": patch}],
                       operation_id=operation)


def test_create_page_with_explicit_dataset_allowlist_and_strict_roundtrip(installation, monkeypatch):
    site = installation()
    state = _stub(site, "HtmlPage", True, monkeypatch)
    state.update(entryId=PAGE, workbookId="book")
    original = site.routes["createHtmlPage"]

    def create(body):
        assert body["allowedEntryIds"] == [B, A]
        assert body["name"] == "Page" and body["workbookId"] == "book"
        state.update(links={"first": A, "second": B}, annotation=body["annotation"])
        return original(body)

    site.routes["createHtmlPage"] = create
    draft = {**_draft("HtmlPage"), "allowed_entry_ids": [B, A], "description": "Test"}
    before = deepcopy(draft)
    args = {"drafts": [draft], "destination": {"workbook_id": "book"}, "operation_id": "new-page"}
    result = site.invoke("object_create", **args)
    _assert_success(site, result, "createHtmlPage")
    assert any(method == "getHtmlPage" and body.get("includeLinks") for method, body in site.calls)
    assert draft == before
    site.invoke("object_create", **args)
    assert sum(m == "createHtmlPage" for m, _ in site.calls) == 1


def test_page_omission_preserves_links_explicit_empty_clears_and_publish_only_selects(installation, monkeypatch):
    site = installation()
    row = _stub(site, "HtmlPage", False, monkeypatch)
    row.update(entryId=PAGE, links={"old": A})
    change = site.routes["updateHtmlPage"]

    def update(body):
        if body["mode"] == "publish":
            assert body == {"mode": "publish", "entryId": PAGE, "revId": "next"}
            row.update(publishedId="next")
            return {"entry": row}
        if "allowedEntryIds" in body:
            assert body["allowedEntryIds"] == [] and "revId" not in body
            row.update(links={})
        return change(body)

    site.routes["updateHtmlPage"] = update
    assert _save(site, {"content": "<p>More</p>"}, "text")["ok"]
    assert "allowedEntryIds" not in next(b for m, b in site.calls if m == "updateHtmlPage")
    assert row["links"] == {"old": A}
    preview = site.invoke("object_diff", **TARGET, patch={"allowedEntryIds": []})
    assert preview["changes"] == [{"path": "/allowedEntryIds", "before": [A], "after": []}]
    assert _save(site, {"allowedEntryIds": []}, "clear", "next")["ok"]
    assert row["links"] == {}
    outcome = site.invoke("object_publish", targets=[{**TARGET, "expected_saved_revision": "next"}],
                          operation_id="publish-page")
    assert outcome["ok"] and sum(m == "updateHtmlPage" for m, _ in site.calls) == 3


@pytest.mark.parametrize("links", [None, {}, {"k": A}, {"k": B, "j": B}, {"k": B, "j": A}])
def test_link_readback_does_not_hide_missing_duplicate_or_excess(installation, monkeypatch, links):
    site = installation()
    row = _stub(site, "HtmlPage", False, monkeypatch)
    row.update(entryId=PAGE, links={"old": A})
    change = site.routes["updateHtmlPage"]

    def drift(body):
        assert body["allowedEntryIds"] == [B]
        row["links"] = links
        return change(body)

    site.routes["updateHtmlPage"] = drift
    result = _save(site, {"allowedEntryIds": [B]}, "changed")
    assert result["status"] == "uncertain" and result["results"][0]["code"] == "readback_mismatch", result
    assert any(d["path"].startswith("/allowedEntryIds") for d in result["results"][0]["readback_diff"])


def test_page_blocks_ineligible_grants_before_write(installation, monkeypatch):
    for edition in ("yacloud", "enterprise"):
        site = installation(edition)
        row = _stub(site, "HtmlPage", False, monkeypatch)
        row.update(entryId=PAGE, links={})
        for n, ids in enumerate((None, [""], [A, A], list("abcdef"), [A] if edition == "enterprise" else [" x"])):
            assert not _save(site, {"allowedEntryIds": ids}, f"bad-{n}")["ok"]
            result = site.invoke("object_create", drafts=[{**_draft("HtmlPage"), "allowed_entry_ids": ids}],
                                 destination={"workbook_id": "book"}, operation_id=f"bad-new-{n}")
            assert not result["ok"]
        row.pop("links")
        assert not _save(site, {"allowedEntryIds": [A]}, "unknown")["ok"]
        assert not any(m.startswith(("create", "update")) for m, _ in site.calls)
