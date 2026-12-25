"""The synthetic delivery service records configuration; no messages are sent."""

import json

import pytest
from test_access_bindings import actor, rights, submit

from datalens_dev_mcp.operation_store import OperationStore

CREATE = {
    "action": "create",
    "workbook_id": "book",
    "title": "Weekly sample",
    "status": "active",
    "recipient_ids": ["reader"],
    "self_subscribe_enabled": False,
    "content": {
        "type": "dash",
        "entryId": "board00000001",
        "options": {"states": [{"state": "view", "tab": "page", "parameters": {"period": "day"}}]},
    },
    "trigger": {"type": "cron", "options": {"timezone": "Europe/Moscow", "expression": "0 8 * * 1"}},
    "artifact": {"type": "png", "options": {"size": [1280, 850]}},
}
REPORT = {
    **CREATE,
    "content": {"type": "report", "entryId": "report", "options": {"states": [{"parameters": {"category": "sample"}}]}},
    "artifact": {"type": "pdf", "options": {}},
}
UPDATE = {"action": "update", "workbook_id": "book", "subscription_id": "weekly"}
FLAGS = {"allow_delivery": True, "allow_recipient_change": True}


def delivery(site):
    rights(
        site,
        workbooks={
            "book": {"listAccessBindings": True, "updateAccessBindings": True, "limitedView": False, "update": True}
        },
    )
    entry = {
        **site.sample("getWorkbookEntries")["entries"][0],
        "workbookId": "book",
        "isLocked": False,
        "mirrored": False,
        "publishedId": "live",
    }
    entries = [{**entry, "entryId": "board00000001" if k == "dash" else k, "scope": k}
               for k in ("dash", "report", "connection")]
    dash = site.sample("getDashboard")
    dash["entry"].update(entryId="board00000001", workbookId="book", revId="live", publishedId="live")
    dash["entry"]["data"]["tabs"][0]["id"] = "page"
    records = {}

    def save(body):
        assert "recipient_ids" not in body
        current = {**site.sample("getSubscription"), **body, "subscriptionId": "weekly", "suspendedAt": None}
        current["trigger"].setdefault("entryId", None)
        records["weekly"] = current
        return current

    def delete(body):
        records.pop(body["subscriptionId"])
        return {}

    site.routes.update(
        getTenantDetails={**site.sample("getTenantDetails"), "orgId": site.config.org_id},
        getWorkbookEntries={"entries": entries},
        getDashboard=dash,
        getEntriesRelations={"relations": []},
        getEntryState={**site.sample("getEntryState"), "entryId": "board00000001", "hash": "view"},
        listWorkbookAccessBindings={
            "nextPageToken": "",
            "subjectsWithBindings": [
                actor("reader", "datalens.workbooks.viewer"),
                actor("second", inherited=["datalens.collections.viewer"]),
            ],
        },
        getSubscription=lambda body: records[body["subscriptionId"]],
        getSubscriptions=lambda body: {"subscriptions": list(records.values())},
        createSubscription=save,
        updateSubscription=save,
        deleteSubscription=delete,
    )
    return records


@pytest.mark.parametrize("description", [CREATE, REPORT])
def test_subscriptions_require_specific_authority_and_keep_configuration(installation, description):
    site = installation()
    records = delivery(site)
    plan = site.invoke("subscription_preview", **description)
    assert plan["ok"] and plan["recipients_added"] == ["reader"], plan
    for opts in [{}, {"allow_delivery": True}, {"allow_recipient_change": True}]:
        assert not submit(site, plan, "subscription_apply", **opts)["ok"]
    assert not records
    created = submit(site, plan, "subscription_apply", **FLAGS)
    assert created["readback_verified"] and created["subscription_id"] == "weekly", created
    assert not site.invoke("subscription_preview", **description)["ok"]
    assert site.invoke("subscription", action="get", subscription_id="weekly")["subscription"]["status"] == "active"
    assert site.invoke("subscription", action="list", workbook_id="book", recipient_id="reader")["complete"]
    review = site.invoke("subscription_preview", **UPDATE, recipient_ids=["second"])
    assert review["recipients_removed"] == ["reader"]
    assert not submit(site, review, "subscription_apply", allow_delivery=True)["ok"]
    assert submit(site, review, "subscription_apply", **FLAGS)["readback_verified"]
    assert records["weekly"]["content"] == description["content"]
    site.routes.pop("getWorkbookEntries")  # Stopping must remain possible after source removal.
    stop = site.invoke("subscription_preview", **UPDATE, status="stopped")
    records["weekly"]["title"] = "Concurrent change"
    assert not submit(site, stop, "subscription_apply")["ok"]
    stop = site.invoke("subscription_preview", **UPDATE, status="stopped")
    assert submit(site, stop, "subscription_apply")["readback_verified"]
    records["weekly"].update(status="suspended", meta={"suspensionReason": "Unavailable"})
    suspended = site.invoke("subscription", action="get", subscription_id="weekly")
    assert suspended["subscription"]["suspensionReason"] == "Unavailable", suspended
    assert not site.invoke("subscription_preview", **UPDATE, title="Unrequested activation")["ok"]
    delete = site.invoke("subscription_preview", **{**UPDATE, "action": "delete"})
    assert not submit(site, delete, "subscription_apply", confirmed_delete="other")["ok"]
    assert submit(site, delete, "subscription_apply", confirmed_delete="weekly")["readback_verified"]
    assert not records
    for path in OperationStore().root.rglob("*.json"):
        assert "reader" not in path.read_text() and "0 8 * * 1" not in path.read_text()


def test_scope_implicit_grant_and_unknown_capability_are_not_deliveries(installation):
    site = installation()
    delivery(site)
    for changes in [
        {"recipient_ids": ["no-existing-grant"]},
        {"recipient_ids": ["reader", "reader"]},
        {"artifact": {"type": "png", "options": {"size": [100]}}},
        {"trigger": {"type": "cron", "options": {"expression": "0 8 * * 1", "timezone": "Missing/Zone"}}},
        {"content": {**CREATE["content"], "options": {"states": [{"state": "view", "tab": "foreign"}]}}},
        {"status": "suspended"},
        {"recipients": [{"subjectId": "foreign"}]},
        {"channel": "telegram"},
        {"trigger": {"type": "sql", "entryId": "connection", "options": {"query": "SELECT 1; SELECT 0"}}},
    ]:
        assert not site.invoke("subscription_preview", **{**CREATE, **changes})["ok"], changes
    assert all("create" not in m and "update" not in m for m, b in site.calls)
    site = installation("enterprise")
    assert not site.invoke("subscription_preview", **CREATE)["ok"] and not site.calls


def test_query_alert_and_summary_have_independent_effects(installation):
    site = installation()
    records = delivery(site)
    from datalens_dev_mcp.api.schemas import example

    cn = example(site.registry.schemas["trino1"], site.registry.schemas)
    cn.update(type="trino", id="connection", workbook_id="book", raw_sql_level="dashsql")
    site.routes.update(
        getConnection=cn,
        getEntriesPermissions={
            "connection": {"permissions": {"read": True, "edit": False, "admin": False, "execute": True}}
        },
    )
    alert = {"type": "sql", "entryId": "connection", "options": {"query": "SELECT COUNT(*) > 1 FROM sample"}}
    plan = site.invoke(
        "subscription_preview",
        **{
            **CREATE,
            "trigger": alert,
            "content": {
                **CREATE["content"],
                "options": {**CREATE["content"]["options"], "aiSummary": {"enabled": True, "prompt": "Сводка"}},
            },
        },
    )
    assert plan["ok"] and plan["sql_alert"] and plan["ai_summary"], plan
    assert not submit(site, plan, "subscription_apply", **FLAGS, allow_sql_alert=True)["ok"]
    assert not submit(site, plan, "subscription_apply", **FLAGS, allow_ai_summary=True)["ok"]
    result = submit(site, plan, "subscription_apply", **FLAGS, allow_sql_alert=True, allow_ai_summary=True)
    assert result["readback_verified"] and records["weekly"]["trigger"] == alert
    assert "SELECT" not in json.dumps(site.invoke("operation_get", operation_id=result["operation_id"]))
    assert not any(m.startswith("run") for m, b in site.calls)


def test_custom_text_is_update_only_and_is_preserved_when_a_state_changes(installation):
    site = installation()
    records = delivery(site)
    content = CREATE["content"]
    copy = {"enabled": True, "headerContent": "Weekly totals", "footerContent": "Verified totals"}
    options = {**content["options"], "customText": copy}
    assert not site.invoke("subscription_preview", **{**CREATE, "content": {**content, "options": options}})["ok"]
    assert not records
    plan = site.invoke("subscription_preview", **CREATE)
    assert submit(site, plan, "subscription_apply", **FLAGS)["readback_verified"]
    review = site.invoke("subscription_preview", **UPDATE, content={**content, "options": options})
    assert review["ok"] and not review["recipient_change"]
    result = submit(site, review, "subscription_apply", allow_delivery=True)
    assert result["readback_verified"] and records["weekly"]["content"]["options"] == options
    receipt = site.invoke("operation_get", operation_id=result["operation_id"], include_detail=True)
    assert receipt["ok"] and copy["headerContent"] not in str(receipt)
    state = {**options["states"][0], "parameters": {"period": "month"}}
    changed = {**content, "options": {"states": [state]}}
    review = site.invoke("subscription_preview", **UPDATE, content=changed)
    assert review["ok"] and review["proposed"]["content"]["options"].get("customText") == copy
    assert "customText" not in changed["options"]
    assert submit(site, review, "subscription_apply", allow_delivery=True)["readback_verified"]
    disable = {**copy, "enabled": False, "headerContent": "", "footerContent": ""}
    changed["options"]["customText"] = disable
    review = site.invoke("subscription_preview", **UPDATE, content=changed)
    assert submit(site, review, "subscription_apply", allow_delivery=True)["readback_verified"]
    assert records["weekly"]["content"]["options"]["customText"] == disable


def test_state_edit_retains_ai_delivery_and_requires_authority_until_explicitly_disabled(installation):
    site = installation()
    records = delivery(site)
    content = CREATE["content"]
    ai = {"enabled": True, "prompt": "Monthly summary"}
    options = {**content["options"], "aiSummary": ai}
    initial = site.invoke("subscription_preview", **{**CREATE, "content": {**content, "options": options}})
    assert submit(site, initial, "subscription_apply", **FLAGS, allow_ai_summary=True)["readback_verified"]
    state = {**options["states"][0], "parameters": {"period": "month"}}
    changed = {**content, "options": {"states": [state]}}
    plan = site.invoke("subscription_preview", **UPDATE, content=changed)
    assert plan["ok"] and plan["ai_summary"] and plan["proposed"]["content"]["options"]["aiSummary"] == ai
    assert not submit(site, plan, "subscription_apply", allow_delivery=True)["ok"]
    assert records["weekly"]["content"]["options"] == options
    changed["options"]["aiSummary"] = {**ai, "enabled": False}
    plan = site.invoke("subscription_preview", **UPDATE, content=changed)
    assert not plan["ai_summary"]
    assert submit(site, plan, "subscription_apply", allow_delivery=True)["readback_verified"]
    assert records["weekly"]["content"] == changed


def test_subscription_state_cannot_override_server_context(installation):
    site = installation()
    delivery(site)
    state = {**CREATE["content"]["options"]["states"][0], "parameters": {"_sys.today": "private-value"}}
    content = {**CREATE["content"], "options": {"states": [state]}}
    result = site.invoke("subscription_preview", **{**CREATE, "content": content})
    assert not result["ok"] and "system parameter" in str(result) and "private-value" not in str(result)
    assert not any(method in ("createSubscription", "updateSubscription") for method, _ in site.calls)
