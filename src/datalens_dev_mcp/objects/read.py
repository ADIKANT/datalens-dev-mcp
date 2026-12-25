from __future__ import annotations

import base64
import json
import re
from collections.abc import Mapping
from typing import Any, Protocol

from datalens_dev_mcp.api.errors import (
    ERROR_DIAGNOSTIC_FIELDS,
    DataLensApiError,
    InputContractError,
    ResponseIdentityError,
    error_response,
)
from datalens_dev_mcp.api.revisions import selected_revision
from datalens_dev_mcp.objects.navigation import inventory_filters
from datalens_dev_mcp.objects.relations import (
    CHART_TYPES,
    EDITOR_SUBTYPES,
    canonical_object_type,
    compact_object_index,
    object_identity,
    relation_page,
)


class ReadApi(Protocol):
    def read(self, method: str, payload: dict[str, Any]) -> dict[str, Any]: ...


class ReadSdk(Protocol):
    def get_object(
        self,
        object_type: str,
        object_id: str,
        *,
        branch: str = "saved",
        revision_id: str | None = None,
    ) -> dict[str, Any]: ...


class ObjectReadService:
    def __init__(self, *, api: ReadApi, sdk: ReadSdk) -> None:
        self.api = api
        config = getattr(api, "config", None)
        self.connection_scope = config.scope_id() if hasattr(config, "scope_id") else None
        self.sdk = sdk

    def confirm_absence(self, object_type: str, object_id: str, *, acknowledged: bool) -> bool:
        """A 404 may hide an existing object. Require a delete ACK and a separate complete inventory."""
        if not acknowledged:
            return False
        if object_type == "workbook":
            return self.api.read("getWorkbooksByIds", {"workbookIds": [object_id]}) == []
        result = self.api.read("getEntries", {"ids": [object_id], "pageSize": 1})
        return result.get("entries") == [] and not result.get("nextPageToken")

    def object_revisions(
        self, entry_id: str, *, page_size: int = 25, page_token: str | None = None,
        rev_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        """Read one provider-ordered history page; flags are not a multi-page snapshot."""
        if not isinstance(entry_id, str) or not entry_id.strip():
            raise InputContractError("entry_id must be a nonempty string")
        if type(page_size) is not int or not 1 <= page_size <= 1000:
            raise InputContractError("page_size must be between 1 and 1000")
        if page_token is not None and not isinstance(page_token, str):
            raise InputContractError("page_token must be the opaque string returned by getRevisions")
        if rev_ids is not None and (not isinstance(rev_ids, list) or not 1 <= len(rev_ids) <= 1000
                                    or any(not isinstance(value, str) or not value for value in rev_ids)):
            raise InputContractError("rev_ids must contain between 1 and 1000 nonempty revision IDs")
        payload: dict[str, Any] = {"entryId": entry_id, "pageSize": page_size}
        if page_token is not None:
            payload["pageToken"] = page_token
        if rev_ids is not None:
            payload["revIds"] = rev_ids
        result: dict[str, Any] = {
            "identity": {"entry_id": entry_id}, "entries": [], "complete": False,
            "coverage": {"page_size": page_size, "page_token": page_token, "rev_ids": rev_ids,
                         "order": "provider", "snapshot_consistency": "unverified"},
            "next_page_token": None,
        }
        try:
            raw = self.api.read("getRevisions", payload)
            if not isinstance(raw, Mapping):
                raise TypeError("response must be an object")
            page = _unwrap(raw)
            entries = page.get("entries")
            if not isinstance(entries, list):
                raise TypeError("response.entries must be a list, including when empty")
            if len(entries) > page_size:
                raise ValueError("response.entries exceeds the requested page size")
            for index, item in enumerate(entries):
                if (not isinstance(item, Mapping)
                        or any(not isinstance(item.get(key), str) or not item[key]
                               for key in ("revId", "updatedAt", "updatedBy"))
                        or any(type(item.get(key)) is not bool for key in ("isSaved", "isPublished"))):
                    raise ValueError(f"response.entries has an invalid revision at index {index}")
            token = page.get("nextPageToken")
            if "nextPageToken" in page and not isinstance(token, str):
                raise TypeError("response.nextPageToken must be a string when present")
            if token and token == page_token:
                raise ValueError("response.nextPageToken repeats the requested token")
            result.update(ok=True, entries=[{key: item[key] for key in
                          ("revId", "updatedAt", "updatedBy", "isSaved", "isPublished")} for item in entries],
                          complete=not token, next_page_token=token or None)
            result["coverage"]["revision_count"] = len(entries)
        except (DataLensApiError, ValueError, TypeError) as exc:
            if not isinstance(exc, DataLensApiError):
                exc = DataLensApiError(f"getRevisions: {exc}", method="getRevisions",
                                       remote_code="invalid_response", stage="response_validation")
            result.update(error_response(exc))
        return result

    def workbooks_list(self, *, page_size: int = 100, max_pages: int = 100,
                       continuation: str | None = None, **options) -> dict[str, Any]:
        return self._paginate("getWorkbooksList", inventory_filters(options), page_size=page_size, max_pages=max_pages,
                              continuation=continuation)

    def workbook_entries(
        self,
        workbook_id: str,
        *,
        page_size: int = 100,
        max_pages: int = 100,
        continuation: str | None = None,
        **options,
    ) -> dict[str, Any]:
        return self._paginate(
            "getWorkbookEntries",
            {"workbookId": workbook_id, **inventory_filters(options, entries=True)},
            page_size=page_size,
            max_pages=max_pages,
            continuation=continuation,
        )

    def _paginate(
        self,
        method: str,
        base_payload: dict[str, Any],
        *,
        page_size: int,
        max_pages: int,
        continuation: str | None = None,
    ) -> dict[str, Any]:
        page_limit = 200 if method == "getWorkbookEntries" else 1000
        if not 1 <= page_size <= page_limit:
            raise ValueError(f"page_size must be between 1 and {page_limit}")
        if not 1 <= max_pages <= 1000:
            raise ValueError("max_pages must be between 1 and 1000")
        binding = [method, base_payload, page_size, self.connection_scope]
        state = _inventory_state(continuation, binding)
        start_page = state.get("next_page", 0)
        objects: dict[str, dict[str, Any]] = {}
        token = ""
        pages = 0
        seen_tokens: set[str] = set(state.get("seen_tokens", []))
        partial_reason = "page_limit_reached"
        failure = None
        complete = False
        container = "entries" if method == "getWorkbookEntries" else "workbooks"
        while pages < max_pages:
            # Numeric workbook pages and opaque relation tokens have separate contracts.
            payload = {**base_payload, "pageSize": page_size, "page": start_page + pages}
            try:
                raw = self.api.read(method, payload)
                if not isinstance(raw, Mapping):
                    raise TypeError("response must be an object")
                page = _unwrap(raw)
                values = page.get(container)
                if not isinstance(values, list):
                    raise TypeError(f"response.{container} must be a list, including when empty")
                invalid = []
                for index, item in enumerate(values):
                    identity_keys = ("entryId", "id", "objectId", "workbookId")
                    if not isinstance(item, Mapping):
                        invalid.append(index)
                        continue
                    raw_id = next((item[key] for key in identity_keys if key in item), None)
                    if (not isinstance(raw_id, str) or not raw_id.strip()
                            or any(key in item and not isinstance(item[key], str) for key in ("scope", "type", "subtype"))):
                        invalid.append(index)
                        continue
                    if method == "getWorkbookEntries" and item.get("workbookId", base_payload["workbookId"]) != base_payload["workbookId"]:
                        invalid.append(index)
                        continue
                    object_id, object_type = object_identity(item)
                    if object_id in objects and object_identity(objects[object_id])[1] != object_type:
                        invalid.append(index)
                        continue
                    objects[object_id] = dict(item)
                next_token = page.get("nextPageToken")
                if next_token is not None and not isinstance(next_token, str):
                    raise ValueError("response.nextPageToken must be a string or null")
                token = next_token.strip() if next_token else ""
                if invalid:
                    raise ValueError(f"response.{container} has invalid items at indexes {invalid[:20]}")
            except (DataLensApiError, ValueError, TypeError) as exc:
                if not isinstance(exc, DataLensApiError):
                    exc = DataLensApiError(f"{method}: {exc}", method=method, remote_code="invalid_response")
                failure = error_response(exc)
                partial_reason = failure["code"]
                break
            pages += 1
            if not token:
                complete = True
                break
            if token in seen_tokens:
                partial_reason = "repeated_page_token"
                break
            seen_tokens.add(token)
        result = {
            "ok": failure is None,
            "complete": complete,
            "partial_reason": "" if complete else partial_reason,
            "page_count": pages,
            "object_count": len(objects),
            "next_page_token": token or None,
            "next_page": None if complete else start_page + pages,
            "continuation": None if complete or partial_reason == "repeated_page_token" else _encode_continuation({
                "binding": binding, "next_page": start_page + pages, "seen_tokens": sorted(seen_tokens),
            }),
            "result_scope": "incremental_pages" if continuation else "initial_pages",
            "consistency_note": "Numeric pagination is not an atomic inventory snapshot; membership may change.",
            "objects": compact_object_index(objects.values()),
        }
        if "orderField" in base_payload or "orderBy" in base_payload:
            positions = {key: i for i, key in enumerate(objects)}
            result["objects"].sort(key=lambda row: positions[row["id"]])
        if base_payload.get("includePermissionsInfo"):
            for row in result["objects"]:
                row["permissions"] = objects[row["id"]].get("permissions")
        if failure:
            result.update(error=failure["error"], code=failure["code"], next_action=failure["next_action"],
                          failed_page=start_page + pages, method=method)
            result.update({key: failure[key] for key in (*ERROR_DIAGNOSTIC_FIELDS, "diagnostic_id", "helper_exit_status",
                                                        "elapsed_sec") if key in failure and failure[key] is not None})
        return result

    def object_get(
        self,
        object_type: str,
        object_id: str,
        *,
        branch: str = "saved",
        revision_id: str | None = None,
        view: str = "full",
        fields: list[str] | None = None,
    ) -> dict[str, Any]:
        _validate_view(view, fields)
        requested_type = canonical_object_type(object_type)
        if not isinstance(object_id, str) or not object_id.strip():
            raise InputContractError("object_id must be a nonempty string")
        if branch not in {"saved", "published"}:
            raise InputContractError("branch must be saved or published")
        if revision_id is not None and (not isinstance(revision_id, str) or not revision_id):
            raise InputContractError("revision_id must be a nonempty string when supplied")
        caps = getattr(self.api, "capabilities", None)
        if caps and caps.config.api_version == "2" and requested_type in {"dashboard", "wizard_chart"}:
            from datalens_dev_mcp.api.legacy_documents import FAMILIES, read_legacy

            method = "get" + FAMILIES[requested_type]
            if caps.require(method).get("legacy_format"):
                payload = read_legacy(self.api, method, object_id, branch, revision_id)
            else:
                payload = self.sdk.get_object(object_type, object_id, branch=branch, revision_id=revision_id)
        elif requested_type == "datalens_skill":
            request = {"entryId": object_id, "includePermissions": True,
                       **({"revId": revision_id} if revision_id else {"branch": branch})}
            payload = self.api.read("getSkill", request)
            pointer = revision_id or payload.get("savedId" if branch == "saved" else "publishedId")
            if not pointer or payload.get("revId") != pointer:
                raise DataLensApiError("Skill revision is missing or differs from the selected branch",
                                       remote_code="identity_mismatch", stage="response_validation")
        elif requested_type == "report":
            from datalens_dev_mcp.authoring.reports import read_report

            payload = read_report(self.api, object_id, branch, revision_id)
        elif object_type == "html_page":
            from datalens_dev_mcp.authoring.html_page import supports

            request = {"entryId": object_id, **({"revId": revision_id} if revision_id else {"branch": branch})}
            registry = caps.registry if caps else getattr(self.api, "operation_registry", None)
            if supports(registry, "getHtmlPage", "includeLinks"):
                request["includeLinks"] = True
            raw = self.api.read("getHtmlPage", request)
            payload = _unwrap(raw) if isinstance(raw, Mapping) else raw
        else:
            payload = self.sdk.get_object(object_type, object_id, branch=branch, revision_id=revision_id)
        if not isinstance(payload, Mapping):
            raise DataLensApiError("Provider object response must be an object", remote_code="invalid_response",
                                   stage="response_validation", response_received=True, dispatch_state="dispatched")
        if requested_type == "connection":
            from datalens_dev_mcp.api.connections import clean_connection

            payload = clean_connection(dict(payload), reading=True)
        observed_id, observed_type = object_identity(payload)
        entry = payload.get("entry") if isinstance(payload.get("entry"), Mapping) else {}
        observed_subtype = payload.get("type") or entry.get("type")
        observed_branch = payload.get("branch") or entry.get("branch")
        actual_revision = selected_revision(
            payload, branch=branch, revision_id=revision_id, object_id=object_id,
            dataset=requested_type == "dataset" and caps is not None,
        )
        unbranched = requested_type in {"workbook", "connection"}
        requested = {"object_type": object_type, "object_id": object_id, "branch": branch,
                     "revision_id": revision_id}
        observed = {"object_type": observed_type, "object_id": observed_id, "subtype": observed_subtype,
                    "branch": observed_branch, "revision_id": actual_revision}
        if observed_id != object_id:
            raise ResponseIdentityError("object_id", requested, observed)
        # Editor draft aliases carry a renderer subtype, while provider identity
        # reports the editor_chart family. Keep the requested identity in the
        # envelope so existing operation receipts can reconcile without replay.
        requested_subtype = "advanced-chart_node" if object_type == "advanced_chart" else object_type
        if ((requested_type == "chart" and observed_type not in CHART_TYPES)
                or (observed_type in CHART_TYPES | {"dashboard", "dataset", "connection", "html_page", "workbook", "report", "datalens_skill"}
                    and requested_type != "chart" and observed_type != requested_type)):
            raise ResponseIdentityError("object_type", requested, observed)
        if (requested_subtype in EDITOR_SUBTYPES and observed_subtype in EDITOR_SUBTYPES
                and observed_subtype != requested_subtype):
            raise ResponseIdentityError("subtype", requested, observed)
        if not unbranched and not revision_id and observed_branch and observed_branch != branch:
            raise ResponseIdentityError("branch", requested, observed)
        result = {
            "ok": True,
            "identity": {
                "object_type": observed_type if requested_type == "chart" else object_type,
                "object_id": object_id,
                "branch": "unbranched" if unbranched else branch,
                "revision_id": actual_revision or None,
            },
            "object": payload,
            "observed_identity": observed,
        }
        if caps and not unbranched and not actual_revision:
            result.update(full_state=False, revision_status="unverified", warnings=[{
                "code": "revision_unverified", "path": "/entry/revId" if entry else "/revId",
                "message": "Ревизия выбранной ветки не подтверждена. Замена объекта заблокирована.",
            }])
        if requested_type == "dataset" and caps:
            from datalens_dev_mcp.dataset.observed import source_warnings

            warnings = source_warnings(payload, caps.registry.schemas)
            if warnings:
                result.update(full_state=False, source_contract_verified=False, warnings=warnings)
        if requested_type == "datalens_skill":
            result["untrusted_content"] = True
        if object_type == "html_page":
            result["metadata_verified"] = bool(actual_revision)
            result["content_status"] = "unavailable"
            try:
                if not actual_revision or not callable(getattr(self.sdk, "html_content", None)):
                    raise DataLensApiError("Exact-revision HTML preview is unavailable", stage="html_preview")
                content = self.sdk.html_content(object_id, actual_revision)
                result["object"] = {**payload, "content": content}
                result["content_status"] = "content_checked"
            except (DataLensApiError, ValueError, TypeError) as exc:
                result.update(complete=False, full_state=False, content_error=error_response(exc)["code"])
        return _read_view(result, view=view, fields=fields, branch=branch)

    def publication_manifest(self, relations: dict[str, Any], targets: list[dict[str, Any]]) -> dict[str, Any]:
        """Plan only explicitly selected direct dependencies and the root; never publish."""
        if (relations.get("direction") != "from" or not relations.get("complete")
                or (relations.get("consumed_page_tokens") or [""])[0] != ""):
            raise InputContractError("publication manifest requires complete direct dependency relations (direction=from)")
        if not isinstance(targets, list) or not 1 <= len(targets) <= 50:
            raise InputContractError("publish_targets requires 1 to 50 explicit targets")
        root = relations["object_id"]
        allowed = {row["id"]: row.get("object_type") for row in relations["relations"]}
        allowed[root] = "dashboard"
        ids = [target.get("object_id") for target in targets]
        if len(set(ids)) != len(ids):
            raise InputContractError("publish_targets contains duplicate object IDs")
        for target in targets:
            oid, kind = target.get("object_id"), target.get("object_type")
            if oid not in allowed or kind != allowed[oid] or kind not in {"dashboard", "editor_chart", "wizard_chart", "ql_chart"}:
                raise InputContractError("publish target must match the root or an observed direct dependency identity")
            if not isinstance(target.get("expected_saved_revision"), str) or not target["expected_saved_revision"]:
                raise InputContractError("each publish target requires its intended expected_saved_revision")
        rows = []
        for target in sorted(targets, key=lambda target: target["object_id"] == root):
            oid, kind = target["object_id"], target["object_type"]
            row = {"object_id": oid, "object_type": kind, "intended_revision": target["expected_saved_revision"]}
            try:
                saved = self.object_get(kind, oid, branch="saved")
                published = self.object_get(kind, oid, branch="published")
                entry = saved["object"].get("entry", saved["object"])
                row.update(saved_revision=saved["identity"]["revision_id"],
                           published_revision=published["identity"]["revision_id"],
                           workbook_id=entry.get("workbookId"), subtype=entry.get("type"),
                           provider_scope={"tenant_id": entry.get("tenantId")} )
                row["ready"] = row["saved_revision"] == row["intended_revision"]
                row["already_published"] = row["published_revision"] == row["intended_revision"]
            except (DataLensApiError, ValueError, TypeError) as exc:
                row.update(ready=False, error=error_response(exc)["code"])
            rows.append(row)
        return {"ready": all(row["ready"] for row in rows), "objects": rows, "provider_writes": 0,
                "order": "selected direct dependencies before root",
                "coverage": "explicit selection only; direct relations are not revision-bound or transitive",
                "next_action": "Publish each selected target with its intended revision after a fresh read; stop on drift. "
                               "Then read the published root and dependencies. This preflight is not atomic CAS."}

    def object_relations(
        self,
        object_id: str,
        *,
        direction: str = "to",
        page_size: int = 100,
        max_pages: int = 100,
        page_token: str | None = None,
        _visited_tokens: list[str] | None = None,
    ) -> dict[str, Any]:
        if not 1 <= page_size <= 1000 or not 1 <= max_pages <= 1000:
            raise ValueError("page_size and max_pages must be between 1 and 1000")
        if direction not in {"to", "from"}:
            raise ValueError("relation direction must be to or from")
        if page_token is not None and not isinstance(page_token, str):
            raise ValueError("page_token must be the opaque string returned by getEntriesRelations")
        entries: dict[str, dict[str, Any]] = {}
        token = page_token or ""
        pages = 0
        partial_reason = ""
        provider_partial = False
        failure = None
        visited = set(_visited_tokens or [])
        consumed_tokens: list[str] = []
        while pages < max_pages:
            if token in visited:
                partial_reason = "pagination_cursor_cycle"
                token = ""
                break
            payload: dict[str, Any] = {"entryIds": [object_id], "limit": page_size, "linkDirection": direction}
            if token:
                payload["pageToken"] = token
            visited.add(token)
            try:
                raw = self.api.read("getEntriesRelations", payload)
            except Exception as exc:  # noqa: BLE001 - retain pages without exposing arbitrary exceptions
                if not isinstance(exc, DataLensApiError):
                    exc = DataLensApiError("getEntriesRelations read failed", method="getEntriesRelations",
                                           stage="provider_read")
                failure = error_response(exc)
                partial_reason = "relation_read_failed"
                break
            page = relation_page(raw)
            for item in page.entries:
                relation_id, _ = object_identity(item)
                prior = entries.get(relation_id)
                if prior is not None and any(prior.get(key) != item.get(key) for key in ("scope", "type", "subtype")):
                    page.errors.append("response has conflicting types for one entry identity")
                    continue
                entries[relation_id] = item
            if not page.provider_complete:
                provider_partial = True
                partial_reason = "provider_relations_partial"
            if page.errors:
                failure = error_response(DataLensApiError(
                    "getEntriesRelations: " + "; ".join(page.errors[:20]), method="getEntriesRelations",
                    remote_code="invalid_response", stage="response_validation", response_received=True,
                ))
                partial_reason = "invalid_response"
                break  # Never consume the continuation from an invalid page.
            pages += 1
            consumed_tokens.append(token)
            token = page.next_page_token or ""
            if token and token in visited:
                partial_reason = "pagination_cursor_cycle"
                token = ""
                break
            if not token:
                break
        result = {
            "ok": failure is None,
            "object_id": object_id,
            "direction": direction,
            "relation_kind": "dependencies" if direction == "from" else "consumers",
            "coverage": "direct API-visible relations from the requested page token; not transitive or revision-bound",
            "complete": not token and not partial_reason,
            "partial_reason": partial_reason or ("page_limit_reached" if token else ""),
            "provider_complete": not provider_partial,
            "page_count": pages,
            "next_page_token": token or None,
            "consumed_page_tokens": consumed_tokens,
            "relations": compact_object_index(entries.values()),
        }
        if failure:
            result.update(failure, failed_page=pages)
            if partial_reason == "invalid_response":
                result.update(next_page_token=None, restart_required=True)
        return result

    def dashboard_snapshot(
        self,
        dashboard_id: str,
        *,
        branch: str = "saved",
        revision_id: str | None = None,
        reference_dashboard_id: str | None = None,
        page_size: int = 100,
        max_pages: int = 100,
        continuation: str | None = None,
        view: str = "full",
        fields: list[str] | None = None,
    ) -> dict[str, Any]:
        _validate_view(view, fields)
        if not 1 <= page_size <= 1000 or not 1 <= max_pages <= 1000:
            raise ValueError("page_size and max_pages must be between 1 and 1000")
        binding = [dashboard_id, branch, revision_id, reference_dashboard_id, view, fields, "from", self.connection_scope]
        state = _continuation_state(continuation, binding)
        target = self.object_get("dashboard", dashboard_id, branch=branch, revision_id=revision_id)
        reasons = [reason for reason in state.get("reasons", []) if reason not in {
            "unresolved_dependencies", "reference_read_failed", "reference_partial", "target_partial",
        }]
        target_revision = target["identity"]["revision_id"]
        if continuation and state["target_revision"] != target_revision:
            reasons.append("target_revision_drift")
        if target["object"].get("complete") is False:
            reasons.append("target_partial")
        relation_result = ({"ok": True, "complete": True, "provider_complete": True,
                            "relations": [], "next_page_token": None, "consumed_page_tokens": [],
                            "partial_reason": ""} if state.get("relations_done") else self.object_relations(
            dashboard_id, direction="from", page_size=page_size, max_pages=max_pages, page_token=state.get("token"),
            _visited_tokens=state.get("consumed_tokens"),
        ))
        seen = dict(state.get("seen", {}))
        pending = list(state.get("unresolved", []))
        unresolved = []
        dependencies: list[dict[str, Any]] = []
        new_relations: list[dict[str, Any]] = []
        attempted: set[str] = set()
        for relation in [*pending, *relation_result["relations"]]:
            object_id = str(relation["id"])
            normalized_type = object_identity(relation)[1]
            if object_id in seen:
                if seen[object_id] != normalized_type:
                    reasons.append("dependency_graph_drift")
                continue
            if object_id in attempted:
                continue
            attempted.add(object_id)
            new_relations.append(relation)
            if object_id == dashboard_id:
                seen[object_id] = normalized_type
                continue  # The target is already read; self/cyclic edges add no dependency.
            if normalized_type not in {
                "connection",
                "dataset",
                "wizard_chart",
                "editor_chart",
                "ql_chart",
                "dashboard",
            }:
                unresolved.append({**relation, "reason": "unknown_type"})
                continue
            try:
                dependency = self.object_get(normalized_type, object_id, branch=branch)
            except Exception:  # noqa: BLE001 - failed dependencies must remain explicitly unresolved
                unresolved.append({**relation, "reason": "dependency_read_failed"})
                continue
            if dependency["object"].get("complete") is False:
                unresolved.append({**relation, "reason": "dependency_partial"})
            else:
                seen[object_id] = normalized_type
            dependencies.append(_read_view(dependency, view=view, fields=fields, branch=branch))
        if unresolved:
            reasons.append("unresolved_dependencies")
        reference = None
        if reference_dashboard_id:
            try:
                reference = self.object_get("dashboard", reference_dashboard_id, branch=branch)
            except Exception:  # noqa: BLE001 - preserve target/dependencies when the optional reference fails
                reasons.append("reference_read_failed")
                reference = {
                    "ok": False,
                    "complete": False,
                    "partial_reason": "reference_read_failed",
                    "requested_identity": {
                        "object_type": "dashboard",
                        "object_id": reference_dashboard_id,
                        "branch": branch,
                    },
                }
            else:
                reference_complete = reference["object"].get("complete") is not False
                reference = _read_view(reference, view=view, fields=fields, branch=branch)
                reference["complete"] = reference_complete
                if not reference_complete:
                    reasons.append("reference_partial")
        if not relation_result["provider_complete"]:
            reasons.append("provider_relations_partial")
        persistent_reasons = sorted(set(reasons))
        if not relation_result["complete"] and relation_result["partial_reason"] not in reasons:
            reasons.append(relation_result["partial_reason"])
        token = relation_result["next_page_token"]
        cursor = None
        consumed_tokens = list(state.get("consumed_tokens", []))
        consumed_tokens.extend(relation_result["consumed_page_tokens"])
        if token and token in consumed_tokens:
            reasons.append("pagination_cursor_cycle")
            token = None
        if token or unresolved:
            cursor = _encode_continuation(
                {
                    "binding": binding,
                    "token": token or "",
                    "relations_done": relation_result["complete"],
                    "target_revision": state.get("target_revision", target_revision),
                    "seen": seen,
                    "unresolved": unresolved,
                    "reasons": persistent_reasons,
                    "consumed_tokens": consumed_tokens,
                }
            )
        result: dict[str, Any] = {
            "ok": relation_result["ok"],
            "complete": not reasons,
            "coverage": "target and its direct API-visible dependencies, plus optional reference; not transitive",
            "partial_reason": reasons[0] if reasons else "",
            "partial_reasons": sorted(set(reasons)),
            "continuation": cursor,
            "result_scope": "incremental_page" if continuation else "initial_pages",
            "graph_consistency": "drift_detected" if any("drift" in reason for reason in reasons) else "unverified",
            "consistency_note": "Provider relation pagination has no snapshot version; membership and dependency revisions across pages are not proven stable.",
            "target": _read_view(target, view=view, fields=fields, branch=branch),
            "relations": new_relations,
            "relation_scan": {key: value for key, value in relation_result.items() if key != "relations"},
            "dependencies": dependencies,
            "unresolved_relations": unresolved,
        }
        if reference is not None:
            result["reference"] = reference
        return result


def _validate_view(view: str, fields: list[str] | None) -> None:
    if view not in {"full", "summary", "projection"}:
        raise ValueError("view must be full, summary or projection")
    if view == "projection":
        if not fields or any(
            not isinstance(path, str) or not path.startswith("/") or re.search(r"~(?![01])", path) for path in fields
        ):
            raise ValueError("projection requires fields as nonempty JSON pointers, for example /data/name")
    elif fields is not None:
        raise ValueError("fields requires view=projection")


def _read_view(result: dict[str, Any], *, view: str, fields: list[str] | None, branch: str) -> dict[str, Any]:
    if view == "full":
        return result
    payload = result["object"]
    identity = result["identity"]
    projected: dict[str, Any] = {}
    missing: list[str] = []
    for path in fields or []:
        value: Any = payload
        try:
            for key in path[1:].split("/"):
                key = key.replace("~1", "/").replace("~0", "~")
                if isinstance(value, list):
                    if not re.fullmatch(r"0|[1-9][0-9]*", key):
                        raise KeyError(key)
                    value = value[int(key)]
                else:
                    value = value[key]
            projected[path] = value
        except (KeyError, IndexError, TypeError, ValueError):
            missing.append(path)
    return {
        "ok": result["ok"],
        "identity": identity,
        **({"observed_identity": result["observed_identity"]} if "observed_identity" in result else {}),
        **{key: result[key] for key in ("warnings", "source_contract_verified", "revision_status") if key in result},
        "read_view": view,
        "full_state": False,
        "complete": payload.get("complete") is not False,
        "projection": fields or [],
        "missing_fields": missing,
        "summary": {"top_level_fields": sorted(payload), "field_count": len(payload)},
        "object": projected,
        "full_read": {
            "tool": "dl_object_get",
            "arguments": {
                "object_type": identity["object_type"],
                "object_id": identity["object_id"],
                "branch": branch,
                "revision_id": identity["revision_id"],
            },
        },
    }


def _encode_continuation(state: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(state, separators=(",", ":")).encode()).decode()


def _inventory_state(cursor: str | None, binding: list[Any]) -> dict[str, Any]:
    if cursor is None:
        return {}
    try:
        state = json.loads(base64.b64decode(cursor, altchars=b"-_", validate=True))
        if (not isinstance(state, dict) or state.get("binding") != binding
                or type(state.get("next_page")) is not int or state["next_page"] < 0
                or not isinstance(state.get("seen_tokens"), list)
                or any(not isinstance(value, str) for value in state["seen_tokens"])):
            raise ValueError("scope or pagination mismatch")
        return state
    except (ValueError, TypeError, UnicodeError) as exc:
        raise ValueError("invalid inventory continuation or scope/page_size mismatch") from exc


def _continuation_state(cursor: str | None, binding: list[Any]) -> dict[str, Any]:
    if cursor is None:
        return {}
    try:
        state = json.loads(base64.b64decode(cursor, altchars=b"-_", validate=True))
        if not isinstance(state, dict) or state.get("binding") != binding:
            raise ValueError("scope mismatch")
        if not isinstance(state.get("seen"), dict) or not isinstance(state.get("unresolved"), list):
            raise TypeError("invalid state")
        if not isinstance(state.get("token"), str) or not isinstance(state.get("reasons"), list):
            raise TypeError("invalid state")
        if (not isinstance(state.get("consumed_tokens"), list)
                or any(not isinstance(token, str) for token in state["consumed_tokens"])):
            raise TypeError("invalid consumed tokens")
        if "target_revision" not in state:
            raise ValueError("missing target revision")
        return state
    except (ValueError, TypeError, UnicodeError) as exc:
        raise ValueError("invalid continuation or target/branch/revision/view mismatch; restart the snapshot") from exc


def _unwrap(raw: Mapping[str, Any]) -> Mapping[str, Any]:
    value = raw
    while isinstance(value.get("result"), Mapping):
        value = value["result"]
    if isinstance(value.get("response"), Mapping):
        value = value["response"]
    return value
