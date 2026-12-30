from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from datetime import UTC, datetime
from functools import wraps
from typing import Any, Protocol
from uuid import uuid4

from datalens_dev_mcp.api.connections import CREDENTIAL_KEYS as _CREDENTIAL_KEYS
from datalens_dev_mcp.api.errors import (
    ERROR_DIAGNOSTIC_FIELDS,
    DataLensApiError,
    DataLensSafetyError,
    InputContractError,
    ReceiptPersistenceError,
    UncertainWriteError,
    error_response,
    safe_error_text,
)
from datalens_dev_mcp.authoring.advice import advice, unique
from datalens_dev_mcp.authoring.artifacts import resolve_artifact
from datalens_dev_mcp.editor.formatting import EDITOR_TYPES, format_editor_payload
from datalens_dev_mcp.editor.validation import TAB_FIELDS as _EDITOR_ARTIFACT_TABS
from datalens_dev_mcp.objects.relations import object_identity
from datalens_dev_mcp.operation_store import OperationStore, normalize_operation

_PROMOTABLE_VIEWS = EDITOR_TYPES | {"wizard_chart", "dashboard", "dash"}


class MutationBackend(Protocol):
    def create(self, draft: dict[str, Any], destination: dict[str, Any]) -> dict[str, Any]: ...
    def update(self, object_type: str, object_id: str, snapshot: dict[str, Any], *,
               mode: str = "save", expected_connection: dict | None = None) -> dict[str, Any]: ...
    def publish(self, object_type: str, object_id: str, saved: dict[str, Any]) -> dict[str, Any]: ...


class ObjectReader(Protocol):
    def object_get(
        self, object_type: str, object_id: str, *, branch: str = "saved", revision_id: str | None = None
    ) -> dict[str, Any]: ...


def _workbook_patch(patch: dict[str, Any]) -> dict[str, str]:
    """Keep the public name alias while comparing the provider's title field."""
    if not isinstance(patch, dict) or set(patch) - {"title", "name", "description"}:
        raise InputContractError("Workbook edits support only title (or name) and description")
    if "title" in patch and "name" in patch and patch["title"] != patch["name"]:
        raise InputContractError("Workbook name and title disagree. Supply one title.")
    normalized = {"title" if key == "name" else key: value for key, value in patch.items()}
    if any(not isinstance(value, str) for value in normalized.values()) or not normalized.get("title", "x").strip():
        raise InputContractError("Workbook title must be nonempty and description must be a string")
    return normalized


def _check_dashboard_patch_level(current: dict[str, Any], patch: dict[str, Any]) -> None:
    """Reject edits outside the dashboard document the SDK will serialize."""
    wrapped = isinstance(current.get("entry"), dict)
    level = "patch.entry" if wrapped else "patch"
    path = "/entry/data" if wrapped else "/data"
    fields = ("data", "meta", "annotation")

    def mismatch(reason: str) -> InputContractError:
        return InputContractError(
            f"Saved dashboard data is at {path}. {reason} Use dashboard_patch for edits by native ID."
        )

    if wrapped:
        for field in fields:
            if field in patch:
                raise mismatch(f"Remove patch.{field} and supply {level}.{field} only.")
    document = patch.get("entry", {}) if wrapped else patch
    if not isinstance(document, dict):
        raise mismatch(f"{level} must be an object. Use {level}.data for dashboard content.")
    if "entry" in document:
        nested = document["entry"]
        field = next((key for key in fields if isinstance(nested, dict) and key in nested), "data")
        raise mismatch(f"Remove the extra {level}.entry wrapper and use {level}.{field}.")
    if "object" in patch or "object" in document:
        raise mismatch(f"Omit the object wrapper from the read result. Use {level}.data for dashboard content.")
    for key in ("tabs", "settings"):
        if key in patch or key in document:
            raise mismatch(f"Put {key} at {level}.data.{key}.")
    if "data" in document and not isinstance(document["data"], dict):
        raise mismatch(f"{level}.data must be an object.")


def _prepare_raw_patch(object_type: str, current: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    if object_type == "workbook":
        return _workbook_patch(patch)
    if object_type == "dashboard" and patch:
        _check_dashboard_patch_level(current, patch)
    return format_editor_payload(patch, object_type, current=current)


def semantic_merge(base: Any, patch: Any) -> Any:
    """Merge mappings narrowly; lists are intentional atomic values."""
    if isinstance(base, dict) and isinstance(patch, dict):
        result = deepcopy(base)
        for key, value in patch.items():
            result[key] = semantic_merge(base.get(key), value) if key in base else deepcopy(value)
        return result
    return deepcopy(patch)


def semantic_diff(current: Any, proposed: Any, path: str = "", *, address_items: bool = False) -> list[dict[str, Any]]:
    # Only explicitly expanded previews expose individual view settings or Dataset components.
    # Reordered collections and ambiguous IDs remain one atomic change.
    if address_items and isinstance(current, list) and isinstance(proposed, list) and len(current) == len(proposed):
        identity = "guid" if path == "/dataset/result_schema" else "id"
        ids = [item.get(identity) for item in current if isinstance(item, dict)]
        if (len(ids) == len(current) and all(isinstance(key, str) and key for key in ids)
                and len(set(ids)) == len(ids)
                and all(isinstance(item, dict) and item.get(identity) == key for item, key in zip(proposed, ids))):
            return [change for i, item in enumerate(current)
                    for change in semantic_diff(item, proposed[i], f"{path}/{i}", address_items=True)]
    if isinstance(current, dict) and isinstance(proposed, dict):
        changes: list[dict[str, Any]] = []
        for key in sorted(set(current) | set(proposed)):
            child = f"{path}/{key.replace('~', '~0').replace('/', '~1')}"
            if key not in current:
                changes.append({"path": child, "before": None, "after": deepcopy(proposed[key])})
            elif key not in proposed:
                changes.append({"path": child, "before": deepcopy(current[key]), "after": None})
            else:
                changes.extend(semantic_diff(current[key], proposed[key], child, address_items=address_items))
        return changes
    return (
        [] if _json_equal(current, proposed) else [{"path": path or "/", "before": deepcopy(current), "after": deepcopy(proposed)}]
    )


def _json_equal(current: Any, proposed: Any) -> bool:
    # Python equates True with 1, including inside lists. These are different
    # JSON values and cannot authorize skipping a requested change.
    # JSON has one number type: providers may serialize SDK 18.0 as 18.
    if type(current) in (int, float) and type(proposed) in (int, float):
        return current == proposed
    if type(current) is not type(proposed):
        return False
    if isinstance(current, dict):
        return current.keys() == proposed.keys() and all(_json_equal(value, proposed[key]) for key, value in current.items())
    if isinstance(current, list):
        return len(current) == len(proposed) and all(_json_equal(a, b) for a, b in zip(current, proposed))
    return current == proposed


_ENTRY_KEYS = frozenset({
    "id", "entryId", "entry_id", "objectId", "workbookId", "workbook_id", "collectionId", "collection_id",
    "tenantId", "tenant_id", "organizationId", "orgId", "branch", "key", "scope", "type", "template",
    "revId", "rev_id", "revisionId", "revision_id", "savedId", "saved_id", "publishedId", "published_id",
})


def _check_patch_identity(current: dict[str, Any], proposed: dict[str, Any]) -> None:
    """A patch may repeat observed identity fields, never overwrite or erase them."""
    if not isinstance(proposed, dict):
        raise InputContractError("Expected an object patch")
    for name, protected in (("", _ENTRY_KEYS), ("entry", _ENTRY_KEYS), ("dataset", {"id", "revision_id"})):
        before = current.get(name, {}) if name else current
        after = proposed.get(name, {}) if name else proposed
        if not isinstance(before, dict) or not isinstance(after, dict):
            if _json_equal(before, after):
                continue
            raise InputContractError(f"Cannot change the {name} wrapper")
        for field in sorted(protected & (before.keys() | after.keys())):
            if field not in before or field not in after or not _json_equal(before[field], after[field]):
                location = f"{name}/" if name else ""
                raise InputContractError(f"Provider identity or revision field /{location}{field} is read-only")


def _owned_mutation(method):
    @wraps(method)
    def owned(self, *args, operation_id=None, **kwargs):
        operation_id = operation_id or str(uuid4())
        with self.store.mutation_lease(operation_id) as acquired:
            if not acquired:
                # Do not expose the other request's receipt before validating its scope/digest.
                return {"ok": False, "status": "pending", "operation_id": operation_id,
                        "owner_active": True, "write_replayed": False,
                        "next_action": "A live sender owns this operation; inspect its receipt after it returns"}
            return method(self, *args, operation_id=operation_id, **kwargs)
    return owned


class ObjectMutationService:
    def __init__(self, *, reader: ObjectReader, backend: MutationBackend, store: OperationStore | None = None,
                 provider_scope: str | None = None) -> None:
        self.reader = reader
        self.backend = backend
        self.store = store or OperationStore()
        self.provider_scope = provider_scope

    def _active_registry(self, draft):
        caps = getattr(self.backend, "capabilities", None)
        methods = {"wizard_chart": "createWizardChart", "dashboard": "createDashboard",
                   "ql_chart": "createQLChart", "connection": "createConnection", "report": "createReport"}
        if caps and draft.get("object_type") in methods:
            caps.require(methods[draft["object_type"]])
            return caps.registry
        return None

    def _registry_for_checks(self):
        from datalens_dev_mcp.api.schemas import OperationRegistry

        capabilities = getattr(self.backend, "capabilities", None)
        config = getattr(self.backend, "config", None)
        return capabilities.registry if capabilities else OperationRegistry.load(
            getattr(config, "installation", "yacloud"), getattr(config, "api_version", "3")
        )

    def _validate_visual_change(self, kind, current, proposed, patch=None):
        if kind == "dataset" and isinstance(current.get("dataset"), dict) and isinstance(proposed.get("dataset"), dict):
            from datalens_dev_mcp.dataset.sources import check_join_edit

            check_join_edit(current["dataset"], proposed["dataset"])
            return
        if kind not in {"dashboard", "report", "wizard_chart"}:
            return
        document = proposed.get("entry", proposed)
        if not isinstance(document, dict) or not isinstance(document.get("data"), dict):
            return
        registry = self._registry_for_checks()
        if kind == "wizard_chart":
            # Keep v2 on its dedicated converter. The SDK repeats this check on
            # fresh state and resolves any field types needed for a comparison.
            if str(registry.metadata.get("api_version", "3")) == "3":
                from datalens_dev_mcp.wizard.native import validate_native_change

                validate_native_change(current, proposed, registry)
            return
        from datalens_dev_mcp.dashboard.references import check_widget_references

        previous = current.get("entry", current).get("data")
        method = "updateDashboard" if kind == "dashboard" else "updateReport"
        normalized = check_widget_references(document["data"], registry, method, previous=previous)
        if normalized and patch is not None:
            # The entire array is the provider replacement unit. Readback must compare
            # the normalized intent, not the legacy spelling supplied in the delta.
            patch.get("entry", patch)["data"]["tabs"] = deepcopy(document["data"]["tabs"])

    def _content_patch(self, kind, current, patch):
        if kind != "html_page":
            return current, _prepare_raw_patch(kind, current["object"], patch)
        from datalens_dev_mcp.authoring.html_page import edit_page, linked_ids

        page = current["object"]
        delta = edit_page(self._registry_for_checks(), page, patch)
        if "allowedEntryIds" in delta:
            current = {**current, "object": {**page, "allowedEntryIds": linked_ids(page)}}
        return current, delta

    def diff(
        self, object_type: str, object_id: str, patch: dict[str, Any] | None = None, *,
        restore: dict[str, Any] | None = None,
        dashboard_patch: dict[str, Any] | None = None, report_patch: dict[str, Any] | None = None,
        include_proposed: bool = False,
        artifact_path: str | None = None, artifact_sha256: str | None = None, expected_revision: str | None = None,
    ) -> dict[str, Any]:
        if sum(value is not None for value in (patch, dashboard_patch, report_patch, artifact_path, restore)) != 1:
            raise InputContractError("Supply exactly one of patch, dashboard_patch, report_patch, restore or artifact_path")
        if restore is not None:
            from datalens_dev_mcp.objects.backup import restore_patch

            patch = restore_patch({"object_type": object_type, "object_id": object_id, "restore": restore}, self.provider_scope)
        artifact = None
        if artifact_path is not None:
            artifact = _resolve_update_change({"object_type": object_type, "object_id": object_id,
                "artifact_path": artifact_path, **({"artifact_sha256": artifact_sha256} if artifact_sha256 else {}),
                **({"expected_revision": expected_revision} if expected_revision else {})})
            patch = artifact["patch"]
        elif artifact_sha256 is not None or expected_revision is not None:
            raise InputContractError("artifact_sha256/expected_revision in diff require artifact_path")
        if dashboard_patch is not None and object_type != "dashboard":
            raise InputContractError("dashboard_patch requires object_type dashboard")
        current = self.reader.object_get(object_type, object_id, branch="saved")
        if current.get("revision_status") == "unverified":
            raise InputContractError("A saved revision is required to prepare a replacement")
        if current.get("source_contract_verified") is False:
            raise InputContractError("Cannot prepare a replacement for an unverified Dataset source type")
        if (restore is not None or artifact) and (not _usable_full_read(current)
                or expected_revision and current.get("identity", {}).get("revision_id") != expected_revision
                or artifact and artifact.get("artifact_variant") and current.get("observed_identity", {}).get("subtype") != artifact["artifact_variant"]):
            raise InputContractError("Artifact diff requires complete saved state with the expected revision and subtype")
        if report_patch is not None:
            from datalens_dev_mcp.authoring.reports import edit_report

            if object_type != "report" or not _usable_full_read(current):
                raise InputContractError("report_patch requires the full saved report")
            proposed, patch = edit_report(current["object"], report_patch)
        elif dashboard_patch is not None:
            from datalens_dev_mcp.dashboard.composition import apply_dashboard_patch

            if not _usable_full_read(current):
                raise InputContractError("dashboard_patch requires complete full saved state")
            proposed, _ = apply_dashboard_patch(current["object"], dashboard_patch)
        else:
            current, patch = self._content_patch(object_type, current, patch)
            proposed = semantic_merge(current["object"], patch)
        from datalens_dev_mcp.api.legacy_documents import validate_legacy_edit

        _check_patch_identity(current["object"], proposed)
        self._validate_visual_change(object_type, current["object"], proposed)
        validate_legacy_edit(self.backend, object_type, current["object"], proposed, addressed=dashboard_patch is not None)
        changes = semantic_diff(_recordable(current["object"], object_type), _recordable(proposed, object_type),
                                address_items=include_proposed and (dashboard_patch is not None or object_type == "dataset"))
        result = {
            "ok": True,
            "identity": current["identity"],
            "changes": _compact_diff(changes),
            "changed_field_count": len(changes),
            "diff_complete": len(changes) <= 50,
            "warnings": advice(proposed if object_type in {"dashboard", "report"} else patch or {},
                               current=current["object"]),
        }
        if include_proposed:
            result["proposed"] = _recordable(proposed, object_type)
        if artifact:
            result.update(artifact_sha256=artifact_sha256, expected_revision=expected_revision)
        return result

    @_owned_mutation
    def create_objects(
        self,
        drafts: list[dict[str, Any]],
        destination: dict[str, Any],
        *,
        delivery_mode: str = "save",
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        if delivery_mode != "save":
            raise InputContractError("create delivery_mode must be 'save'; publish is an explicit later operation")
        from datalens_dev_mcp.dashboard.composition import bind_object_references, dependency_order

        try:
            drafts = dependency_order([resolve_artifact(draft) for draft in drafts])
        except (ValueError, TypeError) as exc:
            raise InputContractError(safe_error_text(exc)) from exc
        # A retry with the other alias must claim the same operation and target.
        # Leave conflicting labels intact for the per-item preflight below.
        for index, draft in enumerate(drafts):
            if (draft.get("object_type") == "workbook" and "title" in draft
                    and draft.get("name", draft["title"]) == draft["title"]):
                canonical = draft.copy()
                canonical["name"] = canonical.pop("title")
                drafts[index] = canonical
        admitted, record = self._record("create", {"drafts": drafts, "destination": destination}, operation_id)
        if not admitted:
            return record
        items = self._items(record, drafts, lambda d, i: str(d.get("client_ref") or f"create-{i}"))
        # Validate the complete typed batch before its first effect. Keep the
        # existing per-item receipt and replay/unknown-outcome contract.
        from datalens_dev_mcp.authoring.validation import _validate_supported_draft

        retained = {"completed", "resolved", "uncertain"}
        invalid = False
        for index, draft in enumerate(drafts):
            if items[index].get("status") in retained:
                continue
            try:
                draft = drafts[index] = format_editor_payload(draft, str(draft.get("object_type")))
                registry = self._active_registry(draft)
                items[index]["warnings"] = advice(draft, prefix=f"drafts/{index}/", registry=registry)
                dataset = draft.get("dataset")
                joined = isinstance(dataset, dict) and ("sources" in dataset or "relations" in dataset)
                if draft.get("object_type") == "workbook" and (
                    set(destination) != {"collection_id"} or not isinstance(destination["collection_id"], str)
                    or not destination["collection_id"].strip()
                ):
                    raise InputContractError(
                        "A workbook needs destination.collection_id. For a root workbook use "
                        "dl_container_preview with action=create_workbook and collection_id=null."
                    )
                if joined or draft.get("object_type") in ("report", "workbook") or any(
                        key in draft for key in ("wizard", "dashboard", "recipe_id", "connection", "ql")):
                    errors, _ = _validate_supported_draft(
                        draft, str(draft.get("object_type")),
                        installation=getattr(getattr(self.backend, "config", None), "installation", "yacloud"),
                        registry=registry)
                    if errors:
                        error = errors[0]
                        raise InputContractError(f"{error['path']}: {error['message']}")
            except (DataLensApiError, ValueError, TypeError) as exc:
                self._failure(items[index], exc)
                invalid = True
        if invalid:
            return self._save(record)
        preflight = getattr(self.backend, "validate_create_batch", None)
        if callable(preflight):
            skipped = {index for index, item in enumerate(items) if item.get("status") in retained}
            failures = preflight(drafts, destination, skip_indices=skipped)
            for index, error in failures:
                self._failure(items[index], error)
                if _defer_rate_limited(items, index, error):
                    return self._save(record)
            if failures:
                return self._save(record)
        last_saved = None
        for index, draft in enumerate(drafts):
            item = items[index]
            if item.get("status") in retained:
                continue
            by_key = {row["key"]: row for row in items}
            if any(by_key[dep]["status"] != "completed" for dep in draft.get("depends_on", [])):
                item.update(status="pending", code="dependency_not_completed")
                last_saved = self._save(record)
                continue
            try:
                ids = {
                    key: row["target"]["object_id"]
                    for key, row in by_key.items()
                    if row["status"] == "completed" and row.get("target")
                }
                draft = bind_object_references(draft, ids)
                item["intent"] = _create_intent(draft, destination)
                item["desired"] = _create_desired(draft)
                if draft["object_type"] == "wizard_chart" and "expected_sources" in (draft.get("wizard") or {}):
                    item["exact_wizard_sources"] = True
                prepare = getattr(self.backend, "prepare_create", None)
                prepared = prepare(draft, destination) if callable(prepare) else None
                if prepared is not None:
                    draft = prepared["draft"]
                    item["desired"] = _recordable(prepared["expected_readback"], draft["object_type"])
                    item["create_recovery"] = _recordable(prepared["recovery"])
                self._begin(record, item)
                response = self.backend.create(draft, destination)
                object_id = str(response.get("object_id") or response.get("id") or "")
                if not object_id:
                    raise UncertainWriteError("create returned no object id")
                item["target"] = {"object_type": str(draft["object_type"]), "object_id": object_id}
                if isinstance(response.get("expected_readback"), dict):
                    item["desired"] = _recordable(response["expected_readback"], draft["object_type"])
                self._returned(record, item, response)
                value = response.get("object") or {}
                if draft["object_type"] == "connection" and value.get("operation") is not None:
                    # The response's operation is an opaque object in the API
                    # contract. No generic connection-operation read is exposed;
                    # an id or a guessed `done` field cannot establish readiness.
                    item["connection_operation"] = _recordable(value["operation"], "connection")
                    item.update(status="uncertain", code="connection_operation_incomplete",
                                next_action="Connection id retained; async operation completion is not verified. "
                                            "No supported generic operation poll; do not repeat create.")
                    last_saved = self._save(record)
                    continue
                self._verify_readback(item, branch="saved")
            except ReceiptPersistenceError:
                # Preserve the ACK/identity receipt; another save could mask it.
                raise
            except (DataLensApiError, ValueError, TypeError) as exc:
                self._failure(item, exc)
                if _defer_rate_limited(items, index, exc):
                    return self._save(record)
            last_saved = self._save(record)
        result = last_saved or self._save(record)
        if any(item.get("status") == "uncertain" and item.get("create_recovery") for item in items):
            return self._reconcile(record["operation_id"])
        return result

    @_owned_mutation
    def update_objects(
        self, changes: list[dict[str, Any]], *, delivery_mode: str = "save", operation_id: str | None = None
    ) -> dict[str, Any]:
        if delivery_mode not in {"save", "publish"} or (delivery_mode == "publish"
                and any(change.get("object_type") != "dataset" for change in changes)):
            raise InputContractError("update delivery_mode=publish requires only Dataset changes and creates new revisions")
        try:
            if delivery_mode != "save" and any("restore" in change for change in changes):
                raise InputContractError("Restore creates a saved revision. Review it before publication")
            changes = [_resolve_update_change(change, scope=self.provider_scope) for change in changes]
        except (ValueError, TypeError) as exc:
            raise InputContractError(safe_error_text(exc)) from exc
        admitted, record = self._record("update", {"changes": changes,
                                       **({"delivery_mode": "publish"} if delivery_mode == "publish" else {})}, operation_id)
        if not admitted:
            return record
        items = self._items(record, changes, lambda c, i: f"{c.get('object_type')}:{c.get('object_id')}")
        # Validate changed fields before any batch effect. A full-state metadata
        # repair may carry unchanged, already invalid fields; do not block it.
        from datalens_dev_mcp.dataset.contracts import validate_dataset_fields
        preflight_states: dict[int, dict[str, Any]] = {}
        invalid = False
        for index, change in enumerate(changes):
            patch = change.get("patch") or {}
            fields = (patch.get("dataset") or {}).get("result_schema") if isinstance(patch.get("dataset"), dict) else None
            if (change.get("object_type") == "dataset" and isinstance(fields, list)
                    and items[index].get("status") not in {"completed", "resolved", "uncertain", "blocked"}):
                report = validate_dataset_fields(fields)
                if not report["ok"]:
                    try:
                        before = self.reader.object_get("dataset", str(change["object_id"]), branch="saved")
                        preflight_states[index] = before
                        existing = (before.get("object", {}).get("dataset") or {}).get("result_schema")
                        if _usable_full_read(before) and _json_equal(existing, fields):
                            continue
                        issue = report["issues"][0]
                        raise InputContractError(f"{issue['path']}: {issue['message']}")
                    except (DataLensApiError, ValueError, TypeError) as exc:
                        self._failure(items[index], exc)
                        if _defer_rate_limited(items, index, exc):
                            return self._save(record)
                        invalid = True
        if invalid:
            return self._save(record)
        last_saved = None
        for index, change in enumerate(changes):
            item = items[index]
            if item.get("status") in {"completed", "resolved", "uncertain", "blocked"}:
                continue
            object_type, object_id = str(change["object_type"]), str(change["object_id"])
            try:
                current = preflight_states.get(index) or self.reader.object_get(object_type, object_id, branch="saved")
                if change.get("artifact_variant"):
                    subtype = (current.get("observed_identity") or {}).get("subtype")
                    if subtype != change["artifact_variant"]:
                        raise InputContractError("custom Editor artifact requires the exact observed renderer subtype")
                if current.get("source_contract_verified") is False:
                    item.update(status="blocked", code="unverified_source_type", warnings=current["warnings"],
                                next_action="Verify the source contract before replacing the Dataset.")
                    last_saved = self._save(record)
                    continue
                if not _usable_full_read(current):
                    item.update(
                        status="blocked",
                        code="full_read_required",
                        next_action="Read a complete full saved target before preparing replacement.",
                    )
                    last_saved = self._save(record)
                    continue
                actual_revision = str(current.get("identity", {}).get("revision_id") or "")
                expected = str(change.get("expected_revision") or "")
                if expected and actual_revision != expected:
                    item.update(
                        status="blocked",
                        code="revision_changed",
                        expected_revision=expected,
                        observed_revision=actual_revision,
                    )
                    last_saved = self._save(record)
                    continue
                current, patch = self._content_patch(object_type, current, change.get("patch") or {})
                proposed = semantic_merge(current["object"], patch)
                if object_type == "html_page" and "allowedEntryIds" in patch and not expected:
                    raise InputContractError("Changing HTML dataset access requires expected_revision")
                if object_type == "report":
                    if not expected or set(patch) - {"data", "meta", "annotation"}:
                        raise InputContractError("A report edit requires expected_revision and only mutable content")
                    if "report_patch" in change:
                        from datalens_dev_mcp.authoring.reports import edit_report

                        proposed, patch = edit_report(current["object"], change["report_patch"])
                if "dashboard_patch" in change:
                    from datalens_dev_mcp.dashboard.composition import apply_dashboard_patch

                    proposed, patch = apply_dashboard_patch(current["object"], change["dashboard_patch"])
                    item["exact_dashboard_tabs"] = True
                absent_paths = _remove_dashboard_params(proposed, change)
                self._validate_visual_change(object_type, current["object"], proposed, patch)
                item["warnings"] = advice(proposed if object_type in {"dashboard", "report"} else patch,
                                          current=current["object"], prefix=f"changes/{index}/")
                from datalens_dev_mcp.api.legacy_documents import validate_legacy_edit

                _check_patch_identity(current["object"], proposed)
                validate_legacy_edit(self.backend, object_type, current["object"], proposed,
                                     addressed="dashboard_patch" in change, revision=expected)
                item.update(
                    target={"object_type": object_type, "object_id": object_id},
                    desired=_recordable(patch, object_type),
                    expected_revision=actual_revision or None,
                    absent_paths=absent_paths,
                    changes=semantic_diff(_recordable(current["object"], object_type), _recordable(proposed, object_type)),
                    delivery_mode=delivery_mode,
                )
                if object_type == "html_page":
                    from datalens_dev_mcp.authoring.html_page import linked_ids

                    if (ids := linked_ids(current["object"])) is not None:
                        item["desired"].setdefault("allowedEntryIds", ids)
                if object_type == "dataset" and isinstance(proposed.get("dataset"), dict):
                    from datalens_dev_mcp.dataset.sources import join_intent

                    # Verify the join even when the caller only changed one source.
                    for key, value in join_intent(proposed["dataset"]).items():
                        item["desired"].setdefault("dataset", {}).setdefault(key, _recordable(value, object_type))
                    # A description-only edit still replaces every row policy. Verify the
                    # full rules without copying them into a compact receipt or its diff.
                    item["dataset_workbook_id"] = current["object"].get("workbook_id")
                    item["dataset_policy_digests"] = {
                        key: _digest(proposed["dataset"][key]) for key in ("rls", "rls2") if key in proposed["dataset"]
                    }
                if change.get("artifact_sha256"):
                    item["artifact_sha256"] = change["artifact_sha256"]
                if delivery_mode == "save" and _json_equal(current["object"], proposed):
                    identity = current.get("identity") or {}
                    branch = "unbranched" if object_type in {"connection", "workbook"} else "saved"
                    if any(identity.get(key) != value for key, value in {
                        "object_type": object_type, "object_id": object_id, "branch": branch
                    }.items()):
                        raise InputContractError("no-op requires the exact saved target identity and branch")
                    item.update(status="completed", code="no_change", write_returned=False,
                                observed_revision=actual_revision or None, readback=_recordable(current, object_type),
                                evidence="fresh_saved_read_no_write")
                    item.pop("error", None)
                    item.pop("next_action", None)
                    last_saved = self._save(record)
                    continue
                if object_type == "workbook":
                    # SDK update is a delta. Sending the full read can overwrite
                    # untouched values, in particular a null description.
                    proposed = {"name" if key == "title" else key: value for key, value in patch.items()
                                if value != current["object"].get(key)}
                self._begin(record, item)
                options = {"mode": "publish"} if delivery_mode == "publish" else {}
                if object_type == "connection":
                    options["expected_connection"] = current["object"]
                response = self.backend.update(object_type, object_id, proposed, **options)
                self._returned(record, item, response)
                self._verify_readback(item, branch="published" if delivery_mode == "publish" else "saved")
            except ReceiptPersistenceError:
                # Preserve the ACK/identity receipt; another save could mask it.
                raise
            except (DataLensApiError, ValueError, TypeError) as exc:
                self._failure(item, exc)
                if _defer_rate_limited(items, index, exc):
                    return self._save(record)
            last_saved = self._save(record)
        return last_saved or self._save(record)

    @_owned_mutation
    def publish_objects(self, targets: list[dict[str, Any]], *, operation_id: str | None = None) -> dict[str, Any]:
        if any(target.get("object_type") == "datalens_skill" for target in targets):
            raise InputContractError("DataLens skills have no published revision promotion API")
        if any("revision_id" in target or target.get("branch", "saved") != "saved" for target in targets):
            raise InputContractError("Publish selects the fresh saved revision; use expected_saved_revision, not revision_id or published branch")
        admitted, record = self._record("publish", {"targets": targets}, operation_id)
        if not admitted:
            return record
        items = self._items(record, targets, lambda t, i: f"{t.get('object_type')}:{t.get('object_id')}")
        last_saved = None
        for index, target in enumerate(targets):
            item = items[index]
            if item.get("status") in {"completed", "resolved", "uncertain", "blocked"}:
                continue
            object_type, object_id = str(target["object_type"]), str(target["object_id"])
            if object_type in {"dataset", "connection", "workbook"}:
                item.update(status="blocked", code="dataset_revision_promotion_unsupported" if object_type == "dataset"
                            else "object_has_no_publish_branch")
                if object_type == "dataset":
                    item["next_action"] = "Use dl_object_update delivery_mode=publish for explicit content publication as a new Dataset revision."
                last_saved = self._save(record)
                continue
            try:
                saved = self.reader.object_get(object_type, object_id, branch="saved")
                if not _usable_full_read(saved) and not (object_type == "html_page" and saved.get("metadata_verified")):
                    item.update(
                        status="blocked",
                        code="full_read_required",
                        next_action="Read a complete full saved target before publishing.",
                    )
                    last_saved = self._save(record)
                    continue
                observed = str(saved.get("identity", {}).get("revision_id") or "")
                expected = str(target.get("expected_saved_revision") or "")
                if not observed:
                    item.update(status="blocked", code="saved_revision_missing")
                    last_saved = self._save(record)
                    continue
                if expected and observed != expected:
                    item.update(
                        status="blocked",
                        code="revision_changed",
                        expected_revision=expected,
                        observed_revision=observed,
                    )
                    last_saved = self._save(record)
                    continue
                item.update(
                    target={"object_type": object_type, "object_id": object_id},
                    expected_revision=observed or None,
                    desired={} if object_type == "html_page" else _recordable(_publish_content(saved["object"])),
                )
                if object_type == "html_page":
                    from datalens_dev_mcp.authoring.html_page import linked_ids

                    if (ids := linked_ids(saved["object"])) is not None:
                        item["desired"]["allowedEntryIds"] = ids
                if object_type in _PROMOTABLE_VIEWS or object_type in {"html_page", "report"}:
                    item["required_published_revision"] = observed
                if object_type in _PROMOTABLE_VIEWS:
                    entry = saved["object"].get("entry", saved["object"])
                    if isinstance(entry, dict) and entry.get("publishedId") == observed:
                        published = self.reader.object_get(object_type, object_id, branch="published")
                        item.update(dispatch_state="not_dispatched", effect_outcome="not_applied", write_returned=False)
                        if _same_publication(object_type, object_id, observed, saved, published):
                            item.update(status="completed", code="no_change", observed_revision=observed,
                                        evidence="fresh_published_read_no_write",
                                        readback=_recordable(published, object_type))
                        else:
                            item.update(status="blocked", code="published_readback_mismatch",
                                        next_action="Read both full branches again and verify their identity and content.")
                        last_saved = self._save(record)
                        continue
                self._begin(record, item)
                response = self.backend.publish(object_type, object_id, saved)
                self._returned(record, item, response)
                self._verify_readback(item, branch="published")
            except ReceiptPersistenceError:
                # Preserve the ACK/identity receipt; another save could mask it.
                raise
            except (DataLensApiError, ValueError, TypeError) as exc:
                self._failure(item, exc)
                if _defer_rate_limited(items, index, exc):
                    return self._save(record)
            last_saved = self._save(record)
        return last_saved or self._save(record)

    def get_operation(self, operation_id: str) -> dict[str, Any]:
        value = self.store.get(operation_id)
        if value is None:
            return {"ok": False, "status": "not_found", "operation_id": operation_id}
        if value.get("provider_scope") and value["provider_scope"] != self.provider_scope:
            raise DataLensSafetyError("Operation belongs to a different provider scope")
        return normalize_operation(value)

    def reconcile(self, operation_id: str, *, investigate_create: bool = False) -> dict[str, Any]:
        with self.store.mutation_lease(operation_id) as acquired:
            if not acquired:
                record = self.store.get(operation_id) or {"ok": False, "status": "pending", "operation_id": operation_id}
                if record.get("provider_scope") and record["provider_scope"] != self.provider_scope:
                    raise DataLensSafetyError("Operation belongs to a different provider scope")
                return {**normalize_operation(record), "owner_active": True, "write_replayed": False}
            return self._reconcile(operation_id, investigate_create=investigate_create)

    def _reconcile(self, operation_id: str, *, investigate_create: bool = False) -> dict[str, Any]:
        record = self.store.get(operation_id)
        if record is None:
            return {"ok": False, "status": "not_found", "operation_id": operation_id, "write_replayed": False}
        if record.get("provider_scope") and record["provider_scope"] != self.provider_scope:
            raise DataLensSafetyError("Operation belongs to a different provider scope; use its original configuration")
        if record.get("sender_contract") == "leased_v1":
            recovered = False
            for item in record.get("results", []):
                if item.get("status") == "pending":
                    item.update(status="failed", dispatch_state="not_dispatched", effect_outcome="not_applied",
                                code="interrupted_before_dispatch")
                    recovered = True
            if record.get("status") == "pending" and not record.get("results"):
                record.update(status="failed", ok=False, dispatch_state="not_dispatched", effect_outcome="not_applied",
                              next_action="Resume the original request through its mutation tool with this operation_id.")
                self.store.put(record)
            elif recovered:
                self._save(record)
        reverified = False
        recheck_errors = {}
        if (record.get("effect") == "create" and record.get("semantic_contract") == "typed_v2"
                and record.get("provider_scope") == self.provider_scope and self.provider_scope
                and record.get("request_digest") and not record.get("detail_pruned")):
            for index, item in enumerate(record.get("results", [])):
                if item.get("status") == "resolved":
                    try:
                        if self._reverify_dataset_create(item):
                            reverified = True
                    except DataLensApiError as exc:
                        # Report this attempt without replacing the historical evidence.
                        recheck_errors[index] = {"code": error_response(exc)["code"]}
                    except (ValueError, TypeError, KeyError, IndexError, AttributeError):
                        recheck_errors[index] = {"code": "retained_contract_unverified"}
        if reverified:
            # Recompute from all remaining unverified items and Dataset validation.
            record.pop("task_complete", None)
        save = reverified or any(item.get("status") == "uncertain" for item in record.get("results", []))
        for item in record.get("results", []):
            if item.get("status") != "uncertain":
                continue
            if "connection_operation" in item:
                # A metadata read alone does not prove provisioning completed.
                item["code"] = "connection_operation_incomplete"
                continue
            target = item.get("target") or {}
            object_type, object_id = str(target.get("object_type") or ""), str(target.get("object_id") or "")
            if not object_type or not object_id:
                item["code"] = "identity_lookup_unavailable"
                if record.get("effect") == "create" and (investigate_create or item.get("create_recovery")):
                    self._investigate_create(item)
                    if item.get("target"):
                        # Persist the recovered identity before any further read.
                        self._save(record)
                        try:
                            self._verify_readback(item, branch="saved")
                            if item["status"] == "completed":
                                item["code"] = "reconciled_applied"
                        except (DataLensApiError, ValueError, TypeError) as exc:
                            item.update(code="readback_unavailable", error=safe_error_text(exc))
                continue
            if not record.get("provider_scope") and "legacy_scope_evidence" not in item:
                retained = item.get("readback", {}).get("object", {})
                retained = retained.get("entry", retained)
                item["legacy_scope_evidence"] = {key: retained.get(key) for key in
                                                 ("tenantId", "workbookId", "entryId")}
            previous = deepcopy(item)
            previous.pop("history", None)
            item.setdefault("history", []).append(previous)
            if item.get("write_returned"):
                # The legacy owner persisted this flag only after backend return.
                # This ACK establishes effect, never historical content correctness.
                item["effect_outcome"] = "applied"
                item["effect_evidence"] = "retained_provider_ack"
            branch = "published" if record.get("effect") == "publish" or item.get("delivery_mode") == "publish" else "saved"
            try:
                self._verify_readback(item, branch=branch)
                if record.get("semantic_contract") != "typed_v2":
                    # Older receipts erased arbitrary credential-like business keys.
                    # Current subset equality cannot reconstruct that lost intent.
                    item.update(status="uncertain", write_verified=False,
                                verification_status="historical_content_unverified")
                current = item.get("readback") or {}
                scope_verified = bool(record.get("provider_scope") == self.provider_scope and self.provider_scope)
                if not record.get("provider_scope"):
                    old_entry = item["legacy_scope_evidence"]
                    new_entry = current.get("object", {})
                    new_entry = new_entry.get("entry", new_entry)
                    scope_verified = all(old_entry.get(key) and old_entry[key] == new_entry.get(key)
                                         for key in ("tenantId", "workbookId", "entryId"))
                if item["status"] == "completed":
                    item["code"] = "reconciled_applied"
                elif ((record.get("effect") in {"update", "publish"}
                       or (record.get("effect") == "create" and object_type == "dataset"))
                      and item.get("write_returned")
                      and item.get("readback_identity_verified") and scope_verified
                      and current.get("identity", {}).get("revision_id")):
                    item.update(status="resolved", code="applied_history_unverified", write_verified=False,
                                verification_status="historical_content_unverified",
                                continuation_requires_fresh_cas=True,
                                next_action="Read the current full target and prepare an intentional narrow change with "
                                            "its expected revision and a new operation_id; never replay this write.")
                    item["reconciled_provider_scope"] = self.provider_scope
                    item["evidence"] = "retained_provider_ack_and_current_target_read"
            except (DataLensApiError, ValueError, TypeError) as exc:
                item.update(status="uncertain", code="readback_unavailable", error=safe_error_text(exc),
                            verification_status="unavailable")
        result = self._save(record) if save else normalize_operation(record)
        for index, issue in recheck_errors.items():
            result["results"][index]["reconciliation_error"] = issue
        result["write_replayed"] = False
        return result

    def _reverify_dataset_create(self, item: dict) -> bool:
        """Recheck only a retained, acknowledged Dataset with a proven historical mismatch."""
        from datalens_dev_mcp.api.discovery import verified_enterprise_v3
        from datalens_dev_mcp.dataset.observed import (
            align_reference_order,
            check_retained_access,
            confirm_access_recheck,
            retained_dataset_target,
        )

        if (item.get("code") != "applied_history_unverified" or item.get("write_returned") is not True
                or item.get("write_verified") is not False or item.get("effect_outcome") != "applied"
                or item.get("continuation_requires_fresh_cas") is not True
                or item.get("reconciled_provider_scope") != self.provider_scope
                or item.get("response_revision_role") != "result" or not item.get("history")
                or item.get("dispatch_state") != "dispatched" or item.get("readback_identity_verified") is not True
                or item.get("readback_diff_complete") is not True or not item.get("readback_diff")
                or item.get("target", {}).get("object_type") != "dataset"):
            return False
        previous = item["history"][-1]
        if not all(_json_equal(item[key], previous[key]) for key in (
                "target", "intent", "desired", "returned_revision", "observed_revision")):
            return False
        target = item["target"]
        revision = item["returned_revision"]
        book = item["intent"]["destination"]["workbook_id"]
        identity = {**target, "branch": "saved", "revision_id": revision}
        read = item["readback"]
        if (not revision or revision != item["observed_revision"] or revision != item["response_revision"]
                or not _usable_full_read(read) or read["identity"] != identity or not book
                or item["intent"]["object_type"] != "dataset" or item["intent"]["name"] != item["desired"]["name"]
                or not all(item["desired"]["dataset"].get(k) for k in ("sources", "source_avatars", "result_schema"))):
            return False
        caps = getattr(self.backend, "capabilities", None)
        if not caps or caps.config.installation != "enterprise" or caps.config.api_version != "3":
            return False
        caps.require("getDataset")
        if not verified_enterprise_v3(caps):
            return False
        old = read["object"]
        caps.registry.validate("createDataset", {**item["desired"], "workbook_id": book})
        caps.registry.validate_response("getDataset", old, request={"datasetId": target["object_id"]})
        references = item["readback_diff"][0]["path"].startswith("/dataset/result_schema_aux/")
        if references:
            old = _retained_reference_order(item, previous, caps.registry)
            if old is None:
                return False
        else:
            check_retained_access(old, target["object_id"], book, revision, item["readback_diff"], caps.registry)
        candidate = {k: deepcopy(v) for k, v in item.items() if k != "history"}
        with retained_dataset_target(target["object_id"], book, revision):
            self._verify_readback(candidate, branch="saved")
        if (candidate.get("write_verified") is not True or candidate["observed_revision"] != revision
                or candidate["readback_diff"] or candidate["dataset_validation"]["status"] == "invalid"):
            return False
        # The ordinary readback checks all authored fields. Also require the
        # retained full provider state, including non-authored fields and RLS.
        fresh = candidate["readback"]["object"]
        if references:
            fresh = deepcopy(fresh)
            align_reference_order(fresh, item["desired"])
        confirm_access_recheck(old, fresh)
        history = item.pop("history")
        history.append(dict(item))
        candidate.update(history=history, code="reconciled_applied")
        candidate.pop("continuation_requires_fresh_cas")
        item.clear()
        item.update(candidate)
        return True

    def _investigate_create(self, item: dict[str, Any]) -> None:
        """Read bounded candidates; only a persisted per-create marker can attribute."""
        intent = item.get("intent") or {}
        workbook = intent.get("destination", {}).get("workbook_id")
        recovery = item.get("create_recovery") or {}
        marker = recovery.get("marker")
        desired_entry = (item.get("desired") or {}).get("entry") or {}
        desired_meta = desired_entry.get("meta") or {}
        marked = (intent.get("object_type") == "dashboard" and recovery.get("kind") == "dashboard_meta_v1"
                  and recovery.get("workbook_id") == workbook and isinstance(marker, str) and len(marker) == 32
                  and all(c in "0123456789abcdef" for c in marker)
                  and isinstance(desired_entry.get("data"), dict) and isinstance(desired_meta, dict)
                  and desired_meta.get("datalens_dev_mcp_create_id") == marker)
        limit = 50 if marked else 10
        binding = [workbook, intent.get("object_type"), marker]
        progress = item.get("investigation_progress") or {}
        if progress.get("binding") != binding or progress.get("completed"):
            progress = {"binding": binding, "candidates": {}, "checked": {}, "inventory_complete": False}
        item["investigation_progress"] = progress
        evidence: dict[str, Any] = {
            "observed_at": datetime.now(UTC).isoformat(), "workbook_id": workbook,
            "method": "getWorkbookEntries_then_exact_saved_read", "attribution": "unavailable",
            "effect_outcome": "unknown", "candidate_count": 0, "inventory_complete": False,
            "coverage": f"At most 10 new inventory pages and {limit} pending candidate reads per call; not an atomic snapshot",
            "limitation": ("Marker lookup requires complete inventory and every candidate read; copies are ambiguous"
                           if marked else "Legacy request has no persisted correlation marker; names cannot prove ownership"),
            "candidates": [], "provider_writes": 0,
        }
        matches = []
        reads_complete = True
        if not workbook or not callable(getattr(self.reader, "workbook_entries", None)):
            evidence["code"] = "inventory_unavailable"
        else:
            try:
                if not progress["inventory_complete"]:
                    options = {"continuation": progress["continuation"]} if progress.get("continuation") else {}
                    inventory = self.reader.workbook_entries(workbook, page_size=100, max_pages=10, **options)
                    progress.update(inventory_complete=inventory.get("complete") is True and inventory.get("ok") is True,
                                    continuation=inventory.get("continuation"))
                    progress["page_count"] = progress.get("page_count", 0) + inventory.get("page_count", 0)
                else:
                    inventory = {"objects": []}
                evidence.update(inventory_complete=progress["inventory_complete"], page_count=progress.get("page_count"))
                candidates = [entry for entry in inventory.get("objects", [])
                              if entry.get("object_type") == intent.get("object_type")
                              and (marked or str(entry.get("name", "")).rsplit("/", 1)[-1] == intent.get("name"))]
                progress["candidates"].update({entry["id"]: entry for entry in candidates})
                candidates = list(progress["candidates"].values())
                pending = [candidate for candidate in candidates
                           if not progress["checked"].get(candidate["id"], {}).get("identity_verified")]
                evidence.update(candidate_count=len(candidates), candidates_truncated=len(pending) > limit)
                for candidate in pending[:limit]:
                    row = {"object_id": candidate["id"], "match": "none" if marked else "name_only", "attributed": False}
                    try:
                        current = self.reader.object_get(candidate["object_type"], candidate["id"], branch="saved")
                        entry = current.get("object", {}).get("entry", current.get("object", {}))
                        identity = current.get("identity") or {}
                        valid = (_usable_full_read(current) and identity.get("object_id") == candidate["id"]
                                 and identity.get("object_type") == intent.get("object_type")
                                 and identity.get("branch") == "saved" and bool(identity.get("revision_id"))
                                 and entry.get("workbookId") == workbook)
                        row.update(revision_id=identity.get("revision_id"), workbook_matches=entry.get("workbookId") == workbook,
                                   identity_verified=bool(valid))
                        if not valid:
                            reads_complete = False
                        meta = entry.get("meta")
                        if marked and isinstance(meta, dict) and meta.get("datalens_dev_mcp_create_id") == marker:
                            row["match"] = "persisted_create_marker"
                            if valid:
                                row["marker_verified"] = True
                    except (DataLensApiError, ValueError, TypeError) as exc:
                        reads_complete = False
                        row["read_error"] = error_response(exc)["code"]
                    progress["checked"][candidate["id"]] = row
                evidence["candidates"] = list(progress["checked"].values())
                remaining = [candidate["id"] for candidate in candidates
                             if not progress["checked"].get(candidate["id"], {}).get("identity_verified")]
                matches = [row["object_id"] for row in evidence["candidates"] if row.get("marker_verified")]
                evidence["candidate_reads_complete"] = reads_complete and not remaining
                progress["completed"] = evidence["inventory_complete"] and evidence["candidate_reads_complete"]
                evidence.update(completed=progress["completed"], remaining_candidates=len(remaining),
                                inventory_remaining=not evidence["inventory_complete"])
                if marked and evidence["inventory_complete"] and evidence["candidate_reads_complete"] and len(matches) == 1:
                    previous = deepcopy(item)
                    previous.pop("history", None)
                    previous.pop("investigation_history", None)
                    item.setdefault("history", []).append(previous)
                    item["target"] = {"object_type": "dashboard", "object_id": matches[0]}
                    item["effect_outcome"] = "applied"
                    item["effect_evidence"] = "persisted_create_marker_and_full_readback"
                    evidence.update(attribution="persisted_create_marker", effect_outcome="applied")
                    for row in evidence["candidates"]:
                        row["attributed"] = row["object_id"] == matches[0]
                elif marked:
                    evidence["code"] = ("ambiguous_create_marker" if len(matches) > 1 else
                                        "create_marker_not_observed" if not matches else "incomplete_candidate_evidence")
            except (DataLensApiError, ValueError, TypeError) as exc:
                evidence["read_error"] = error_response(exc)["code"]
        evidence["presence"] = ("attributed" if evidence["attribution"] != "unavailable" else
                                "candidates_observed" if evidence["candidate_count"] else "not_observed")
        if not item.get("target"):
            evidence["next_action"] = (
                "Read-only reconciliation may be repeated after new evidence or restored visibility; never repeat create. "
                "For an old unmarked request, obtain provider request/trace correlation; current absence does not "
                "establish its historical transaction outcome."
            )
        item.setdefault("investigation_history", []).append(evidence)
        item["investigation"] = evidence

    def _begin(self, record: dict[str, Any], item: dict[str, Any]) -> None:
        # Persist before crossing the network boundary. A killed process cannot
        # subsequently mistake an in-flight mutation for an unattempted one.
        item.update(
            status="uncertain",
            code="write_outcome_unknown",
            write_returned=False,
            dispatch_state="dispatch_pending",
            effect_outcome="unknown",
            next_action="Inspect this operation_id and reconcile exact target readback; do not replay the write.",
        )
        item.pop("error", None)
        for field in ERROR_DIAGNOSTIC_FIELDS:
            item.pop(field, None)
        self._save(record)

    def _returned(self, record: dict[str, Any], item: dict[str, Any], response: dict[str, Any]) -> None:
        from datalens_dev_mcp.api.errors import safe_diagnostic_id

        if item.get("target", {}).get("object_type") == "html_page":
            for code in response.get("provider_warnings", ()) or ():
                value = safe_diagnostic_id(code) or "html_page_warning"
                item.setdefault("warnings", []).append({"code": "html_provider_warning", "path": "content",
                                                        "message": value})
        item.update(write_returned=True, code="readback_pending", dispatch_state="dispatched", effect_outcome="applied")
        value = response.get("object") or {}
        entry = value.get("entry") if isinstance(value.get("entry"), dict) else value
        revision = entry.get("revId") or entry.get("rev_id")
        precondition = revision is not None and revision == item.get("expected_revision")
        item["returned_revision"] = None if precondition else revision
        item["response_revision"] = revision
        item["response_revision_role"] = "precondition" if precondition else "result" if revision else "not_returned"
        item["verification_status"] = "pending"
        if item.get("target", {}).get("object_type") == "workbook" and isinstance(value.get("operation"), dict):
            item["workbook_operation"] = {"id": safe_diagnostic_id(value["operation"].get("id")),
                                          "done": value["operation"].get("done") is True}
        if item.get("target", {}).get("object_type") == "connection" and value.get("operation") is not None:
            item["connection_operation"] = _recordable(value["operation"], "connection")
        self._save(record)

    def _verify_readback(self, item: dict[str, Any], *, branch: str) -> None:
        target = item["target"]
        readback = self.reader.object_get(target["object_type"], target["object_id"], branch=branch)
        item["readback"] = _recordable(readback, target["object_type"])
        item.pop("error", None)
        for field in ERROR_DIAGNOSTIC_FIELDS:
            item.pop(field, None)
        identity = readback.get("identity") or {}
        allowed_branch = "unbranched" if target["object_type"] in {"connection", "workbook"} else branch
        correct_identity = (
            identity.get("object_id") == target["object_id"]
            and identity.get("object_type") == target["object_type"]
            and identity.get("branch") == allowed_branch
        )
        payload = readback.get("object") or {}
        if target["object_type"] == "dataset" and isinstance(payload.get("dataset"), dict):
            from datalens_dev_mcp.dataset.contracts import dataset_validation_summary

            item["dataset_validation"] = dataset_validation_summary(payload["dataset"])
        payload_id, _ = object_identity(payload)
        correct_identity = correct_identity and (not payload_id or payload_id == target["object_id"])
        if target["object_type"] == "dataset":
            destination = item.get("intent", {}).get("destination", {})
            if "dataset_workbook_id" in item or "workbook_id" in destination:
                parent = item.get("dataset_workbook_id", destination.get("workbook_id"))
                correct_identity = correct_identity and payload.get("workbook_id") == parent
        desired = item.get("desired") or {}
        actual_intent = _readback_intent(target["object_type"], _recordable(payload, target["object_type"]))
        desired_intent = _readback_intent(target["object_type"], desired)
        normalizations = _dashboard_normalizations(desired) if target["object_type"] == "dashboard" else []
        if target["object_type"] == "dataset":
            from datalens_dev_mcp.api.discovery import verified_enterprise_v3
            from datalens_dev_mcp.dataset.observed import align_reference_order, reference_result

            caps = getattr(self.backend, "capabilities", None)
            _compare_dataset_policies(actual_intent, desired_intent, item.get("dataset_policy_digests", {}),
                                      omit_empty=bool(caps and caps.registry.omits_legacy_dataset_rls))
            if (isinstance(desired_intent.get("dataset"), dict) and "result_schema_aux" in desired_intent["dataset"]
                    and verified_enterprise_v3(caps) and caps.state("getDataset") == "available"
                    and item.get("write_returned") is True and item.get("response_revision_role") == "result"
                    and item.get("response_revision") == item.get("returned_revision") == identity.get("revision_id")
                    and correct_identity and _usable_full_read(readback)
                    and item.get("dataset_validation", {}).get("status") != "invalid"
                    and reference_result(payload, target["object_id"], item.get("response_revision"), branch, caps.registry)):
                normalizations = align_reference_order(actual_intent, desired_intent)
        metric_differences = []
        if target["object_type"] == "wizard_chart" and item.get("write_returned"):
            imported = _wizard_workbook_import(desired_intent, item.get("intent") or {}, target["object_id"])
            if imported is not None:
                desired_intent = imported
                actual_intent = actual_intent.get("entry", actual_intent)
            caps = getattr(self.backend, "capabilities", None)
            if (caps and caps.config.installation == "enterprise" and caps.config.api_version == "3"
                    and caps.state("getWizardChart") == "available"):
                from datalens_dev_mcp.wizard.native import compare_metric_default

                normalizations, metric_differences = compare_metric_default(actual_intent, desired_intent, caps.registry)
        inline_created = False
        if target["object_type"] == "html_page":
            from datalens_dev_mcp.authoring.html_page import linked_ids
            from datalens_dev_mcp.maintenance import html_semantic_content

            if "allowedEntryIds" in desired_intent:
                actual_intent["allowedEntryIds"] = linked_ids(payload)
            authored = desired_intent.get("content")
            # v2 has no preview URL. An installation may echo the exact original
            # content under versioned data. Only a byte-identical newly authored
            # document confirms that creation. Metadata stays ineligible for edit.
            if (getattr(getattr(self.backend, "config", None), "api_version", None) == "2"
                    and item.get("intent") and item.get("returned_revision") == identity.get("revision_id")
                    and identity.get("revision_id") and payload.get("savedId") == payload.get("revId") == identity["revision_id"]
                    and readback.get("metadata_verified") and isinstance(authored, str) and authored
                    and isinstance(payload.get("data"), dict) and payload["data"].get("content") == authored):
                inline_created = True
                actual_intent["content"] = authored
            if isinstance(authored, str) and isinstance(actual_intent.get("content"), str):
                expected_tokens = html_semantic_content(authored)
                skip_csp = expected_tokens == html_semantic_content(authored, ignore_injected_csp=True)
                desired_intent["content"] = expected_tokens
                actual_intent["content"] = html_semantic_content(
                    actual_intent["content"], ignore_injected_csp=skip_csp, ignore_provider_policy=True)
            item["content_status"] = "matching_created_bytes" if inline_created else readback.get("content_status", "unavailable")
        metadata_publish = target["object_type"] == "html_page" and bool(item.get("required_published_revision"))
        complete = _usable_full_read(readback) or inline_created or (metadata_publish and readback.get("metadata_verified") is True)
        content_matches = not metric_differences and _readback_contains(actual_intent, desired_intent)
        differences = metric_differences + _readback_diff(_recordable(actual_intent), desired_intent)
        if content_matches and item.get("exact_wizard_sources"):
            # Subset matching alone would accept a reintroduced parameter when
            # the original chart omitted updates, or an extra field setting.
            expected_sources = desired_intent.get("data", {}).get("sources")
            actual_sources = actual_intent.get("data", {}).get("sources")
            if not isinstance(expected_sources, dict) or not _json_equal(actual_sources, expected_sources):
                content_matches = False
                path = "/data/sources"
                if isinstance(expected_sources, dict) and isinstance(actual_sources, dict):
                    for key in ("updates", "filters"):
                        if key in actual_sources and (key not in expected_sources
                                                      or not _json_equal(actual_sources[key], expected_sources[key])):
                            path += "/" + key
                            break
                differences.append({"path": path, "classification": "content_mismatch",
                                    "expected": "original_bindings", "observed": "unexpected_source_fields"})
        item["readback_diff"] = _compact_readback_diff(differences)
        item["readback_diff_complete"] = len(differences) <= 20
        item["normalizations"] = normalizations
        item["readback_identity_verified"] = complete and correct_identity
        item["observed_revision"] = identity.get("revision_id")
        content_matches = content_matches and all(_path_absent(payload, path) for path in item.get("absent_paths", []))
        if item.get("exact_dashboard_tabs"):
            expected_entry = desired_intent.get("entry", desired_intent)
            actual_entry = actual_intent.get("entry", actual_intent)
            actual_data = actual_entry.get("data") if isinstance(actual_entry, dict) else None
            content_matches = content_matches and isinstance(actual_data, dict) and _json_equal(
                actual_data.get("tabs"), expected_entry["data"]["tabs"]
            )
        returned_revision = item.get("returned_revision")
        # Some official SDK update builders return their pre-write target
        # snapshot even though the provider has already advanced the object.
        # That revision is evidence about the input precondition, not the
        # resulting revision. A different third revision still remains
        # ambiguous and must not be accepted or replayed.
        revision_matches = not returned_revision or returned_revision in {
            identity.get("revision_id"),
            item.get("expected_revision"),
        }
        if target["object_type"] == "dataset" and item.get("delivery_mode") == "publish":
            # This adapter receives the actual update response, not an SDK input handle.
            revision_matches = bool(returned_revision and returned_revision == identity.get("revision_id")
                                    and returned_revision != item.get("expected_revision"))
        required_revision = item.get("required_published_revision")
        if required_revision and identity.get("revision_id") != required_revision:
            revision_matches = False
        if metadata_publish and payload.get("publishedId") != required_revision:
            revision_matches = False
        item["verification_checks"] = {"full_read": _usable_full_read(readback), "identity": correct_identity,
                                       "content": content_matches, "revision": revision_matches}
        if target["object_type"] == "workbook":
            waiting = item.get("workbook_operation", {}).get("done") is False
            if payload.get("status", None if waiting else "active") != "active":
                item.update(status="uncertain", code="workbook_operation_incomplete", write_verified=False,
                            verification_status="inconclusive",
                            next_action="Wait for active workbook status and reconcile. Do not repeat the write.")
                return
        if complete and correct_identity and content_matches and revision_matches:
            item.update(status="completed", code="readback_verified", observed_revision=identity.get("revision_id"))
            item["evidence"] = "published_revision_pointer" if metadata_publish else f"{allowed_branch}_readback"
            if inline_created:
                item["evidence"] = "saved_revision_and_matching_content"
            item["write_verified"] = True
            item["verification_status"] = "verified"
            item["readback_diff"] = []
            item["effect_outcome"] = "applied"
            item.pop("error", None)
            item.pop("next_action", None)
            for field in ERROR_DIAGNOSTIC_FIELDS:
                item.pop(field, None)
        else:
            # An old or different snapshot cannot prove rejection: the write
            # may still be in flight, or a later edit may have superseded it.
            item.update(
                status="uncertain",
                code="readback_mismatch",
                verification_status="mismatch",
                next_action="Reconcile exact target identity, branch and business content; do not replay the write.",
            )

    @staticmethod
    def _failure(item: dict[str, Any], exc: Exception) -> None:
        effect_possible = item.get("status") == "uncertain" or bool(item.get("write_returned"))
        # A rejection during readback cannot undo an already returned write.
        detail = error_response(exc, effect_possible=effect_possible)
        if not effect_possible:
            detail.update(dispatch_state="not_dispatched", effect_outcome="not_applied")
        uncertain = bool(item.get("write_returned")) or detail["code"] == "write_outcome_unknown"
        if uncertain:
            unknown = error_response(UncertainWriteError(detail["error"]))
            detail.update({key: unknown[key] for key in
                           ("code", "next_action", "dispatch_state", "effect_outcome")})
        item.update({key: detail[key] for key in (*ERROR_DIAGNOSTIC_FIELDS, "dispatch_state", "effect_outcome")
                     if key in detail})
        if item.get("write_returned"):
            item["effect_outcome"] = "applied"
            item["verification_status"] = "unavailable"
        item.update(
            status="uncertain" if uncertain else "failed",
            error=detail["error"],
            code=detail["code"],
            next_action=detail["next_action"],
        )

    def _record(self, effect: str, request: dict[str, Any], operation_id: str | None) -> tuple[bool, dict[str, Any]]:
        oid = operation_id or str(uuid4())
        try:
            digest = _digest(request)
        except (ValueError, TypeError) as exc:
            raise InputContractError(safe_error_text(exc)) from exc
        try:
            return self.store.claim(
                {
                    "ok": False,
                    "operation_id": oid,
                    "effect": effect,
                    "request_digest": digest,
                    "provider_scope": self.provider_scope,
                    **({"create_targets": [OperationStore.create_target(draft, request["destination"])
                                           for draft in request["drafts"]]} if effect == "create" else {}),
                    "cas_targets": sorted({str(item["object_id"]) for item in
                                           request.get("changes", request.get("targets", []))
                                           if item.get("object_id") and
                                           (item.get("expected_revision") or item.get("expected_saved_revision"))}),
                    "write_targets": sorted({str(item["object_id"]) for item in
                                             request.get("changes", request.get("targets", []))
                                             if item.get("object_id")}),
                    "status": "pending",
                    "sender_contract": "leased_v1",
                    "semantic_contract": "typed_v2",
                    "next_action": "Inspect the existing receipt; an active or interrupted claim must not be replayed.",
                    "results": [],
                }
            )
        except OSError as exc:
            # Admission has not returned; this invocation cannot have reached
            # backend dispatch. Do not reinterpret any older stored receipt.
            raise DataLensApiError(
                "Cannot persist operation admission; no provider write was dispatched by this invocation",
                dispatch_state="not_dispatched", stage="receipt_admission",
            ) from exc

    @staticmethod
    def _items(record: dict[str, Any], values: list[dict[str, Any]], key_fn: Any) -> list[dict[str, Any]]:
        if not record["results"]:
            record["results"] = [
                {"key": key_fn(value, index), "status": "pending"} for index, value in enumerate(values)
            ]
        if len(record["results"]) != len(values):
            raise ValueError("operation item count changed")
        for item in record["results"]:
            if item.get("status") == "pending" and item.get("code"):
                # A fresh attempt must not inherit a previous HTTP response.
                for key in (*ERROR_DIAGNOSTIC_FIELDS, "error", "code", "next_action", "dispatch_state", "effect_outcome"):
                    item.pop(key, None)
        return record["results"]

    def _save(self, record: dict[str, Any]) -> dict[str, Any]:
        warnings = unique([w for item in record.get("results", []) for w in item.get("warnings", [])])
        if warnings:
            record["warnings"] = warnings
        statuses = [str(item.get("status") or "pending") for item in record.get("results", [])]
        if any(value == "uncertain" for value in statuses):
            status = "uncertain"
        elif any(value == "blocked" for value in statuses):
            status = "blocked"
        elif any(value == "failed" for value in statuses):
            status = "partial" if any(value in {"completed", "resolved"} for value in statuses) else "failed"
        elif statuses and "resolved" in statuses and all(value in {"completed", "resolved"} for value in statuses):
            status = "resolved"
        elif statuses and all(value == "completed" for value in statuses):
            status = "completed"
        else:
            status = "pending"
        record["status"] = status
        record["ok"] = status == "completed"
        normalized = normalize_operation(record)
        for key in ("status", "ok", "next_action", "task_complete"):
            if key in normalized:
                record[key] = normalized[key]
        if record["status"] == "completed" and record["ok"]:
            record.pop("next_action", None)
        try:
            return self.store.put(record)
        except OSError as exc:
            if any(
                item.get("status") == "uncertain" or item.get("write_returned") for item in record.get("results", [])
            ):
                raise ReceiptPersistenceError(deepcopy(record)) from exc
            raise


def _create_intent(draft: dict[str, Any], destination: dict[str, Any]) -> dict[str, Any]:
    # Keep private source in the existing receipt only; compact identity and a
    # digest survive lost create IDs without pretending to be provider idempotency.
    result = {key: draft[key] for key in ("object_type", "name", "client_ref", "variant")
              if isinstance(draft.get(key), str)}
    result["destination"] = {key: destination[key] for key in ("workbook_id", "collection_id", "path") if key in destination}
    result["content_sha256"] = _digest(draft)
    result["content_fields"] = sorted(_recordable(draft))
    for kind in ("dataset", "wizard"):
        specification = draft.get(kind)
        if isinstance(specification, dict):
            result["bindings"] = {key: specification[key] for key in ("connection_id", "dataset_id")
                                  if isinstance(specification.get(key), str)}
    return result


def _create_desired(draft: dict[str, Any]) -> dict[str, Any]:
    snapshot = draft.get("snapshot") or draft.get("draft")
    if isinstance(snapshot, dict) and snapshot:
        return _recordable(snapshot, draft.get("object_type"))
    desired = {"name": draft["name"]} if draft.get("name") else {}
    if draft.get("object_type") == "html_page" and "content" in draft:
        desired["content"] = draft["content"]
    tabs = draft.get("tabs")
    if isinstance(tabs, dict):
        desired["data"] = {_EDITOR_ARTIFACT_TABS[key]: value for key, value in tabs.items() if key in _EDITOR_ARTIFACT_TABS}
    return _recordable(desired)


def _compact_diff(changes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    def compact(value: Any) -> Any:
        encoded = json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")
        if len(encoded) <= 300:
            return deepcopy(value)
        return {"value_omitted": True, "json_bytes": len(encoded), "sha256": hashlib.sha256(encoded).hexdigest()}
    return [{"path": row["path"], "before": compact(row["before"]), "after": compact(row["after"])}
            for row in changes[:50]]


def _remove_dashboard_params(proposed: dict[str, Any], change: dict[str, Any]) -> list[list[str]]:
    names = change.get("remove_global_params")
    if names is None:
        return []
    if (change.get("object_type") != "dashboard" or not change.get("expected_revision")
            or not isinstance(names, list) or not names
            or any(not isinstance(name, str) or not name for name in names)):
        raise InputContractError("remove_global_params requires a dashboard, named keys and fresh expected_revision")
    entry = proposed.get("entry", proposed)
    if not isinstance(entry, dict) or not isinstance(entry.get("data"), dict):
        raise InputContractError("Dashboard data container is unavailable")
    settings = entry["data"].get("settings")
    params = settings.get("globalParams") if isinstance(settings, dict) else None
    if not isinstance(params, dict):
        raise InputContractError("Dashboard settings.globalParams must be an object")
    prefix = ["entry"] if "entry" in proposed else []
    for name in names:
        params.pop(name, None)
    return [prefix + ["data", "settings", "globalParams", name] for name in names]


def _path_absent(payload: dict[str, Any], path: list[str]) -> bool:
    value = payload
    for key in path[:-1]:
        if not isinstance(value, dict) or key not in value:
            return False
        value = value[key]
    return isinstance(value, dict) and path[-1] not in value


def _resolve_update_change(change: dict[str, Any], *, scope: str | None = None) -> dict[str, Any]:
    if change.get("object_type") == "datalens_skill":
        raise InputContractError("DataLens skills support retrieval and scoped cleanup only")
    if "restore" in change:
        from datalens_dev_mcp.objects.backup import restore_patch

        if set(change) != {"restore", "object_id", "object_type", "expected_revision"} or not change["expected_revision"]:
            raise InputContractError("Restore requires an exact target and current expected_revision")
        change = {**change, "patch": restore_patch(change, scope)}
        del change["restore"]
    if "dashboard_patch" in change or "report_patch" in change:
        from jsonschema import Draft202012Validator

        from datalens_dev_mcp.schemas.tool_inputs import CHANGE

        invalid = next(Draft202012Validator(CHANGE).iter_errors(change), None)
        if invalid is not None:
            path = "/".join(str(part) for part in invalid.path) or "change"
            raise InputContractError(f"Invalid addressed patch at {path} ({invalid.validator}); use dl_object_update schema")
    patch = change.get("patch")
    if isinstance(patch, dict) and (patch.get("full_state") is False or patch.get("read_view", "full") != "full"):
        raise InputContractError(
            "replacement requires fresh full state; summary/projection envelopes are not write payloads"
        )
    if "artifact_path" not in change:
        if "artifact_sha256" in change:
            raise InputContractError("artifact_sha256 requires artifact_path")
        return deepcopy(change)
    allowed = {"artifact_path", "artifact_sha256", "object_type", "object_id", "expected_revision"}
    if set(change) - allowed:
        raise InputContractError(
            "artifact updates allow only artifact_path, artifact_sha256, object_type, object_id and expected_revision"
        )
    object_type, object_id = change.get("object_type"), change.get("object_id")
    if not isinstance(object_type, str) or not object_type or not isinstance(object_id, str) or not object_id:
        raise InputContractError("artifact update requires nonempty object_type and object_id")
    draft = resolve_artifact({key: change[key] for key in ("artifact_path", "artifact_sha256") if key in change})
    if object_type not in EDITOR_TYPES or draft.get("object_type") not in EDITOR_TYPES:
        raise InputContractError("changes/artifact_path requires an Editor artifact and target")
    custom = not draft.get("recipe_id")
    if custom:
        from datalens_dev_mcp.editor.validation import validate_editor_contract

        if set(draft) - {"object_type", "object_id", "expected_revision", "variant", "tabs", "name"}:
            raise InputContractError("custom Editor update artifact allows only target identity/revision, variant, tabs and optional name")
        if (not change.get("artifact_sha256") or not change.get("expected_revision")
                or draft.get("object_id") != object_id or draft.get("expected_revision") != change["expected_revision"]
                or draft.get("object_type") != object_type):
            raise InputContractError("custom Editor artifact requires reviewed artifact_sha256 and matching "
                                     "object_type, object_id, expected_revision in the artifact and change")
        errors = validate_editor_contract({**draft, "validation_scope": "supplied_tabs"})["issues"]
    else:
        from datalens_dev_mcp.authoring.validation import _validate_supported_draft

        errors, _ = _validate_supported_draft(draft, draft["object_type"])
    if errors:
        raise InputContractError(f"changes/artifact_path/{errors[0]['path']}: {errors[0]['message']}")
    tabs = draft.get("tabs")
    if not isinstance(tabs, dict) or not tabs:
        raise InputContractError("compiled Editor artifact requires nonempty tabs")
    data: dict[str, str] = {}
    for filename, content in tabs.items():
        key = _EDITOR_ARTIFACT_TABS.get(filename)
        if key is None or not isinstance(content, str):
            raise InputContractError(f"unsupported compiled Editor tab: {filename}")
        data[key] = content
    patch: dict[str, Any] = {"data": data}
    if isinstance(draft.get("name"), str) and draft["name"]:
        patch["name"] = draft["name"]
    return {
        "object_type": object_type,
        "object_id": object_id,
        "expected_revision": change.get("expected_revision"),
        "patch": patch,
        **({"artifact_variant": draft["variant"], "artifact_sha256": change["artifact_sha256"]} if custom else {}),
    }


def _digest(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _contains(actual: Any, expected: Any) -> bool:
    if _is_redacted(expected) or _is_redacted(actual):
        return False
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(
            key in actual and _contains(actual[key], value) for key, value in expected.items()
        )
    if isinstance(expected, list):
        return isinstance(actual, list) and len(actual) == len(expected) and all(
            _contains(a, e) for a, e in zip(actual, expected)
        )
    return _json_equal(actual, expected)


def _usable_full_read(readback: dict[str, Any]) -> bool:
    """Only complete full provider state may authorize replacement or prove it."""
    payload = readback.get("object")
    if readback.get("ok") is not True or not isinstance(payload, dict):
        return False
    return all(
        value.get("ok") is not False
        and value.get("complete") is not False
        and value.get("full_state") is not False
        and value.get("read_view", "full") == "full"
        for value in (readback, payload)
    )


def _wizard_workbook_import(desired: dict, intent: dict, object_id: str) -> dict | None:
    """A retained create receipt can contain the original Wizard response snapshot."""
    workbook = intent.get("destination", {}).get("workbook_id")
    if not workbook or not intent.get("name") or "snapshot" not in intent.get("content_fields", ()):
        return None
    source = desired.get("entry", desired)
    if (not isinstance(source, dict) or not source.get("entryId") or not source.get("type")
            or not isinstance(source.get("data"), dict)):
        return None
    # The raw converter takes the chart and annotation from the template.
    # Identity, workbook and name must match the acknowledged destination.
    result = {key: source[key] for key in ("data", "annotation", "type", "version") if key in source}
    return dict(result, entryId=object_id, workbookId=workbook, name=intent["name"])


def _readback_intent(object_type: str, desired: dict[str, Any]) -> dict[str, Any]:
    intent = deepcopy(desired)
    if object_type == "dashboard" and not isinstance(intent.get("entry"), dict):
        # Raw imports and deltas use entry fields; SDK reads wrap those fields.
        # Normalize only the envelope, retaining every requested content field.
        name = intent.pop("name", None)
        intent = {"entry": intent}
        if name is not None:
            intent["name"] = name
    # These preconditions were checked on the original read and at dispatch.
    # Saving may advance them. Keep checking identity, location and the
    # published pointer, and do not drop similarly named business fields.
    for document in (intent, intent.get("entry")):
        if isinstance(document, dict):
            for key in ("revId", "rev_id", "revisionId", "revision_id", "savedId", "saved_id"):
                document.pop(key, None)
    if object_type == "dashboard":
        from datalens_dev_mcp.dashboard.composition import manual_input_field_types

        for source, _ in manual_input_field_types(intent):
            # Historical manual input string fieldType was stripped by the
            # provider. Date/Dataset types, other values and all business fields stay exact.
            if source["fieldType"] == "string":
                source.pop("fieldType")
    if object_type == "dataset":
        # Receipts omit sensitive keys, including keys nested in provider error
        # arrays. Apply that same projection to actual state before comparison.
        intent = _recordable(intent)
        # Exact provider-owned preconditions, not recursive business-field filtering.
        for field in ("publishedId", "published_id"):
            intent.pop(field, None)
        dataset = intent.get("dataset")
        if isinstance(dataset, dict):
            dataset.pop("revision_id", None)
            # DataSource.parameter_hash is explicitly readOnly in OpenAPI v3;
            # changing source parameters makes the provider recompute it.
            for source in dataset.get("sources", []):
                if isinstance(source, dict):
                    source.pop("parameter_hash", None)
    return intent


def _retained_reference_order(item: dict, previous: dict, registry) -> dict | None:
    """Replay only the comparison on retained copies. Both historical diffs must be exact permutations."""
    from datalens_dev_mcp.dataset.observed import align_reference_order, confirm_access_recheck, reference_result

    if previous.get("status") != "uncertain" or previous.get("code") != "readback_mismatch":
        return None
    expected = item["desired"]
    revision = item["returned_revision"]
    workbook = item["intent"]["destination"]["workbook_id"]
    target_id = item["target"]["object_id"]
    checks = {"full_read": True, "identity": True, "revision": True, "content": False}
    proof = None
    for evidence in (previous, item):
        read = evidence["readback"]
        snapshot = read["object"]
        if (not _usable_full_read(read) or read["identity"] != item["readback"]["identity"]
                or evidence.get("readback_diff_complete") is not True or evidence.get("write_returned") is not True
                or evidence.get("response_revision_role") != "result" or evidence.get("response_revision") != revision
                or evidence.get("effect_outcome") != "applied" or evidence.get("dispatch_state") != "dispatched"
                or not _json_equal(evidence.get("verification_checks"), checks) or snapshot.get("workbook_id") != workbook
                or not reference_result(snapshot, target_id, revision, "saved", registry)):
            return None
        aligned = deepcopy(snapshot)
        if not align_reference_order(aligned, expected):
            return None
        # Reconstruct the old positional mismatches, including both sides.
        # Never decide from a path prefix or from equal reference counts.
        delta = _readback_diff(snapshot, aligned)
        if (not delta or len(delta) > 20 or not _json_equal(_compact_readback_diff(delta), evidence["readback_diff"])
                or not _readback_contains(_readback_intent("dataset", aligned), _readback_intent("dataset", expected))):
            return None
        if proof is not None:
            confirm_access_recheck(proof, aligned)
        proof = aligned
    return proof


def _compare_dataset_policies(actual: dict, desired: dict, policies: dict, *, omit_empty: bool) -> None:
    """Check exact rule sets, even for partial edits. Keep policy contents out of diagnostic diffs."""
    state = actual.get("dataset")
    if not isinstance(state, dict):
        return
    expected = desired.get("dataset", {})
    if not isinstance(expected, dict):
        return
    if omit_empty and "rls" in state and "rls" not in expected:
        # An unexpected nonempty legacy policy is also drift when the original
        # provider read did not include the placeholder.
        policies = {"rls": _digest({}), **policies}
    for key in ("rls", "rls2"):
        if key not in policies and key not in expected:
            continue
        digest = policies[key] if key in policies else _digest(expected[key])
        if key == "rls" and omit_empty and key not in state and digest == _digest({}):
            expected.pop(key, None)
            continue
        matches = key in state and _digest(state[key]) == digest
        desired.setdefault("dataset", {})[key] = "matching_policy"
        state[key] = "matching_policy" if matches else "different_or_missing_policy"


def _compact_readback_diff(changes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    compact = _compact_diff([{"path": row["path"], "before": row["expected"], "after": row["observed"]}
                             for row in changes[:20]])
    return [{"path": row["path"], "expected": row["before"], "observed": row["after"],
             "classification": source["classification"],
             "next_action": "Inspect current content; preserve the receipt and do not replay the write."}
            for row, source in zip(compact, changes)]


def _dashboard_normalizations(desired: dict[str, Any]) -> list[dict[str, Any]]:
    from datalens_dev_mcp.dashboard.composition import manual_input_field_types

    return [{"path": path, "expected": "string", "observed": None,
             "classification": "legacy_manual_input_field_type", "next_action": "Omit fieldType on manual input."}
            for source, path in manual_input_field_types(desired) if source["fieldType"] == "string"]


def _readback_diff(actual: Any, expected: Any, path: str = "") -> list[dict[str, Any]]:
    if _is_redacted(expected) or _is_redacted(actual):
        return [{"path": path or "/", "expected": expected, "observed": actual,
                 "classification": "protected_value_unverifiable"}]
    if isinstance(expected, dict) and isinstance(actual, dict):
        differences = []
        for key, value in expected.items():
            child = path + "/" + key.replace("~", "~0").replace("/", "~1")
            if key not in actual:
                differences.append({"path": child, "expected": value, "observed": None,
                                    "classification": "missing_required_field"})
            else:
                differences.extend(_readback_diff(actual[key], value, child))
        return differences
    if isinstance(expected, list) and isinstance(actual, list) and len(actual) == len(expected):
        return [diff for i, (a, e) in enumerate(zip(actual, expected))
                for diff in _readback_diff(a, e, f"{path}/{i}")]
    if _json_equal(actual, expected):
        return []
    return [{"path": path or "/", "expected": expected, "observed": actual,
             "classification": "content_mismatch"}]


def _readback_contains(actual: Any, expected: Any) -> bool:
    if not isinstance(expected, dict) or "name" not in expected:
        return _contains(actual, expected)
    if not isinstance(actual, dict):
        return False
    actual_name = actual.get("name")
    entry = actual.get("entry")
    if actual_name is None and isinstance(entry, dict):
        actual_name = entry.get("name")
        key = entry.get("key")
        if actual_name is None and isinstance(key, str):
            actual_name = key.rsplit("/", 1)[-1]
    if actual_name != expected["name"]:
        return False
    return _contains(actual, {key: value for key, value in expected.items() if key != "name"})


def _defer_rate_limited(items: list[dict[str, Any]], index: int, exc: Exception) -> bool:
    if not isinstance(exc, DataLensApiError) or not exc.rate_limited:
        return False
    for pending in items[index + 1:]:
        if pending.get("status") == "pending":
            pending.update(status="failed", code="rate_limit_deferred", dispatch_state="not_dispatched",
                           effect_outcome="not_applied", next_action=(
                               "Respect Retry-After, reconcile any uncertain result, then resume the unchanged "
                               "batch with its original operation_id."
                           ))
    return True


def _same_publication(kind: str, uid: str, revision: str, saved: dict, published: dict) -> bool:
    """A matching pointer alone cannot prove that a promotion is redundant."""
    entries = []
    for branch, state in (("saved", saved), ("published", published)):
        if not _usable_full_read(state):
            return False
        identity = state.get("identity")
        expected = {"branch": branch, "object_type": kind, "object_id": uid, "revision_id": revision}
        if not isinstance(identity, dict) or any(identity.get(key) != value for key, value in expected.items()):
            return False
        entry = state["object"].get("entry", state["object"])
        if (not isinstance(entry, dict) or entry.get("entryId") != uid
                or any(entry.get(key) != revision for key in ("revId", "savedId", "publishedId"))):
            return False
        entries.append(entry)
    if any(entries[0].get(key) != entries[1].get(key) for key in ("workbookId", "scope", "type")):
        return False
    try:
        return _json_equal(_publish_content(saved["object"]), _publish_content(published["object"]))
    except ValueError:
        return False


def _publish_content(snapshot: dict[str, Any]) -> dict[str, Any]:
    # Response identity/audit fields do not belong to the mutable document.
    entry = snapshot.get("entry")
    if isinstance(entry, dict):
        return {"entry": _publish_content(entry)}
    keys = ("data", "meta", "annotation", "content")
    content = {key: deepcopy(snapshot[key]) for key in keys if key in snapshot}
    if not content:
        raise ValueError("saved readback lacks publishable content")
    return content


def _is_redacted(value: Any) -> bool:
    return isinstance(value, dict) and value == {"$protected_value": "unverifiable"}


def _recordable(value: Any, object_type: str | None = None) -> Any:
    """Keep semantic fields; protect credential slots in the connection contract.

    A protected value is explicitly unverifiable, never an omitted requirement.
    Dashboard parameters and other authored business names are not credentials.
    """
    if isinstance(value, dict):
        return {
            key: ({"$protected_value": "unverifiable"}
                  if object_type == "connection" and str(key).lower() in _CREDENTIAL_KEYS
                  else _recordable(item, object_type))
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_recordable(item, object_type) for item in value]
    return deepcopy(value)


def default_mutation_service() -> ObjectMutationService:
    from datalens_dev_mcp.api.runtime import get_runtime
    from datalens_dev_mcp.objects.read import ObjectReadService

    runtime = get_runtime()
    return ObjectMutationService(
        reader=ObjectReadService(api=runtime.api, sdk=runtime.sdk),
        backend=runtime.sdk,
        provider_scope=runtime.config.scope_id(),
    )


def create_objects(
    drafts: list[dict[str, Any]],
    destination: dict[str, Any],
    delivery_mode: str = "save",
    operation_id: str | None = None,
    *,
    include_detail: bool = False,
) -> dict[str, Any]:
    from datalens_dev_mcp.operation_store import compact_operation

    result = default_mutation_service().create_objects(
        drafts, destination, delivery_mode=delivery_mode, operation_id=operation_id
    )
    return result if include_detail else compact_operation(result)


def update_objects(
    changes: list[dict[str, Any]],
    delivery_mode: str = "save",
    operation_id: str | None = None,
    *,
    include_detail: bool = False,
) -> dict[str, Any]:
    from datalens_dev_mcp.operation_store import compact_operation

    result = default_mutation_service().update_objects(changes, delivery_mode=delivery_mode, operation_id=operation_id)
    return result if include_detail else compact_operation(result)
