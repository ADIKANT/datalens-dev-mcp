"""Check native title settings and bind insight sources within a page or slide group."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from copy import deepcopy

from datalens_dev_mcp.api.discovery import feature_keys, title_alignments
from datalens_dev_mcp.api.errors import InputContractError
from datalens_dev_mcp.api.schemas import OperationRegistry


def _fields(registry: OperationRegistry, method: str) -> set[str]:
    keys = feature_keys(registry, method)
    if not keys.intersection({"widgetTabIds", "widgetTabId"}):
        raise InputContractError("native_feature_unavailable: this contract has no insight widget")
    return keys


def _nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def _chart_ids(items):
    return Counter(
        tab["id"]
        for row in items
        if isinstance(row, dict) and row.get("type") == "widget" and isinstance(row.get("data"), dict)
        for tab in row["data"].get("tabs") or []
        if isinstance(tab, dict) and _nonempty(tab.get("id"))
    )


def _bind(sources, items):
    if not isinstance(sources, list) or not 1 <= len(sources) <= 5:
        raise InputContractError("neuro_widget/sources requires one to five charts on this page")
    widgets = {row["id"]: row["data"]["tabs"] for row in items if row["type"] == "widget"}
    refs = []
    for i, source in enumerate(sources):
        path = f"neuro_widget/sources/{i}"
        if (
            not isinstance(source, Mapping)
            or set(source) - {"item_id", "chart_id", "tab_title"}
            or not _nonempty(source.get("item_id"))
            or not all(map(_nonempty, source.values()))
        ):
            raise InputContractError(f"{path} requires item_id and optional chart_id or tab_title")
        matches = [
            tab["id"]
            for tab in widgets.get(source["item_id"], [])
            if ("chart_id" not in source or tab["chartId"] == source["chart_id"])
            and ("tab_title" not in source or tab["title"] == source["tab_title"])
        ]
        if len(matches) != 1 or matches[0] in refs:
            raise InputContractError(f"{path} must resolve to one distinct chart tab on the same page")
        refs.append(matches[0])
    return refs


def compile_insights(tab: dict, spec: Mapping, registry: OperationRegistry) -> None:
    slots = {item["id"]: item for item in tab["items"]}
    for item in spec["items"]:
        if item["kind"] != "neuro_widget":
            continue
        fields = _fields(registry, "createDashboard")
        refs = _bind(item.get("sources"), tab["items"])
        if not _nonempty(item.get("prompt")) or "title" in item and not _nonempty(item["title"]):
            raise InputContractError("neuro_widget requires a nonempty prompt and optional nonempty title")
        if any(type(item[k]) is not bool for k in ("show_title", "show_actions") if k in item):
            raise InputContractError("show_title and show_actions must be booleans")
        slot = slots.get(item["item_id"])
        if not slot or slot["type"] != "text":
            raise InputContractError("Missing SDK layout slot for neuro_widget")
        data = {k: v for k, v in slot["data"].items() if k in {"backgroundSettings", "borderRadius"}}
        data.update(prompt=item["prompt"], hideTitle=not item.get("show_title", True))
        if "title" in item:
            data["title"] = item["title"]
        if "show_actions" in item:
            if "hideActions" not in fields:
                raise InputContractError("native_feature_unavailable: neuro_widget/show_actions")
            data["hideActions"] = not item["show_actions"]
        if "widgetTabIds" in fields:
            data["widgetTabIds"] = refs
        elif len(refs) == 1:
            data["widgetTabId"] = refs[0]
        else:
            raise InputContractError("This installation supports only one chart per insight")
        slot.update(type="neuro_widget", data=data)


def _local_endpoints(tab: dict) -> set[str]:
    items = [*(tab.get("items") or []), *(tab.get("globalItems") or [])]
    endpoints = set(_chart_ids(items))
    for item in items:
        if not isinstance(item, dict):
            continue
        if item.get("type") == "control" and _nonempty(item.get("id")):
            endpoints.add(item["id"])
        if item.get("type") == "group_control" and isinstance(item.get("data"), dict):
            endpoints.update(
                row["id"]
                for row in item["data"].get("group") or []
                if isinstance(row, dict) and _nonempty(row.get("id"))
            )
    return endpoints


def _check_removed_endpoints(before: dict, after: dict, index: int) -> None:
    # Only reject links made dangling by this change. Some installations retain
    # historical edge types that cannot be reconstructed with the current SDK.
    removed = _local_endpoints(before) - _local_endpoints(after)
    if removed:
        for i, edge in enumerate(after.get("connections") or []):
            if not isinstance(edge, dict):
                continue
            for key in ("from", "to"):
                if edge.get(key) in removed:
                    raise InputContractError(
                        f"tabs/{index}/connections/{i}/{key} still refers to a removed chart or selector. "
                        "Address that connection in the same patch."
                    )


def check_title_alignment(items, previous, registry: OperationRegistry, method: str) -> None:
    """Reject unsupported new values even when the provider accepts arbitrary data keys."""
    old = None
    allowed = None
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("data"), dict):
            continue
        if "horizontalAlignment" not in item["data"]:
            continue
        if old is None:
            old = {(row["id"], row.get("namespace")): row for row in previous
                   if isinstance(row, dict) and isinstance(row.get("id"), str)}
        before = old.get((item.get("id"), item.get("namespace")), {})
        value = item["data"]["horizontalAlignment"]
        if (before.get("type") == item.get("type") and isinstance(before.get("data"), dict)
                and "horizontalAlignment" in before["data"] and before["data"]["horizontalAlignment"] == value):
            continue
        if item.get("type") != "title":
            raise InputContractError("horizontalAlignment requires a title widget")
        if allowed is None:
            allowed = title_alignments(registry, method)
        if not allowed:
            raise InputContractError("native_feature_unavailable: title/data/horizontalAlignment")
        if value not in allowed:
            raise InputContractError(f"title/data/horizontalAlignment requires one of {', '.join(allowed)}")


def check_widget_references(
    data: dict, registry: OperationRegistry, method: str, *, previous: dict | None = None
) -> bool:
    """Normalize only supplied dashboard bindings. Leave all unrelated native fields untouched."""
    section = "slideGroups" if method.endswith("Report") else "tabs"
    old_groups = {row["id"]: row for row in (previous or {}).get(section, []) if isinstance(row, dict) and "id" in row}
    migrated = False
    fields = None
    for index, group in enumerate(data.get(section) or []):
        if not isinstance(group, dict):
            continue
        original_group = old_groups.get(group.get("id"))
        if section == "tabs" and original_group and group.get("connections"):
            _check_removed_endpoints(original_group, group, index)
        items = group.get("items") or []
        old_items = (original_group or {}).get("items") or []
        check_title_alignment(items, old_items, registry, method)
        insights = [item for item in items if isinstance(item, dict) and item.get("type") == "neuro_widget"]
        if not insights:
            continue
        old = {r["id"]: r.get("data") for r in old_items if r.get("type") == "neuro_widget"}
        counts, original = _chart_ids(items), _chart_ids(old_items)
        for item in insights:
            content = item.get("data")
            was = old.get(item.get("id"))
            if was == content and counts == original and was is not None:
                continue
            path = f"{section}/{index}/items/{item.get('id')}/data"
            if not isinstance(content, dict) or not _nonempty(content.get("prompt")):
                raise InputContractError(f"{path}/prompt must contain the requested analysis")
            if fields is None:
                fields = _fields(registry, method)
            if "widgetTabIds" in fields:
                # Legacy singular values never replace a newer array, including on imported snapshots.
                if "widgetTabId" in content and (not was or was.get("widgetTabId") != content["widgetTabId"]):
                    content.setdefault("widgetTabIds", [content["widgetTabId"]])
                    del content["widgetTabId"]
                    migrated = True
                refs = content.get("widgetTabIds")
                if refs is None and "widgetTabId" in fields and "widgetTabIds" not in content:
                    refs = [content.get("widgetTabId")]
                if not isinstance(refs, list) or not 1 <= len(refs) <= 5:
                    raise InputContractError(f"{path}/widgetTabIds requires one to five chart tabs")
            else:
                if "widgetTabIds" in content and (not was or was.get("widgetTabIds") != content["widgetTabIds"]):
                    raise InputContractError(f"{path}/widgetTabId requires one chart in this contract")
                refs = [content.get("widgetTabId")]
            if any(not _nonempty(ref) or counts[ref] != 1 for ref in refs) or len(set(refs)) != len(refs):
                raise InputContractError(f"{path}/widgetTabId references must identify distinct local chart tabs")
    return migrated


def dashboard_import(snapshot: dict, registry: OperationRegistry) -> dict:
    copied = deepcopy(snapshot)
    check_widget_references(copied.get("entry", copied)["data"], registry, "createDashboard")
    return copied
