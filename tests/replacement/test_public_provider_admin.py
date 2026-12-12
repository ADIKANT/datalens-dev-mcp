"""Public tools must emit runnable edition-specific requests, including metadata-only reads."""

import json
import time

import httpx
import jwt
import pytest
from test_containers import collection
from test_enterprise_installation import key_file
from test_platform_environments import ready


def test_provider_exchange_and_probe_share_one_token_without_exposing_it(installation, monkeypatch, tmp_path):
    path = tmp_path / "key.json"
    key = key_file(path)
    site = installation("enterprise", service_account_key_file=str(path))
    encoded = jwt.encode({"exp": int(time.time()) + 900}, key, algorithm="PS256")
    site.routes.update(exchangeServiceAccountToken={"accessToken": encoded}, getWorkbooksList={"workbooks": []})
    seen = []

    def exchange(url, **kw):
        assert url == site.config.base_url + "/rpc/exchangeServiceAccountToken"
        assert kw["headers"] == {"x-dl-api-version": "3"}
        client = kw["json"]["saToken"]
        assert jwt.decode(client, key.public_key(), algorithms=["PS256"])["iss"] == "account"
        seen.append(client)
        return httpx.Response(
            200, request=httpx.Request("POST", url), json=site.answer("exchangeServiceAccountToken", kw["json"])
        )

    monkeypatch.setattr(httpx, "post", exchange)
    prior = site.call

    def probe(method, payload, headers):
        assert headers["authorization"] == "Bearer " + encoded
        return prior(method, payload, headers)

    monkeypatch.setattr(site, "call", probe)
    result = site.invoke("auth_refresh", allow_browser=False)
    assert result["ok"] and not result["token_exposed"], result
    assert site.invoke("auth_check")["ok"] and len(seen) == 1
    assert encoded not in json.dumps(result) and seen[0] not in json.dumps(result)


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
@pytest.mark.parametrize("installation", ["3", "2"], indirect=True, ids=["v3", "v2"])
def test_visible_collections_do_not_change_folder_or_workbook_scope(installation, edition):
    site = installation(edition)
    if edition == "yacloud" and site.config.api_version == "3":
        ready(site)
        site.routes["getTenantDetails"]["foldersEnabled"] = True
        assert site.invoke("tenant_details")["ok"]
    parent = collection(site, "root")
    child = collection(site, "child", "root")
    site.routes.update(
        getCollection=child,
        getCollectionBreadcrumbs=[parent, child],
        getCollectionsByIds=[child, parent],
        getRootCollectionPermissions=site.sample("getRootCollectionPermissions"),
        getCollectionContent={"items": []},
        listDirectory={"entries": [], "breadCrumbs": [], "hasNextPage": False},
        dlsSuggest=[{"name": "Person", "cloud_user_id": "synthetic", "type": "user"}],
    )
    assert site.invoke("collections", action="collection", collection_id="child")["collection"]["parentId"] == "root"
    assert site.invoke("collections", action="breadcrumbs", collection_id="child")["items"][0]["collectionId"] == "root"
    assert (
        site.invoke("collections", action="collections", collection_ids=["root", "child"])["items"][1]["collectionId"]
        == "child"
    )
    assert site.invoke("collections", action="root_permissions")["ok"]
    assert site.invoke("collections", action="content", collection_id="child")["complete"]
    assert site.invoke("navigation", action="directory", path="Synthetic/")["complete"]
    assert site.invoke("navigation", action="suggest", search_text="Per")["items"][0]["name"] == "Person"


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_discovery_and_audit_do_not_expand_the_effect(installation, edition):
    site = installation(edition)
    site.routes.update(
        getSharedEntryBindings={"items": []},
        getSharedEntryDelegation={"sourceId": "source", "targetId": "target", "isDelegated": False},
        listEmbeds=[{**site.sample("listEmbeds")[0], "entryId": "target"}],
        getAuditEntriesUpdates={"entries": []},
    )
    assert site.invoke("shared", action="bindings", entry_id="source", entry_as="source")["complete"]
    assert site.invoke("shared", action="delegation", source_id="source", target_id="target")["delegation"] is False
    assert site.invoke("embed", action="list", entry_id="target")["items"][0]["entryId"] == "target"
    audit = site.invoke(
        "audit", action="updates", start="2026-01-01T00:00:00Z", end="2026-01-02T00:00:00Z", entry_ids=["target"]
    )
    assert audit["ok"] and audit["items"] == [], audit
    assert all(m.startswith(("get", "list")) for m, _ in site.calls)


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
def test_archived_metadata_and_audit(installation, edition):
    site = installation(edition, api_version="2")
    site.routes.update(
        getEntriesRelations={"relations": []},
        listEmbeds=[{**site.sample("listEmbeds")[0], "entryId": "target"}],
        getAuditEntriesUpdates={"entries": []},
    )
    assert site.invoke("object_relations", object_id="board", direction="to")["ok"]
    assert site.invoke("embed", action="list", entry_id="target")["items"][0]["entryId"] == "target"
    assert site.invoke(
        "audit", action="updates", start="2026-01-01T00:00:00Z", end="2026-01-02T00:00:00Z", entry_ids=["target"]
    )["ok"]
