"""Delivery and recipient changes are independent effects. No ACL edits or test messages."""

from __future__ import annotations

from datetime import date
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from datalens_dev_mcp.api.discovery import unavailable
from datalens_dev_mcp.api.errors import DataLensApiError, DataLensSafetyError, InputContractError, UncertainWriteError
from datalens_dev_mcp.api.evidence import entry_state_get
from datalens_dev_mcp.api.private import check_portable
from datalens_dev_mcp.api.sql_analysis import validate_alert
from datalens_dev_mcp.objects.access import _state, effective
from datalens_dev_mcp.objects.inventory import reference_edges, require_right, workbook_entries
from datalens_dev_mcp.objects.navigation import invalid, tenant_details
from datalens_dev_mcp.objects.preview import check_preview, check_scope, preview_result
from datalens_dev_mcp.objects.shared import read as shared_read
from datalens_dev_mcp.objects.sql_queries import connection
from datalens_dev_mcp.operation_store import OperationStore

_METHODS = {"create": "createSubscription", "update": "updateSubscription", "delete": "deleteSubscription"}
_LIST = {
    "workbook_id": "workbookId",
    "collection_id": "collectionId",
    "content_id": "contentEntryId",
    "trigger_id": "triggerEntryId",
    "page_token": "pageToken",
    "page_size": "limit",
    "order": "order",
    "search": "search",
    "created_by": "createdBy",
    "sort_by": "sortBy",
    "status": "status",
}
_FIELDS = {
    "title": "title",
    "description": "description",
    "content": "content",
    "artifact": "artifact",
    "meta": "meta",
    "trigger": "trigger",
    "self_subscribe_enabled": "selfSubscribeEnabled",
    "status": "status",
}


def _account(identifier):
    return {"subjectId": identifier, "subjectType": "userAccount"}


def _require(runtime, method):
    if method not in runtime.api.operation_registry.catalog()["operations"]:
        raise unavailable("not_available_in_installation", "This edition has no reviewed subscription contract", method)
    if runtime.api.capabilities:
        runtime.api.capabilities.require(method)


def _recipients(row):
    ids = [x["subjectId"] for x in row.get("recipients", ())]
    if len(set(ids)) != len(ids) or any(not i.strip() for i in ids):
        raise invalid("Subscription has ambiguous recipients")
    return sorted(ids)


def _public(row):
    _recipients(row)
    fields = (
        *_FIELDS.values(),
        "subscriptionId",
        "workbookId",
        "tenantId",
        "createdAt",
        "updatedAt",
        "createdBy",
        "updatedBy",
        "recipients",
        "suspendedAt",
        "suspensionReason",
        "suspendedReason",
    )
    result = {k: row[k] for k in fields if k in row}
    if row["status"] == "suspended":
        for key in ("suspensionReason", "suspendedReason"):
            if isinstance(row["meta"].get(key), str):
                result.setdefault("suspensionReason", row["meta"][key])
    check_portable(result)
    return result


def read(runtime, action, **options):
    if action == "get":
        _require(runtime, "getSubscription")
        target = options["subscription_id"]
        row = runtime.api.read("getSubscription", {"subscriptionId": target})
        if row["subscriptionId"] != target:
            raise invalid("Subscription identity mismatch")
        return {"ok": True, "subscription": _public(row)}
    _require(runtime, "getSubscriptions")
    query = {value: options[key] for key, value in _LIST.items() if key in options}
    if "recipient_id" in options:
        query["recipient"] = _account(options["recipient_id"])
    query.setdefault("limit", 100)
    result = runtime.api.read("getSubscriptions", query)
    rows = result["subscriptions"]
    for row in rows:
        if (
            any(row[k] != query[k] for k in ("workbookId", "status", "createdBy") if k in query)
            or any(
                row[k].get("entryId") != query[k + "EntryId"] for k in ("content", "trigger") if k + "EntryId" in query
            )
            or "recipient" in query
            and query["recipient"] not in row["recipients"]
        ):
            raise invalid("Subscription does not belong to the requested page scope")
    token = result.get("nextPageToken")
    return {
        "ok": True,
        "items": [_public(row) for row in rows],
        "complete": not token,
        "next_page_token": token or None,
    }


def _inventory(runtime, book):
    items = {}
    seen = set()
    options = {"workbook_id": book}
    for _ in range(1000):
        page = read(runtime, "list", **options)
        for row in page["items"]:
            if row["subscriptionId"] in items:
                raise invalid("Repeated subscription in workbook inventory")
            items[row["subscriptionId"]] = row
        if page["complete"]:
            return items
        token = page["next_page_token"]
        if not page["items"] or token in seen:
            break
        seen.add(token)
        options["page_token"] = token
    raise DataLensSafetyError("Incomplete subscription inventory")


def _address(runtime, body, rights):
    # Administrators can implicitly grant limitedViewer by adding a recipient.
    # An editor without binding management is restricted to existing members by DataLens.
    if not rights.get("updateAccessBindings"):
        return "provider_enforced_for_editor"
    direct, inherited, _ = _state(runtime, "workbook", body["workbookId"])
    allowed = {
        grant[1]
        for grant in direct | inherited
        if grant[0] == "userAccount" and grant[2].rsplit(".", 1)[-1] in {"admin", "viewer", "editor", "limitedViewer"}
    }
    if set(_recipients(body)) - allowed:
        raise DataLensSafetyError(
            "Unverified recipients may cause an implicit workbook grant. Confirm their existing access separately"
        )
    return "verified_existing_grants"


def _schedule(runtime, trigger, entries, book):
    options = trigger["options"]
    if options.get("timezone") is not None:
        try:
            ZoneInfo(options["timezone"])
        except (ValueError, ZoneInfoNotFoundError):
            raise InputContractError("Choose an IANA time zone") from None
    if options.get("endDate") is not None:
        try:
            date.fromisoformat(options["endDate"])
        except ValueError:
            raise InputContractError("Use an ISO calendar end date") from None
    if trigger["type"] == "sql":
        source = entries.get(trigger["entryId"])
        if not source or source["scope"] != "connection" or source["mirrored"]:
            raise DataLensSafetyError("Select an available alert connection in this workbook")
        validate_alert(options["query"])
        return connection(runtime, trigger["entryId"], workbook=book, execute=True)
    elif not options["expression"].strip() or trigger.get("entryId"):
        raise InputContractError("Provide a cron expression without a SQL alert connection")


def _publication(runtime, body):
    content = body["content"]
    book = body["workbookId"]
    entry = content["entryId"]
    rows = workbook_entries(runtime, book)
    target = rows.get(entry)
    if not target or target["scope"] != content["type"] or target.get("mirrored") or not target.get("publishedId"):
        raise DataLensSafetyError("Choose a published dashboard or report in this workbook")
    alert_connection = _schedule(runtime, body["trigger"], rows, book)
    if content["type"] == "report":
        if body["artifact"]["type"] != "pdf":
            raise InputContractError("Report subscriptions use PDF")
    else:
        if body["artifact"]["type"] != "png":
            raise InputContractError("Dashboard subscriptions use PNG")
        dash = runtime.api.read("getDashboard", {"dashboardId": entry, "branch": "published", "workbookId": book})[
            "entry"
        ]
        if dash["entryId"] != entry or dash["workbookId"] != book or dash["revId"] != target["publishedId"]:
            raise DataLensSafetyError("The published dashboard revision changed")
        tabs = {tab["id"] for tab in dash["data"]["tabs"]}
        for state in content["options"]["states"]:
            if state["tab"] not in tabs:
                raise InputContractError("Select a tab of the published dashboard")
            if state["state"]:
                entry_state_get(runtime, entry, state["state"])
    deps = reference_edges(runtime, [entry], "from")
    for dep in deps:
        if (
            dep["scope"] in {"connection", "dataset"}
            and dep["workbookId"] != book
            and not shared_read(runtime, "delegation", source_id=dep["entryId"], target_id=book)["delegation"]
        ):
            raise DataLensSafetyError("Shared subscription sources need existing delegation")
    return target["publishedId"], deps, alert_connection


def _same(current, body):
    if _recipients(current) != _recipients(body):
        return False
    for k, v in body.items():
        if k == "recipients":
            continue
        if k == "trigger" and v["type"] == "cron":
            v = {"entryId": None, **v}
        if current.get(k) != v:
            return False
    return True


def _review(runtime, change):
    method = _METHODS[change["action"]]
    _require(runtime, method)
    book = change["workbook_id"]
    rights = effective(runtime, "workbook", book)
    require_right(rights, "update")
    tenant = tenant_details(runtime)
    target = change.get("subscription_id")
    current = {}
    if target is not None:
        current = read(runtime, "get", subscription_id=target)["subscription"]
        if current["workbookId"] != book or current["tenantId"] != tenant["tenant_id"]:
            raise DataLensSafetyError("Subscription is outside the selected workbook or tenant")
        if change["action"] == "delete":
            if target not in _inventory(runtime, book):
                raise DataLensSafetyError("Deletion needs a complete subscription inventory")
            return (
                preview_result(runtime, change, evidence=current, confirmed_delete=target, current=current),
                method,
                {"subscriptionId": target},
            )
    elif any(row["title"] == change["title"] for row in _inventory(runtime, book).values()):
        raise DataLensSafetyError("An existing delivery uses this title. Inspect it before creating another")
    body = {"workbookId": book, "tenantId": tenant["tenant_id"]}
    if target is not None:
        body["subscriptionId"] = target
    for name, key in _FIELDS.items():
        if name in change:
            body[key] = change[name]
        elif key in current:
            body[key] = current[key]
    previous = current.get("content", {})
    content = body["content"]
    if ("content" in change and previous.get("type") == content["type"] == "dash"
            and previous.get("entryId") == content["entryId"]):
        # A state edit on this dashboard should retain mail text and AI settings.
        # Never transfer either option to another dashboard or a report.
        body["content"] = {**content, "options": {**previous["options"], **content["options"]}}
    if not body["title"].strip():
        raise InputContractError("Give this delivery a title")
    if body["status"] == "suspended":
        raise InputContractError("Suspension is provider-managed. Explicitly choose stopped or authorized reactivation")
    old = _recipients(current)
    new = sorted(change.get("recipient_ids", old))
    if not new and not body["selfSubscribeEnabled"] and body["status"] == "active":
        raise InputContractError("Specify existing recipients or explicitly enable self-subscription")
    body["recipients"] = [_account(i) for i in new]
    check_portable(body)
    registry = runtime.api.capabilities.registry if runtime.api.capabilities else runtime.api.operation_registry
    registry.validate(method, body)
    if current and _same(current, body):
        raise InputContractError("No effective change to this subscription")
    delivery = body["status"] == "active"
    recipients = old != new or current.get("selfSubscribeEnabled", False) != body["selfSubscribeEnabled"]
    roles = _address(runtime, body, rights) if delivery or recipients else "no_new_delivery"
    # Suspending an active delivery must stay possible if the dashboard itself was removed.
    editing = any(key in change for key in ("content", "artifact", "trigger"))
    published, deps, alert_connection = _publication(runtime, body) if delivery or editing else (None, [], None)
    sql = delivery and body["trigger"]["type"] == "sql"
    ai = delivery and (body["content"]["options"].get("aiSummary") or {}).get("enabled", False)
    if ai and tenant["settings"].get("aiAssistantProhibited"):
        raise DataLensSafetyError("AI summaries are disabled for this tenant")
    return (
        preview_result(
            runtime,
            change,
            evidence=[current, body, published, deps, roles, alert_connection],
            alert_connection=alert_connection,
            current=current,
            proposed=body,
            published_revision=published,
            dependencies=deps,
            recipient_access=roles,
            recipients_added=sorted(set(new) - set(old)),
            recipients_removed=sorted(set(old) - set(new)),
            delivery=delivery,
            recipient_change=recipients,
            sql_alert=sql,
            ai_summary=ai,
            limitations=[
                "RLS is not supported for delivery. Verify the entire published data scope.",
                "Recipients need an active seat. Channel preferences are set by the service.",
                *(
                    [
                        "Verify one Boolean or integer column and no more than one row on the selected connection. No query was executed."
                    ]
                    if sql
                    else []
                ),
            ],
        ),
        method,
        body,
    )


def preview(runtime, **change):
    return _review(runtime, change)[0]


def apply(
    runtime,
    change,
    provider_scope,
    preview_digest,
    operation_id=None,
    confirmed_delete=None,
    allow_delivery=False,
    allow_recipient_change=False,
    allow_sql_alert=False,
    allow_ai_summary=False,
):
    scope = check_scope(runtime, provider_scope)
    review, method, body = _review(runtime, change)
    check_preview(review, preview_digest)
    if confirmed_delete != review.get("confirmed_delete"):
        raise DataLensSafetyError("Use only the reviewed subscription ID for deletion")
    for key, granted in (
        ("recipient_change", allow_recipient_change),
        ("delivery", allow_delivery),
        ("sql_alert", allow_sql_alert),
        ("ai_summary", allow_ai_summary),
    ):
        if review.get(key) and not granted:
            raise DataLensSafetyError("Explicit authority required for " + key)
    store = OperationStore()
    book = change["workbook_id"]
    with store.domain_claim(scope, operation_id, "subscription", change, targets=("delivery:" + book,)) as (
        record,
        prior,
    ):
        if prior:
            return prior
        answer = runtime.api.write(method, body)
        deleted = change["action"] == "delete"
        identifier = body["subscriptionId"] if deleted else answer["subscriptionId"]
        if not identifier or (
            not deleted
            and (
                identifier != body.get("subscriptionId", identifier)
                or answer["workbookId"] != book
                or answer["tenantId"] != body["tenantId"]
            )
        ):
            raise UncertainWriteError("Unexpected subscription identity", method=method)
        state = {"subscription_id": identifier, "action": change["action"], "workbook_id": book}
        store.finish_domain(record, state, status="accepted")
        try:
            if deleted:
                ok = identifier not in _inventory(runtime, book)
            else:
                row = read(runtime, "get", subscription_id=identifier)["subscription"]
                state["subscription_status"] = row["status"]
                ok = _same(row, body)
        except (DataLensApiError, DataLensSafetyError, ValueError, KeyError, TypeError):
            ok = False
        if not ok:
            return store.finish_domain(
                record,
                state,
                status="inconclusive",
                next_action="Check status, recipients and configuration before any new change. Do not replay",
            )
        return store.finish_domain(record, state, verified=True)
