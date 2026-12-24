"""Binding and delegation checks exercise both independent catalogs."""

import pytest
from test_access_bindings import rights, submit


@pytest.mark.parametrize("edition", ["yacloud", "enterprise"])
@pytest.mark.parametrize("kind", ["workbook", "dataset"])
def test_shared_link_tracks_delegation_without_replacing_other_consumers(installation, edition, kind):
    exercise_shared_link(installation(edition), kind)


def exercise_shared_link(site, kind):
    permissions = rights(
        site,
        entries={
            "source": {
                "view": True,
                "limitedView": False,
                "createLimitedEntryBinding": True,
                "createEntryBinding": False,
            },
            "target": {"update": True, "limitedView": False},
        },
        workbooks={"target": {"update": True, "limitedView": False, "view": True}},
    )
    existing = [
        {
            "entity": "workbook",
            "workbookId": "other",
            "collectionId": None,
            "collectionTitle": None,
            "title": "Second",
            "isDelegated": False,
        }
    ]

    def links(p):
        assert p["entryId"] == "source" and p["entryAs"] == "source"
        return (
            {"items": existing[:1], "nextPageToken": "1"}
            if len(existing) > 1 and not p.get("page")
            else {"items": existing[p.get("page", 0) :]}
        )

    pair = {"sourceId": "source", "targetId": "target"}

    def create(p):
        assert p == {**pair, "delegation": False}
        if kind == "workbook":
            existing.append({**existing[0], "workbookId": "target", "title": "Target"})
        else:
            existing.append(
                {
                    "entity": "entry",
                    "entryId": "target",
                    "workbookId": None,
                    "collectionId": None,
                    "collectionTitle": "Synthetic",
                    "scope": "dataset",
                    "key": None,
                    "displayKey": None,
                    "type": "dataset",
                    "isDelegated": False,
                }
            )
        return {**pair, "isDelegated": False}

    def update(p):
        existing[1]["isDelegated"] = p["delegation"]
        return {**pair, "isDelegated": p["delegation"]}

    def delete(p):
        assert p == pair
        return {**pair, "isDelegated": existing.pop()["isDelegated"]}

    site.routes.update(
        getSharedEntryBindings=links,
        getEntriesRelations={"relations": []},
        getSharedEntryDelegation=lambda _: {**pair, "isDelegated": existing[1]["isDelegated"]},
        createSharedEntryBinding=create,
        updateSharedEntryBinding=update,
        deleteSharedEntryBinding=delete,
    )
    args = {"target_type": kind, "source_id": "source", "target_id": "target"}
    assert not site.invoke("shared_preview", action="create", delegation=True, **args)["ok"]
    for action in ("create", "update", "delete"):
        extra = {"delegation": action == "update"} if action != "delete" else {}
        plan = site.invoke("shared_preview", action=action, **args, **extra)
        assert plan["ok"], plan
        if action == "delete":
            assert not submit(site, plan, "shared_apply")["ok"]
        result = submit(
            site, plan, "shared_apply", **({"confirmed_delete": plan["confirmed_delete"]} if action == "delete" else {})
        )
        assert result["readback_verified"], result
        assert existing[0]["workbookId"] == "other"
        if action == "create":
            assert not site.invoke("shared_preview", action="create", delegation=False, **args)["ok"]
            permissions["entries"]["source"]["fullPermissions"]["createEntryBinding"] = True
    assert len(existing) == 1


def test_mismatched_shared_delegation_and_opaque_pages(installation):
    site = installation()
    site.routes.update(
        getSharedEntryDelegation={"sourceId": "wrong", "targetId": "target", "isDelegated": True},
        getSharedEntryBindings={"items": [], "nextPageToken": "opaque"},
    )
    assert not site.invoke("shared", action="delegation", source_id="source", target_id="target")["ok"]
    page = site.invoke("shared", action="bindings", entry_id="source", entry_as="target")
    assert not page["complete"] and page["next_page_token"] == "opaque"
    assert not site.invoke("shared", action="bindings", entry_id="source", entry_as="target", page_token="opaque")["ok"]
