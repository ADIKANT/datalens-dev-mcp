"""Negative cases for returned authority, ack, destination and postread."""

from pathlib import Path

import pytest
from private_files import link, permissions
from test_access_bindings import submit
from test_embedding_security import KEY, provider
from test_subscriptions import CREATE, FLAGS, delivery

from datalens_dev_mcp.api.errors import DataLensApiError


def test_audit_rejects_foreign_child_and_gives_workbook_continuation(installation):
    site = installation()
    current = site.sample("getCollectionContent")
    current["items"][0]["parentId"] = "foreign"
    site.routes["getCollectionContent"] = current
    res = site.invoke("audit", action="collection_content", collection_id="exact", audit_mode=True)
    assert not res["ok"], res
    current = site.sample("getWorkbookEntries")
    current["entries"][0]["workbookId"] = "exact"
    current["nextPageToken"] = "3"
    site.routes["getWorkbookEntries"] = current
    res = site.invoke("audit", action="workbook_entries", workbook_id="exact", page=2, audit_mode=True)
    assert not res["complete"] and res["next_page"] == 3, res


def test_audit_validates_each_requested_object_before_send(installation):
    from datalens_dev_mcp.api.audit import AUDITED_OBJECTS

    site = installation()
    for kind, (method, field) in AUDITED_OBJECTS.items():
        args = {"action": kind, "object_id": "synthetic", "audit_mode": True}
        value = site.sample(method)
        if method == "getQLChart":
            value = {"entry": {"entryId": "synthetic", "scope": "widget", "type": "ql"}}
        if method == "getDataset":
            value["id"] = args["object_id"]
        site.routes[method] = value
        result = site.invoke("audit", **args)
        assert result["ok"], (kind, result)
        assert site.calls[-1] == (method, {field: "synthetic"})


def test_embedding_key_cannot_use_a_symlink_into_a_checkout(installation, tmp_path):
    folder = tmp_path / "example"
    folder.mkdir()
    (folder / ".git").mkdir()
    private = folder / "private"
    private.mkdir(mode=0o700)
    alias = tmp_path / "alias"
    link(alias, folder)
    site = installation(secret_dir=str(alias / "private"))
    provider(site)
    assert not site.invoke("embed_preview", **KEY)["ok"]
    assert not site.calls and not list(Path(private).iterdir())


@pytest.mark.parametrize("method", ["createSubscription", "createEmbeddingSecret"])
def test_no_second_delivery_after_a_lost_ack(installation, tmp_path, method):
    vault = tmp_path / "secrets"
    vault.mkdir(mode=0o700)
    permissions(vault, 0o700)
    site = installation(secret_dir=str(vault))
    if method == "createSubscription":
        delivery(site)
        preview, apply, opts = "subscription_preview", "subscription_apply", FLAGS
        settings = CREATE
    else:
        provider(site)
        preview, apply, opts = "embed_preview", "embed_apply", {}
        settings = KEY
    site.routes[method] = DataLensApiError(
        "test", method=method, http_status=500, dispatch_state="dispatched", response_received=True
    )
    plan = site.invoke(preview, **settings)
    attempt = submit(site, plan, apply, operation_id="first", **opts)
    assert attempt["code"] == "write_outcome_unknown" and attempt["operation_id"] == "first", attempt
    assert not submit(site, plan, apply, operation_id="other", **opts)["ok"]
    assert sum(k == method for k, _ in site.calls) == 1
    assert not list(vault.iterdir())
