from __future__ import annotations

import hashlib
import json
import sys
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from copy import deepcopy
from threading import Event, Lock, Timer
from typing import Any
from uuid import uuid4

from jsonschema import Draft202012Validator

from datalens_dev_mcp import __version__
from datalens_dev_mcp.api import evidence
from datalens_dev_mcp.api.budget import operation_budget, read_budget, request_cancellation
from datalens_dev_mcp.api.catalog import current_capabilities, describe, dl_capabilities
from datalens_dev_mcp.api.errors import (
    CHART_READ_DEADLINE,
    DataLensApiError,
    InputContractError,
    error_response,
    safe_error_text,
)
from datalens_dev_mcp.api.runtime import get_runtime
from datalens_dev_mcp.authoring.artifacts import (
    artifact_reference,
    default_recipe_artifact_root,
    resolve_artifact,
)
from datalens_dev_mcp.authoring.profiles import get_authoring_defaults
from datalens_dev_mcp.authoring.recipes import compile_recipe
from datalens_dev_mcp.authoring.validation import validate_drafts
from datalens_dev_mcp.config import DataLensConfig
from datalens_dev_mcp.dataset.contracts import extract_dataset_fields, validate_dataset_fields
from datalens_dev_mcp.dataset.preview import DatasetPreviewService
from datalens_dev_mcp.editor.validation import validate_editor_draft
from datalens_dev_mcp.objects import (
    access,
    audit,
    bucket_transfer,
    catalog_markup,
    catalogs,
    cluster_inventory,
    clusters,
    connection_files,
    container_readback,
    containers,
    data_catalog,
    data_transfers,
    datalens_skills,
    embedding,
    environments,
    file_import,
    licensing,
    locks,
    navigation,
    platform_operations,
    shared,
    spark,
    spark_inventory,
    sql_execution,
    sql_queries,
    storage,
    subscriptions,
    transfer,
    transfer_inventory,
)
from datalens_dev_mcp.objects.backup import BackupService
from datalens_dev_mcp.objects.cleanup import CleanupService
from datalens_dev_mcp.objects.read import ObjectReadService
from datalens_dev_mcp.objects.write import default_mutation_service
from datalens_dev_mcp.operation_store import OperationStore, compact_operation, normalize_operation
from datalens_dev_mcp.runtime_identity import runtime_identity
from datalens_dev_mcp.schemas.access import ACCESS_TOOLS
from datalens_dev_mcp.schemas.audit import AUDIT_TOOLS
from datalens_dev_mcp.schemas.catalogs import CATALOG_TOOLS
from datalens_dev_mcp.schemas.clusters import CLUSTERS_TOOLS
from datalens_dev_mcp.schemas.connection_files import CONNECTION_FILE_TOOLS
from datalens_dev_mcp.schemas.data_catalog import DATA_CATALOG_TOOLS
from datalens_dev_mcp.schemas.data_transfers import DATA_TRANSFERS_TOOLS
from datalens_dev_mcp.schemas.datalens_skills import SKILL_TOOLS
from datalens_dev_mcp.schemas.domain import BOOL, EDITION, EVIDENCE_TOOLS, REVISION, STR, VERSION
from datalens_dev_mcp.schemas.embedding import EMBEDDING_TOOLS
from datalens_dev_mcp.schemas.licensing import LICENSING_TOOLS
from datalens_dev_mcp.schemas.navigation import BOOK_FILTERS, ENTRY_FILTERS, NAVIGATION_TOOLS
from datalens_dev_mcp.schemas.platform import PLATFORM_TOOLS
from datalens_dev_mcp.schemas.platform_read import PLATFORM_READ_TOOLS
from datalens_dev_mcp.schemas.spark import SPARK_TOOLS
from datalens_dev_mcp.schemas.sql import SQL_TOOLS
from datalens_dev_mcp.schemas.storage import STORAGE_TOOLS
from datalens_dev_mcp.schemas.subscriptions import SUBSCRIPTIONS_TOOLS
from datalens_dev_mcp.schemas.tool_inputs import (
    CHANGE,
    DASHBOARD_PATCH,
    DESTINATION,
    DRAFT,
    FIELD,
    FILTER,
    PARAM,
    PUBLISH_TARGET,
    READ_FIELDS,
    READ_VIEW,
    REPORT_PATCH,
    SORT,
    STRING,
    TARGET,
)

MCP_PROTOCOL_VERSION = "2025-06-18"
ToolHandler = Callable[..., dict[str, Any]]
BOUNDED_MUTATIONS = {
    "dl_connection_file_apply",
    "dl_data_catalog_apply",
    "dl_skill_apply",
    "dl_access_apply",
    "dl_admin_assign_licenses",
    "dl_admin_set_license_limit",
    "dl_catalog_apply",
    "dl_cluster_apply",
    "dl_container_apply",
    "dl_data_transfer_apply",
    "dl_embed_apply",
    "dl_entry_lock",
    "dl_entry_state_create",
    "dl_environment_apply",
    "dl_object_create",
    "dl_object_publish",
    "dl_object_update",
    "dl_shared_apply",
    "dl_spark_apply",
    "dl_sql_cancel",
    "dl_sql_query_apply",
    "dl_sql_run",
    "dl_storage_link",
    "dl_storage_transfer",
    "dl_subscription_apply",
    "dl_workbook_export",
    "dl_workbook_import",
}
BOUNDED_READ_TOOLS = {
    "dl_connection_file",
    "dl_connection_file_preview",
    "dl_data_catalog",
    "dl_data_catalog_preview",
    "dl_skill_preview",
    "dl_access",
    "dl_access_preview",
    "dl_admin_inventory",
    "dl_admin_license_preview",
    "dl_audit",
    "dl_catalog",
    "dl_catalog_preview",
    "dl_chart_data",
    "dl_cluster",
    "dl_cluster_preview",
    "dl_collections",
    "dl_container_preview",
    "dl_dashboard_snapshot",
    "dl_data_transfer",
    "dl_data_transfer_preview",
    "dl_dataset_preview",
    "dl_embed",
    "dl_embed_preview",
    "dl_embed_url",
    "dl_entry_state_get",
    "dl_environment",
    "dl_environment_preview",
    "dl_html_page_preview",
    "dl_navigation",
    "dl_object_get",
    "dl_object_relations",
    "dl_object_revisions",
    "dl_operation_reconcile",
    "dl_platform_operation",
    "dl_screenshot",
    "dl_shared",
    "dl_shared_preview",
    "dl_spark",
    "dl_spark_preview",
    "dl_sql_preview",
    "dl_sql_query",
    "dl_sql_query_preview",
    "dl_sql_result",
    "dl_sql_status",
    "dl_storage",
    "dl_storage_preview",
    "dl_subscription",
    "dl_subscription_preview",
    "dl_tenant_details",
    "dl_workbook_entries",
    "dl_workbook_transfer_preview",
    "dl_workbook_transfer_status",
    "dl_workbooks_list",
}


def _delivery_budget(name: str, args: Any) -> tuple[bool, bool]:
    """A private screenshot is a read. S3 delivery is a single authorized upload."""
    upload = name == "dl_screenshot" and isinstance(args, dict) and args.get("s3") is True
    return name in BOUNDED_READ_TOOLS and not upload, name in BOUNDED_MUTATIONS or upload


def dl_server_info() -> dict[str, Any]:
    identity = runtime_identity()
    return {
        **current_capabilities().info(),
        "sdk_version": identity["runtime"]["sdk_version"],
        "build_id": identity["build"]["package_content_sha256"],
        "ok": True,
        "name": "datalens-dev-mcp",
        "version": __version__,
        "architecture": "domain-plugin",
        "execution_path": "typed-domain-services",
        **identity,
    }


def dl_auth_check() -> dict[str, Any]:
    runtime = get_runtime()
    report = runtime.config.credential_report()
    if (runtime.config.installation == "yacloud" and not runtime.config.org_id) or (
        not runtime.config.iam_token and not runtime.config.refresh_available and not runtime.config.service_account_key_file
    ):
        return {"ok": False, "status": "not_configured", "credentials": report}
    try:
        runtime.probe_auth()
    except DataLensApiError as exc:
        return {
            **error_response(exc),
            "credentials": report,
        }
    return {"ok": True, "status": "healthy", "credentials": runtime.config.credential_report()}


def dl_auth_refresh(allow_browser: bool = True) -> dict[str, Any]:
    runtime = get_runtime()
    runtime.refresh_and_probe(allow_browser=allow_browser)
    return {
        "ok": True,
        "status": "refreshed_and_verified",
        "credentials": runtime.config.credential_report(),
        "browser_allowed": allow_browser,
        "token_exposed": False,
    }


def dl_method_schema(method: str, detail: bool = False, installation: str | None = None,
                     api_version: str | None = None, section: str = "both") -> dict[str, Any]:
    tool = next((item for item in TOOL_SCHEMAS if item["name"] == method), None)
    if tool is not None:
        return {"ok": False, "status": "wrong_contract_level", "method": method,
                "message": "This is an MCP tool, not a provider method. Its contract is tools/list → "
                           + method + " → inputSchema; use that schema directly.",
                "tool_contract": {"name": method, "schema_path": "tools/list.inputSchema",
                                  "required": tool["inputSchema"].get("required", []),
                                  "fields": list(tool["inputSchema"]["properties"])}}
    return describe(method, detail=detail, installation=installation, api_version=api_version, section=section)


def dl_html_page_preview(entry_id: str, branch: str | None = None, revision_id: str | None = None,
                         lang: str | None = None, theme: str | None = None) -> dict:
    """Temporary URL for an explicit preview request. Never enters the operation store."""
    url = get_runtime().sdk.html_preview(entry_id, branch=branch, revision_id=revision_id, lang=lang, theme=theme)
    return {"ok": True, "url": url, "temporary": True, "entry_id": entry_id}


def dl_chart_data(**arguments: Any) -> dict:
    try:
        return evidence.chart_data(get_runtime(), **arguments)
    except Exception as exc:
        if arguments.get("timing_only") is not True:
            raise
        return evidence.chart_timing_failure(exc)


def dl_screenshot(**arguments: Any) -> dict:
    return evidence.screenshot(get_runtime(), **arguments)


def dl_entry_state_get(**arguments: Any) -> dict:
    return evidence.entry_state_get(get_runtime(), **arguments)


def dl_entry_state_create(**arguments: Any) -> dict:
    return evidence.entry_state_create(get_runtime(), **arguments)


def _read_service() -> ObjectReadService:
    runtime = get_runtime()
    return ObjectReadService(api=runtime.api, sdk=runtime.sdk)


def dl_access(**arguments: Any) -> dict:
    return access.access(get_runtime(), **arguments)


def dl_access_preview(**arguments: Any) -> dict:
    return access.preview(get_runtime(), **arguments)


def dl_access_apply(**arguments: Any) -> dict:
    return access.apply(get_runtime(), **arguments)


def dl_shared(**arguments: Any) -> dict:
    return shared.read(get_runtime(), **arguments)


def dl_shared_preview(**arguments: Any) -> dict:
    return shared.preview(get_runtime(), **arguments)


def dl_shared_apply(**arguments: Any) -> dict:
    return shared.apply(get_runtime(), **arguments)


def dl_audit(**arguments: Any) -> dict:
    return audit.read(get_runtime(), **arguments)


def dl_admin_inventory(**arguments: Any) -> dict:
    return licensing.inventory(get_runtime(), **arguments)


def dl_admin_assign_licenses(**arguments: Any) -> dict:
    return licensing.assign(get_runtime(), **arguments)


def dl_admin_license_preview(**arguments: Any) -> dict:
    return licensing.preview(get_runtime(), **arguments)


def dl_admin_set_license_limit(**arguments: Any) -> dict:
    return licensing.set_limit(get_runtime(), **arguments)


def dl_embed(**arguments: Any) -> dict:
    return embedding.read(get_runtime(), **arguments)


def dl_embed_preview(**arguments: Any) -> dict:
    return embedding.preview(get_runtime(), **arguments)


def dl_embed_apply(**arguments: Any) -> dict:
    return embedding.apply(get_runtime(), **arguments)


def dl_embed_url(**arguments: Any) -> dict:
    return embedding.url(get_runtime(), **arguments)


def dl_subscription(**arguments: Any) -> dict:
    return subscriptions.read(get_runtime(), **arguments)


def dl_subscription_preview(**arguments: Any) -> dict:
    return subscriptions.preview(get_runtime(), **arguments)


def dl_subscription_apply(**arguments: Any) -> dict:
    return subscriptions.apply(get_runtime(), **arguments)


def dl_sql_query(**arguments: Any) -> dict:
    return sql_queries.read(get_runtime(), **arguments)


def dl_sql_query_preview(**arguments: Any) -> dict:
    return sql_queries.preview(get_runtime(), **arguments)


def dl_sql_query_apply(**arguments: Any) -> dict:
    return sql_queries.apply(get_runtime(), **arguments)


def dl_sql_preview(**arguments: Any) -> dict:
    return sql_execution.preview(get_runtime(), **arguments)


def dl_sql_run(**arguments: Any) -> dict:
    return sql_execution.run(get_runtime(), **arguments)


def dl_sql_status(**arguments: Any) -> dict:
    return sql_execution.status(get_runtime(), **arguments)


def dl_sql_result(**arguments: Any) -> dict:
    return sql_execution.result(get_runtime(), **arguments)


def dl_sql_cancel(**arguments: Any) -> dict:
    return sql_execution.cancel(get_runtime(), **arguments)


def dl_environment(**arguments: Any) -> dict:
    return environments.read(get_runtime(), **arguments)


def dl_environment_preview(**arguments: Any) -> dict:
    return environments.preview(get_runtime(), **arguments)


def dl_environment_apply(**arguments: Any) -> dict:
    return environments.apply(get_runtime(), **arguments)


def dl_platform_operation(**arguments: Any) -> dict:
    return platform_operations.status(get_runtime(), **arguments)


def dl_connection_file(**arguments: Any) -> dict:
    return connection_files.read(get_runtime(), **arguments)


def dl_connection_file_preview(**arguments: Any) -> dict:
    return file_import.preview(get_runtime(), **arguments)


def dl_connection_file_apply(**arguments: Any) -> dict:
    return file_import.apply(get_runtime(), **arguments)


def dl_data_catalog(**arguments: Any) -> dict:
    return data_catalog.read(get_runtime(), **arguments)


def dl_data_catalog_preview(**arguments: Any) -> dict:
    return catalog_markup.preview(get_runtime(), **arguments)


def dl_data_catalog_apply(**arguments: Any) -> dict:
    return catalog_markup.apply(get_runtime(), **arguments)


def dl_skill_preview(**arguments: Any) -> dict:
    return datalens_skills.preview(get_runtime(), **arguments)


def dl_skill_apply(**arguments: Any) -> dict:
    return datalens_skills.apply(get_runtime(), **arguments)


def dl_catalog(**arguments: Any) -> dict:
    return catalogs.read(get_runtime(), **arguments)


def dl_catalog_preview(**arguments: Any) -> dict:
    return catalogs.preview(get_runtime(), **arguments)


def dl_catalog_apply(**arguments: Any) -> dict:
    return catalogs.apply(get_runtime(), **arguments)


def dl_cluster(**arguments: Any) -> dict:
    return cluster_inventory.read(get_runtime(), **arguments)


def dl_spark(**arguments: Any) -> dict:
    return spark_inventory.read(get_runtime(), **arguments)


def dl_data_transfer(**arguments: Any) -> dict:
    return transfer_inventory.read(get_runtime(), **arguments)


def dl_storage(**arguments: Any) -> dict:
    return storage.read(get_runtime(), **arguments)


def dl_storage_preview(**arguments: Any) -> dict:
    return bucket_transfer.preview(get_runtime(), **arguments)


def dl_storage_link(**arguments: Any) -> dict:
    return bucket_transfer.issue(get_runtime(), **arguments)


def dl_storage_transfer(**arguments: Any) -> dict:
    return bucket_transfer.transfer(get_runtime(), **arguments)


def dl_data_transfer_preview(**arguments: Any) -> dict:
    return data_transfers.preview(get_runtime(), **arguments)


def dl_data_transfer_apply(**arguments: Any) -> dict:
    return data_transfers.apply(get_runtime(), **arguments)


def dl_cluster_preview(**arguments: Any) -> dict:
    return clusters.preview(get_runtime(), **arguments)


def dl_cluster_apply(**arguments: Any) -> dict:
    return clusters.apply(get_runtime(), **arguments)


def dl_spark_preview(**arguments: Any) -> dict:
    return spark.preview(get_runtime(), **arguments)


def dl_spark_apply(**arguments: Any) -> dict:
    return spark.apply(get_runtime(), **arguments)


def dl_tenant_details() -> dict:
    return navigation.tenant_details(get_runtime())


def dl_workbook_transfer_preview(**arguments: Any) -> dict:
    return transfer.preview(get_runtime(), **arguments)


def dl_workbook_transfer_status(**arguments: Any) -> dict:
    return transfer.status(get_runtime(), **arguments)


def dl_workbook_export(**arguments: Any) -> dict:
    return transfer.export_workbook(get_runtime(), **arguments)


def dl_workbook_import(**arguments: Any) -> dict:
    return transfer.import_workbook(get_runtime(), **arguments)


def dl_container_preview(**arguments: Any) -> dict:
    return containers.preview(get_runtime(), **arguments)


def dl_container_apply(**arguments: Any) -> dict:
    return containers.apply(get_runtime(), **arguments)


def dl_entry_lock(**arguments: Any) -> dict:
    return locks.entry_lock(get_runtime(), **arguments)


def dl_navigation(**arguments: Any) -> dict:
    return navigation.navigation(get_runtime(), **arguments)


def dl_collections(**arguments: Any) -> dict:
    return navigation.collections(get_runtime(), **arguments)


def dl_workbooks_list(page_size: int = 100, max_pages: int = 100, continuation: str | None = None,
                      **options) -> dict[str, Any]:
    return _read_service().workbooks_list(page_size=page_size, max_pages=max_pages, continuation=continuation, **options)


def dl_workbook_entries(workbook_id: str, page_size: int = 100, max_pages: int = 100,
                        continuation: str | None = None, **options) -> dict[str, Any]:
    return _read_service().workbook_entries(workbook_id, page_size=page_size, max_pages=max_pages,
                                           continuation=continuation, **options)


def dl_object_get(
    object_type: str,
    object_id: str,
    branch: str = "saved",
    revision_id: str | None = None,
    view: str = "full",
    fields: list[str] | None = None,
) -> dict[str, Any]:
    return _read_service().object_get(object_type, object_id, branch=branch, revision_id=revision_id,
                                      view=view, fields=fields)


def dl_object_relations(
    object_id: str, page_size: int = 100, max_pages: int = 100, page_token: str | None = None,
    direction: str = "to",
    publish_targets: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    reader = _read_service()
    result = reader.object_relations(object_id, direction=direction, page_size=page_size,
                                     max_pages=max_pages, page_token=page_token)
    if publish_targets is not None:
        result["publication_manifest"] = reader.publication_manifest(result, publish_targets)
    return result


def dl_object_revisions(
    entry_id: str, page_size: int = 25, page_token: str | None = None, rev_ids: list[str] | None = None,
) -> dict[str, Any]:
    return _read_service().object_revisions(entry_id, page_size=page_size, page_token=page_token, rev_ids=rev_ids)


def dl_dashboard_snapshot(
    dashboard_id: str,
    branch: str = "saved",
    revision_id: str | None = None,
    reference_dashboard_id: str | None = None,
    page_size: int = 100,
    max_pages: int = 100,
    continuation: str | None = None,
    view: str = "full",
    fields: list[str] | None = None,
) -> dict[str, Any]:
    return _read_service().dashboard_snapshot(
        dashboard_id,
        branch=branch,
        revision_id=revision_id,
        reference_dashboard_id=reference_dashboard_id,
        page_size=page_size, max_pages=max_pages, continuation=continuation, view=view, fields=fields,
    )


def _dataset_fields(dataset_id: str, fields: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    if fields is not None:
        return fields
    readback = _read_service().object_get("dataset", dataset_id)
    return extract_dataset_fields(readback["object"])


def dl_dataset_validate(
    dataset_id: str = "",
    fields: list[dict[str, Any]] | None = None,
    provider: bool = False,
    refresh_source_ids: list[str] | None = None,
    include_provider_state: bool = False,
) -> dict[str, Any]:
    if provider:
        from datalens_dev_mcp.api.errors import InputContractError
        from datalens_dev_mcp.dataset.contracts import validate_provider_dataset, validation_failure

        if not dataset_id or fields is not None:
            raise InputContractError("Provider validation requires dataset_id and reads its current fields")
        try:
            readback = _read_service().object_get("dataset", dataset_id)
            return validate_provider_dataset(get_runtime().api, readback, refresh_source_ids=refresh_source_ids,
                                             include_state=include_provider_state)
        except DataLensApiError as exc:
            return validation_failure(exc)
    if refresh_source_ids is not None or include_provider_state:
        from datalens_dev_mcp.api.errors import InputContractError

        raise InputContractError("Source refresh and provider state require provider=true")
    resolved = _dataset_fields(dataset_id, fields)
    result = validate_dataset_fields(resolved)
    result["dataset_id"] = dataset_id or None
    if not resolved:
        result["ok"] = False
        result["issues"].append(
            {"code": "dataset_fields_missing", "path": "fields", "message": "no Dataset fields were supplied or read"}
        )
    return result


def dl_dataset_preview(
    dataset_id: str,
    columns: list[str],
    fields: list[dict[str, Any]] | None = None,
    filters: list[dict[str, Any]] | None = None,
    sort: list[dict[str, Any]] | None = None,
    params: list[dict[str, Any]] | None = None,
    limit: int = 100,
    offset: int = 0,
    max_pages: int = 1,
    tie_breaker_guids: list[str] | None = None,
    branch: str | None = None,
    revision_id: str | None = None,
    workbook_id: str | None = None,
) -> dict[str, Any]:
    runtime = get_runtime()
    registry = evidence.contracts_for(runtime, "getDatasetData")
    selection = evidence.revision_fields(registry, "getDatasetData", branch, revision_id, workbook_id)
    metadata = None
    saved_dataset = None
    if selection or fields is None or any(field.get("formula") or field.get("calc_mode") == "formula"
                                          for field in fields):
        current = _read_service().object_get("dataset", dataset_id, branch=branch or ("saved" if revision_id else "published"),
                                             revision_id=revision_id)
        metadata = current.get("identity", {}).get("revision_id")
        if revision_id and metadata != revision_id:
            raise InputContractError("Metadata does not identify the requested dataset revision")
        resolved = extract_dataset_fields(current["object"])
        saved_dataset = current["object"].get("dataset")
        if workbook_id and any(current["object"].get(key) not in (None, workbook_id)
                               for key in ("workbook_id", "workbookId")):
            raise InputContractError("Dataset is outside the requested workbook")
    else:
        resolved = fields

    def query(payload: dict) -> dict:
        if not selection:
            return runtime.sdk.get_dataset_data(payload)
        body = {**payload, **selection}
        registry.validate("getDatasetData", body)
        return runtime.api.read("getDatasetData", body)

    if resolved is not fields and fields is not None:
        actual = {field.get("guid") for field in resolved}
        missing = [i for i, field in enumerate(fields) if field.get("guid") not in actual]
        if missing:
            return {"ok": False, "query_calls": 0, "issues": [
                {"code": "unknown_dataset_guid", "path": f"fields/{i}/guid",
                 "message": "Field is absent in the selected revision."} for i in missing]}
    result = DatasetPreviewService(runtime.api, dataset_query=query, saved_fields=lambda _: resolved).preview(
        saved_dataset=saved_dataset,
        dataset_id=dataset_id,
        fields=fields if fields is not None else resolved,
        columns=columns,
        filters=filters,
        sort=sort,
        params=params,
        limit=limit,
        offset=offset,
        max_pages=max_pages,
        tie_breaker_guids=tie_breaker_guids,
    )
    direct = branch == "saved" or revision_id is not None
    result.update(branch=branch, revision_id=revision_id, metadata_revision=metadata,
                  revision_selection=evidence.revision_selection(branch, revision_id),
                  source_mode="direct" if direct else "extract_possible", extract_freshness_verified=False)
    if not direct:
        result.setdefault("warnings", []).append({"code": "extract_freshness_unverified", "path": "branch",
            "message": "Схема и данные экстракта могут отставать от опубликованной ревизии."})
    if result.get("rows") and len(evidence.json_bytes(result["rows"])) > 262144:
        result.update(artifact=evidence.scoped_result(runtime, result["rows"]), row_count=len(result["rows"]),
                      rows=result["rows"][:10] if len(evidence.json_bytes(result["rows"][:10])) <= 8192 else [],
                      truncated=True, complete=False)
    return result


def dl_authoring_defaults(
    project_root: str | None = None,
    family: str | None = None,
    explicit: dict[str, Any] | None = None,
    reference: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return get_authoring_defaults(project_root, family, explicit=explicit, reference=reference)


def dl_compile_recipe(
    recipe_id: str,
    bindings: dict[str, Any],
    presentation: dict[str, Any] | None = None,
    output_dir: str | None = None,
    project_root: str | None = None,
    reference: dict[str, Any] | None = None,
) -> dict[str, Any]:
    registry = None
    if recipe_id == "native_detail_table":
        caps = current_capabilities()
        if caps.config.installation == "enterprise" and caps.config.openapi_file:
            caps.refresh()
        registry = caps.registry
    result = compile_recipe(
        recipe_id, bindings, presentation,
        default_recipe_artifact_root() if output_dir is None else output_dir,
        project_root=project_root, reference=reference, registry=registry,
        # The automatic draft already embeds the renderer. Keep a standalone
        # copy only when exporting a bundle to a caller-selected directory.
        include_renderer_file=output_dir is not None,
    )
    # Issued drafts are resumable work products. A later compile cannot evict
    # them; users explicitly remove their own outputs when no longer needed.
    # The local consumer reads the same artifact. Do not make the model
    # receive and echo its renderer/large provider payload to create it.
    summary = result["summary"]
    return {
        "ok": result["ok"],
        "recipe_id": result["recipe_id"],
        "summary": {
            key: summary[key]
            for key in ("technology", "object_type", "template", "renderer_reused", "source_plan", "network_calls", "datalens_writes")
            if key in summary
        },
        "warnings": result.get("warnings", []),
        "profile": {key: result["defaults"][key] for key in ("profile_version", "applied_sources", "conflicts")},
        "placement": result["draft"]["placement"],
        "draft_reference": artifact_reference(result["files"]["draft.json"]),
    }


def dl_editor_validate(
    draft: dict[str, Any] | None = None,
    drafts: list[dict[str, Any]] | None = None,
    destination: dict[str, Any] | None = None,
    output_dir: str | None = None,
    project_selectors: bool = False,
    clickhouse_columns: dict[str, dict[str, dict[str, str]]] | None = None,
    prepare_queries: bool = False,
    wizard_groupings: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    if (draft is None) == (drafts is None):
        raise ValueError("provide exactly one of draft or drafts")
    if drafts is not None:
        caps = current_capabilities()
        config = caps.config
        if config.openapi_file:
            caps.refresh()
        return validate_drafts(drafts, installation=config.installation, base_url=config.base_url,
                               destination=destination, output_dir=output_dir, registry=caps.registry,
                               project_selectors=project_selectors, clickhouse_columns=clickhouse_columns,
                               prepare_queries=prepare_queries, wizard_groupings=wizard_groupings)
    if project_selectors or clickhouse_columns is not None or prepare_queries or wizard_groupings is not None:
        raise ValueError("project_selectors requires drafts and output_dir, without destination")
    if destination is not None or output_dir is not None:
        raise ValueError("wire preparation requires drafts, destination and output_dir")
    caps = current_capabilities()
    if caps.config.openapi_file:
        caps.refresh()
    return validate_editor_draft(resolve_artifact(draft), registry=caps.registry)


def dl_object_diff(
    object_type: str, object_id: str, patch: dict[str, Any] | None = None, include_proposed: bool = False,
    restore: dict[str, Any] | None = None,
    dashboard_patch: dict[str, Any] | None = None, report_patch: dict[str, Any] | None = None,
    artifact_path: str | None = None, artifact_sha256: str | None = None, expected_revision: str | None = None,
) -> dict[str, Any]:
    return default_mutation_service().diff(
        object_type, object_id, patch, dashboard_patch=dashboard_patch, include_proposed=include_proposed,
        **({"restore": restore} if restore is not None else {}),
        **({"report_patch": report_patch} if report_patch is not None else {}),
        **({"artifact_path": artifact_path, "artifact_sha256": artifact_sha256, "expected_revision": expected_revision}
           if any(value is not None for value in (artifact_path, artifact_sha256, expected_revision)) else {}),
    )


def dl_object_create(
    drafts: list[dict[str, Any]],
    destination: dict[str, Any],
    delivery_mode: str = "save",
    operation_id: str | None = None,
) -> dict[str, Any]:
    return compact_operation(
        default_mutation_service().create_objects(
            drafts, destination, delivery_mode=delivery_mode, operation_id=operation_id
        )
    )


def dl_object_update(
    changes: list[dict[str, Any]], delivery_mode: str = "save", operation_id: str | None = None
) -> dict[str, Any]:
    return compact_operation(
        default_mutation_service().update_objects(changes, delivery_mode=delivery_mode, operation_id=operation_id)
    )


def dl_object_publish(targets: list[dict[str, Any]], operation_id: str | None = None) -> dict[str, Any]:
    return compact_operation(default_mutation_service().publish_objects(targets, operation_id=operation_id))


def _scope_mismatch(record: dict[str, Any] | None, operation_id: str) -> dict[str, Any] | None:
    if record and record.get("provider_scope") and record["provider_scope"] != get_runtime().config.scope_id():
        return {"ok": False, "status": "scope_mismatch", "code": "scope_mismatch", "operation_id": operation_id,
                "message": "Use the original DataLens installation and account for this operation."}
    return None


def dl_operation_get(operation_id: str, include_detail: bool = False) -> dict[str, Any]:
    record = OperationStore().get(operation_id)
    if mismatch := _scope_mismatch(record, operation_id):
        return mismatch
    result = (normalize_operation(record) if record is not None else
              {"ok": False, "status": "not_found", "operation_id": operation_id})
    return result if include_detail else compact_operation(result)


def dl_operation_reconcile(operation_id: str, investigate_create: bool = False) -> dict[str, Any]:
    record = OperationStore().get(operation_id)
    if mismatch := _scope_mismatch(record, operation_id):
        return mismatch
    if record is not None and record.get("semantic_contract") == "domain_v1":
        if record.get("effect") in container_readback.RECHECKABLE:
            return container_readback.reconcile(get_runtime(), operation_id)
        if record.get("effect") == "state_create":
            return evidence.reconcile_state(get_runtime(), operation_id)
        if record.get("effect") in platform_operations.EFFECTS and record.get("progress", {}).get("lakehouse_operation_id"):
            return platform_operations.status(get_runtime(), operation_id=operation_id)
        if (record.get("effect") in {"sql_run","sql_cancel"} and
                record.get("progress",{}).get("mode")=="async" and record["progress"].get("executed_query_id")):
            return sql_execution.reconcile(get_runtime(),record)
        return OperationStore.domain_result(record, reused=True)
    if record is not None and record.get("effect") == "cleanup":
        with operation_budget():
            return compact_operation(_cleanup_service().reconcile(operation_id))
    service = default_mutation_service()
    return compact_operation(service.reconcile(operation_id, investigate_create=True) if investigate_create
                             else service.reconcile(operation_id))


def dl_backup_export(targets: list[dict[str, Any]], output_dir: str) -> dict[str, Any]:
    return BackupService(_read_service()).export(targets, output_dir)


def _cleanup_service() -> CleanupService:
    runtime = get_runtime()
    scope = hashlib.sha256(json.dumps(runtime.config.runtime_identity()).encode()).hexdigest()
    provider_scope = runtime.config.scope_id()
    return CleanupService(reader=_read_service(), deleter=runtime.sdk, scope=scope, provider_scope=provider_scope,
                          runtime=runtime_identity()["runtime"])


def dl_cleanup_preview(candidates: list[dict[str, Any]], preserve_roots: list[dict[str, Any]],
                       budget_sec: float = 120, max_provider_calls: int = 200) -> dict[str, Any]:
    with operation_budget(budget_sec, max_provider_calls):
        return _cleanup_service().preview(candidates, preserve_roots=preserve_roots)


def dl_cleanup_apply(preview: dict[str, Any], confirmed_delete: list[dict[str, Any]],
                     operation_id: str | None = None, budget_sec: float = 120,
                     max_provider_calls: int = 200, repeat_of: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    with operation_budget(budget_sec, max_provider_calls):
        return _cleanup_service().apply(preview, confirmed_delete=confirmed_delete, operation_id=operation_id,
                                        repeat_of=repeat_of)


TOOLS: dict[str, ToolHandler] = {
    "dl_capabilities": dl_capabilities,
    "dl_chart_data": dl_chart_data,
    "dl_screenshot": dl_screenshot,
    "dl_html_page_preview": dl_html_page_preview,
    "dl_entry_state_get": dl_entry_state_get,
    "dl_entry_state_create": dl_entry_state_create,
    "dl_server_info": dl_server_info,
    "dl_auth_check": dl_auth_check,
    "dl_auth_refresh": dl_auth_refresh,
    "dl_method_schema": dl_method_schema,
    "dl_access": dl_access,
    "dl_access_preview": dl_access_preview,
    "dl_access_apply": dl_access_apply,
    "dl_shared": dl_shared,
    "dl_shared_preview": dl_shared_preview,
    "dl_shared_apply": dl_shared_apply,
    "dl_audit": dl_audit,
    "dl_admin_inventory": dl_admin_inventory,
    "dl_admin_assign_licenses": dl_admin_assign_licenses,
    "dl_admin_license_preview": dl_admin_license_preview,
    "dl_admin_set_license_limit": dl_admin_set_license_limit,
    "dl_embed": dl_embed,
    "dl_embed_preview": dl_embed_preview,
    "dl_embed_apply": dl_embed_apply,
    "dl_embed_url": dl_embed_url,
    "dl_subscription": dl_subscription,
    "dl_subscription_preview": dl_subscription_preview,
    "dl_subscription_apply": dl_subscription_apply,
    "dl_sql_query": dl_sql_query,
    "dl_sql_query_preview": dl_sql_query_preview,
    "dl_sql_query_apply": dl_sql_query_apply,
    "dl_sql_preview": dl_sql_preview,
    "dl_sql_run": dl_sql_run,
    "dl_sql_status": dl_sql_status,
    "dl_sql_result": dl_sql_result,
    "dl_sql_cancel": dl_sql_cancel,
    "dl_environment": dl_environment,
    "dl_environment_preview": dl_environment_preview,
    "dl_environment_apply": dl_environment_apply,
    "dl_platform_operation": dl_platform_operation,
    "dl_catalog": dl_catalog,
    "dl_connection_file": dl_connection_file,
    "dl_connection_file_preview": dl_connection_file_preview,
    "dl_connection_file_apply": dl_connection_file_apply,
    "dl_data_catalog": dl_data_catalog,
    "dl_data_catalog_preview": dl_data_catalog_preview,
    "dl_data_catalog_apply": dl_data_catalog_apply,
    "dl_skill_preview": dl_skill_preview,
    "dl_skill_apply": dl_skill_apply,
    "dl_catalog_preview": dl_catalog_preview,
    "dl_catalog_apply": dl_catalog_apply,
    "dl_cluster": dl_cluster,
    "dl_spark": dl_spark,
    "dl_data_transfer": dl_data_transfer,
    "dl_storage": dl_storage,
    "dl_storage_preview": dl_storage_preview,
    "dl_storage_link": dl_storage_link,
    "dl_storage_transfer": dl_storage_transfer,
    "dl_data_transfer_preview": dl_data_transfer_preview,
    "dl_data_transfer_apply": dl_data_transfer_apply,
    "dl_cluster_preview": dl_cluster_preview,
    "dl_cluster_apply": dl_cluster_apply,
    "dl_spark_preview": dl_spark_preview,
    "dl_spark_apply": dl_spark_apply,
    "dl_tenant_details": dl_tenant_details,
    "dl_workbook_transfer_status": dl_workbook_transfer_status,
    "dl_workbook_transfer_preview": dl_workbook_transfer_preview,
    "dl_workbook_export": dl_workbook_export,
    "dl_workbook_import": dl_workbook_import,
    "dl_container_preview": dl_container_preview,
    "dl_container_apply": dl_container_apply,
    "dl_entry_lock": dl_entry_lock,
    "dl_navigation": dl_navigation,
    "dl_collections": dl_collections,
    "dl_workbooks_list": dl_workbooks_list,
    "dl_workbook_entries": dl_workbook_entries,
    "dl_object_get": dl_object_get,
    "dl_object_relations": dl_object_relations,
    "dl_object_revisions": dl_object_revisions,
    "dl_dashboard_snapshot": dl_dashboard_snapshot,
    "dl_dataset_validate": dl_dataset_validate,
    "dl_dataset_preview": dl_dataset_preview,
    "dl_authoring_defaults": dl_authoring_defaults,
    "dl_compile_recipe": dl_compile_recipe,
    "dl_editor_validate": dl_editor_validate,
    "dl_object_diff": dl_object_diff,
    "dl_object_create": dl_object_create,
    "dl_object_update": dl_object_update,
    "dl_object_publish": dl_object_publish,
    "dl_operation_get": dl_operation_get,
    "dl_operation_reconcile": dl_operation_reconcile,
    "dl_backup_export": dl_backup_export,
    "dl_cleanup_preview": dl_cleanup_preview,
    "dl_cleanup_apply": dl_cleanup_apply,
}

TOOL_SCHEMAS: list[dict[str, Any]] = [
    *EVIDENCE_TOOLS,
    *ACCESS_TOOLS,
    *AUDIT_TOOLS,
    *LICENSING_TOOLS,
    *EMBEDDING_TOOLS,
    *SUBSCRIPTIONS_TOOLS,
    *SQL_TOOLS,
    *PLATFORM_TOOLS,
    *CATALOG_TOOLS,
    *SKILL_TOOLS,
    *DATA_CATALOG_TOOLS,
    *CONNECTION_FILE_TOOLS,
    *PLATFORM_READ_TOOLS,
    *STORAGE_TOOLS,
    *DATA_TRANSFERS_TOOLS,
    *CLUSTERS_TOOLS,
    *SPARK_TOOLS,
    *NAVIGATION_TOOLS,
    {
        "name": "dl_server_info",
        "description": "Return active process/package identity, capability revision and installed version comparison without accessing DataLens or the project.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "dl_auth_check",
        "description": "Run a harmless API probe and return classified secret-free authentication or scope errors; reuse a failed automatic refresh until explicit recovery.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
    },
    {
        "name": "dl_auth_refresh",
        "description": "Renew the configured Enterprise service account or Cloud IAM credentials and verify API access without returning tokens or login URLs. Enterprise static tokens need manual replacement. Only Cloud uses yc. It may open the system browser for SSO (up to 120 seconds). Set allow_browser=false for a 15-second noninteractive attempt.",
        "inputSchema": {
            "type": "object",
            "properties": {"allow_browser": {"type": "boolean", "default": True}},
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
            "openWorldHint": True,
        },
    },
    {
        "name": "dl_method_schema",
        "description": "Inspect a provider method and method_check. Use tools/list for MCP arguments. An inactive catalog or a blocked method cannot establish a usable route or grant access.",
        "inputSchema": {
            "type": "object",
            "properties": {"method": STR, "detail": BOOL, "installation": EDITION, "api_version": VERSION,
                           "section": {"enum": ["request", "response", "both"]}},
            "required": ["method"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    },
    {
        "name": "dl_workbooks_list",
        "description": "List DataLens workbooks with bounded pagination and an explicit completeness marker.",
        "inputSchema": {
            "type": "object",
            "properties": {
                **BOOK_FILTERS,
                "page_size": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 100},
                "max_pages": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 100},
                "continuation": {"type": ["string", "null"], "description": "Resume the returned scope-bound inventory cursor."},
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
    },
    {
        "name": "dl_workbook_entries",
        "description": "Discover workbook entries or establish inventory completeness across numeric pages (up to 200 per page). Retains scope, renderer subtype, typed identity and completeness. A known target uses dl_object_get directly; a partial listing cannot prove absence.",
        "inputSchema": {
            "type": "object",
            "properties": {
                **ENTRY_FILTERS,
                "workbook_id": {"type": "string", "minLength": 1},
                "page_size": {"type": "integer", "minimum": 1, "maximum": 200, "default": 100},
                "max_pages": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 100},
                "continuation": {"type": ["string", "null"], "description": "Resume the returned scope-bound inventory cursor."},
            },
            "required": ["workbook_id"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
    },
    {
        "name": "dl_object_get",
        "description": "Read a known target by ID, branch and optional revision. chart (alias widget) accepts confirmed Editor/Wizard/QL subtypes and returns observed_identity; explicit subtypes remain strict. Mutations require the exact observed type. Use summary/projection for inspection, full state for preservation.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "object_type": {"type": "string", "enum": ["chart", "widget", "editor_chart", "wizard_chart", "ql_chart", "dashboard", "dash", "dataset", "connection", "workbook", "html_page", "report", "datalens_skill", "advanced_chart", "advanced-chart_node", "table_node", "d3_node", "markdown_node", "control_node"]},
                "object_id": {"type": "string", "minLength": 1},
                "branch": {"type": "string", "enum": ["saved", "published"], "default": "saved"},
                "revision_id": {"type": ["string", "null"]},
                "view": READ_VIEW,
                "fields": READ_FIELDS,
            },
            "required": ["object_type", "object_id"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
    },
    {
        "name": "dl_object_revisions",
        "description": "Read one bounded provider-ordered revision page for a known entry, optionally restricted to known revision IDs. Use the returned opaque continuation unchanged. Current saved/published flags are not a multi-page snapshot; absence in limited history cannot prove a write did not apply.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "entry_id": {"type": "string", "minLength": 1},
                "page_size": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 25},
                "page_token": {"type": ["string", "null"]},
                "rev_ids": {"type": ["array", "null"], "minItems": 1, "maxItems": 1000,
                            "items": {"type": "string", "minLength": 1}},
            },
            "required": ["entry_id"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
    },
    {
        "name": "dl_object_relations",
        "description": "Read direct API-visible relations: direction=from for dependencies, to (legacy default) for consumers. Completeness covers the selected pagination, not a transitive or revision-bound graph. Optional publish_targets with intended saved revisions produces a read-only selected-dependency manifest; no automatic publication.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "object_id": {"type": "string", "minLength": 1},
                "publish_targets": {"type": "array", "minItems": 1, "maxItems": 50, "items": {
                    "type": "object", "properties": {"object_id": {"type": "string", "minLength": 1},
                    "object_type": {"type": "string", "enum": ["dashboard", "editor_chart", "wizard_chart", "ql_chart"]},
                    "expected_saved_revision": {"type": "string", "minLength": 1}},
                    "required": ["object_id", "object_type", "expected_saved_revision"], "additionalProperties": False}},
                "direction": {"type": "string", "enum": ["from", "to"], "default": "to"},
                "page_token": {"type": ["string", "null"]},
                "page_size": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 100},
                "max_pages": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 100},
            },
            "required": ["object_id"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
    },
    {
        "name": "dl_dashboard_snapshot",
        "description": "Read one dashboard and only its direct dependencies; keep an optional style reference separate.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "dashboard_id": {"type": "string", "minLength": 1},
                "branch": {"type": "string", "enum": ["saved", "published"], "default": "saved"},
                "revision_id": {"type": ["string", "null"]},
                "view": READ_VIEW,
                "fields": READ_FIELDS,
                "reference_dashboard_id": {"type": ["string", "null"]},
                "page_size": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 100},
                "max_pages": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 100},
                "continuation": {"type": ["string", "null"]},
            },
            "required": ["dashboard_id"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
    },
    {
        "name": "dl_dataset_validate",
        "description": "Check fields locally or set provider=true to validate the saved Dataset without saving. Read validation.status, counts and recognized codes. On dataset_join_changed compare both sources, the relation, field bindings and parameters with saved state. Review SQL warnings separately from execution. A rejection leaves validation unverified. Optional refresh_source_ids refresh exact sources without forcing field replacement. Use include_provider_state=true only for a full candidate before a separate revision-guarded save.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "dataset_id": {"type": "string"},
                "fields": {"type": ["array", "null"], "minItems": 1, "items": FIELD},
                "provider": {"type": "boolean", "default": False},
                "refresh_source_ids": {"type": ["array", "null"], "minItems": 1, "maxItems": 100,
                                       "uniqueItems": True, "items": {"type": "string", "minLength": 1}},
                "include_provider_state": {"type": "boolean", "default": False},
            },
            "anyOf": [{"required": ["dataset_id"]}, {"required": ["fields"]}],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
    },
    {
        "name": "dl_dataset_preview",
        "description": "Run a bounded Dataset query by exact field GUIDs. Check dl_capabilities(method='getDatasetData') for revision_selectors. Without one the provider selects the revision. metadata_revision identifies the field schema only. Check chart revisions separately. Omit fields to read Dataset metadata. query_elapsed_ms sums getDatasetData calls across pages and excludes metadata reads. In optional_join_unverified warnings, right_reference tracks direct and formula dependencies across CASE branches. Verify joins with actual SQL.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "dataset_id": {"type": "string", "minLength": 1},
                "columns": {"type": "array", "minItems": 1, "items": {"type": "string", "minLength": 1}},
                **REVISION, "workbook_id": STR,
                "fields": {"type": ["array", "null"], "minItems": 1, "items": FIELD},
                "filters": {"type": ["array", "null"], "items": FILTER},
                "sort": {"type": ["array", "null"], "items": SORT},
                "params": {"type": ["array", "null"], "items": PARAM},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100000, "default": 100},
                "offset": {"type": "integer", "minimum": 0, "default": 0},
                "max_pages": {"type": "integer", "minimum": 1, "maximum": 100, "default": 1},
                "tie_breaker_guids": {"type": ["array", "null"], "items": {"type": "string"}},
            },
            "required": ["dataset_id", "columns"],
            "not": {"required": ["branch", "revision_id"]},
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
    },
    {
        "name": "dl_authoring_defaults",
        "description": "Omit family for editor_templates. For an Editor family read structuredContent.recipe_contract.templates for bindings.template and data roles. Read recipe_contract.render_check for the browser check. The text lists names only. Use explicit.color_plan for a shared brand, style, measures, dimensions and signals. Null measure or category entries allocate opaque marks for both themes. Hex pins stay exact. Check warnings, use theme text for labels and reuse values.color_plan across charts. For a registered recipe, recipe_contract exposes the compiler's bindings_schema, supported source routes, technology and distinct create/static/compiled-update inputs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": ["string", "null"]},
                "family": {"type": ["string", "null"]},
                "explicit": {"type": ["object", "null"]},
                "reference": {"type": ["object", "null"]},
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    },
    {
        "name": "dl_compile_recipe",
        "description": "For new Editor charts use the packaged template and change data bindings only, unless the user requests a visual change. Compile to a compact local artifact reference without writing to DataLens. First read dl_authoring_defaults(family=recipe_id).recipe_contract for bindings_schema, source routes and distinct create/static/compiled-update inputs. Use placement.suggested_height for new KPI and table widgets. Map placement.consumers to external_selector.consumers by dashboard item ID. A prepared snapshot does not query the Dataset. Preserve existing placements. Follow recipe_contract.render_check on the same widget before and after resizing, including custom adaptations.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "recipe_id": {"type": "string", "minLength": 1},
                "bindings": {"type": "object", "description": "Set template from recipe_contract.templates. Supply saved Dataset fields with role mappings in row_fields or one explicit data route. source uses meta, sources_js, optional params and data-only prepare_js."},
                "presentation": {"type": ["object", "null"]},
                "output_dir": {"type": ["string", "null"],
                               "description": "Parent for private per-call folders. Reuse the entire draft_reference including artifact_sha256."},
                "project_root": {"type": ["string", "null"]},
                "reference": {"type": ["object", "null"]},
            },
            "required": ["recipe_id", "bindings"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "dl_editor_validate",
        "description": "Validate one Editor draft or mixed typed drafts, including artifact references, without execution. "
                       "Check each item by client_ref even when the batch fails. With destination and output_dir, prepare "
                       "a typed Dashboard or v3 Wizard request in a private local artifact. Provide top-level dataset_fields "
                       "for Wizard previews (static_validity_only, zero provider calls). In Cloud and Enterprise v3, keep "
                       "filter-only ranks out of labels and formats. For new ClickHouse Wizard datasets or external selectors, "
                       "pass drafts, project_selectors=true and output_dir without destination. Review each "
                       "selector_projection and test the returned draft_reference. For untyped lookup keys supply "
                       "clickhouse_columns from the same connection. For new builds prepare_queries=true also "
                       "checks chart SQL. Include a typed Dashboard with $object_ref bindings for tab_workload "
                       "counts of default views, tables with totals and lists. Bind each Wizard draft to its Dataset "
                       "by $object_ref when importing several Datasets. "
                       "Use wizard_groupings with one Dataset and reviewed closed choices. Test candidates together. "
                       "For any trial_reference, "
                       "measure grain, peak memory, latency and result equality before use. No source changes by default. "
                       "An Editor draft uses the observed variant "
                       "and filename-keyed tabs (meta.json, params.js, etc.). Raw provider keys are invalid here. "
                       "Required tabs depend on subtype. Join CH_SUBSELECT sources from one root via LEFT relations "
                       "with explicit source_alias on every direct field. Check warnings "
                       "for query compatibility, row limits and SVG fit. Keep the full saved snapshot for edits. "
                       "Verify resize, real pointer targets and restore in the widget separately.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "draft": {"type": ["object", "null"]},
                "drafts": {"type": ["array", "null"], "items": {"type": "object"}},
                "project_selectors": {"type": "boolean"},
                "prepare_queries": {"type": "boolean"},
                "wizard_groupings": {"type": "object", "description": "Opt in to constrained ClickHouse source "
                    "templates. Map parameter GUIDs to complete allowed string values including defaults.",
                    "additionalProperties": {"type": "array", "items": {"type": "string"}}},
                "clickhouse_columns": {"type": "object", "description": "Optional physical schema by connection ID, "
                    "qualified table and column name. Supply complete current table schemas for Wizard lookups.",
                    "additionalProperties": {"type": "object", "additionalProperties": {
                        "type": "object", "additionalProperties": {"type": "string"}}}},
                "destination": {"type": "object", "properties": {"workbook_id": {"type": "string", "minLength": 1}},
                                "required": ["workbook_id"], "additionalProperties": False},
                "output_dir": {"type": "string", "minLength": 1},
            },
            "oneOf": [{"required": ["draft"]}, {"required": ["drafts"]}],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    },
    {
        "name": "dl_object_diff",
        "description": (
            "Preview one saved object by object_type and object_id. For inline patch or dashboard_patch omit "
            "expected_revision. Match a raw dashboard patch to the saved object using patch.entry.data or patch.data. "
            "For a custom Editor artifact supply artifact_path, artifact_sha256 and expected_revision. "
            "Set include_proposed=true for the full snapshot and precise paths within stable dashboard views "
            "and Dataset components with stable IDs."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "object_type": {"type": "string", "minLength": 1},
                "object_id": {"type": "string", "minLength": 1},
                "patch": {"type": "object"},
                "dashboard_patch": DASHBOARD_PATCH, "report_patch": REPORT_PATCH,
                "restore": CHANGE["properties"]["restore"],
                "include_proposed": {"type": "boolean", "default": False},
                "artifact_path": STRING,
                "artifact_sha256": CHANGE["properties"]["artifact_sha256"],
                "expected_revision": STRING,
            },
            "required": ["object_type", "object_id"],
            "dependentRequired": {"expected_revision": ["artifact_path"], "artifact_sha256": ["artifact_path"]},
            "oneOf": [{"required": ["patch"]}, {"required": ["artifact_path"]},
                      {"required": ["restore"]},
                      {"required": ["report_patch"], "properties": {"object_type": {"const": "report"}}},
                      {"required": ["dashboard_patch"],
                       "properties": {"object_type": {"const": "dashboard"}}}],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
    },
    {
        "name": "dl_object_create",
        "description": "Create typed DataLens drafts or local JSON artifact references ({artifact_path: absolute path}) "
                       "in dependency order, save, and read back. For a workbook supply name or title and "
                       "destination.collection_id. A single-source Dataset uses top-level object_type/name/client_ref "
                       "and nested dataset.connection_id/source/fields. For joined CH_SUBSELECT sources use "
                       "dataset.sources and dataset.relations with one LEFT join per lookup from the common root. "
                       "Set source_alias on each direct field. For source parameters enable template_enabled on dataset "
                       "and each opted-in dataset.parameters entry. Use a native date with a YYYY-MM-DD default and "
                       "no constraint, or a string with an anchored ASCII code list in value_constraint and a listed "
                       "default. Preserve native snapshots for existing localized lists. References may override "
                       "client_ref/depends_on only.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "drafts": {"type": "array", "minItems": 1, "items": DRAFT},
                "destination": DESTINATION,
                "delivery_mode": {"type": "string", "enum": ["save"], "default": "save"},
                "operation_id": {"type": ["string", "null"]},
            },
            "required": ["drafts", "destination"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
            "openWorldHint": True,
        },
    },
    {
        "name": "dl_object_update",
        "description": (
            "Apply narrow saved-object patches with revision checks and readback. Exact no-ops do not write. "
            "For existing dashboard tabs use dashboard_patch with expected_revision. Address items/globalItems "
            "by id with optional namespace, group_control children via group by native id, layout by i and "
            "connections by from/to. Use add/update/remove or small tab metadata patches. Send only changed records. "
            "Raw dashboard patches must match the saved level (patch.entry.data or patch.data). "
            "Named global parameter removal uses remove_global_params. Compiled Editor updates use artifact_path. "
            "Writes retain private receipts. Unknown effects are never replayed automatically."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "changes": {"type": "array", "minItems": 1, "items": CHANGE},
                "delivery_mode": {"type": "string", "enum": ["save", "publish"], "default": "save", "description": "publish is Dataset-only content publication and creates a new revision."},
                "operation_id": {"type": ["string", "null"]},
            },
            "required": ["changes"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": True,
            "idempotentHint": False,
            "openWorldHint": True,
        },
    },
    {
        "name": "dl_object_publish",
        "description": "Publish a chart or dashboard from a fresh verified saved revision. Use targets[].expected_saved_revision. Read the published branch afterward. For Wizard, Editor and dashboards, no_change verifies both branches without a write. On HTTP 429, wait and reconcile uncertain results before resuming the identical batch with its operation_id.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "targets": {"type": "array", "minItems": 1, "items": PUBLISH_TARGET},
                "operation_id": {"type": ["string", "null"]},
            },
            "required": ["targets"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": True,
            "idempotentHint": False,
            "openWorldHint": True,
        },
    },
    {
        "name": "dl_operation_get",
        "description": "Read one compact modifying-operation record by exact ID.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "operation_id": {"type": "string", "minLength": 1},
                "include_detail": {"type": "boolean", "default": False},
            },
            "required": ["operation_id"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    },
    {
        "name": "dl_operation_reconcile",
        "description": (
            "Reconcile by exact target readback without replay. Check top-level status=completed separately from "
            "results[i].code=reconciled_applied and write_verified=true on the rechecked item. Acknowledged writes "
            "with unverified content require fresh CAS for new changes. Use the original operation_id to recheck "
            "an Enterprise v3 Dataset create with a retained source access denial or only reordered ref_field_ids. "
            "The original result revision must match. Recheck acknowledged workbook or collection deletions "
            "against the retained parents, descendants and preserve scope. A 404 alone is insufficient. "
            "Unknown effects and connection provisioning remain held. "
            "New workbook dashboard creates recover by a persisted metadata marker and full readback, without replay. "
            "investigate_create=true also checks legacy unmarked creates by name. A name or absence cannot establish effect."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"operation_id": {"type": "string", "minLength": 1},
                           "investigate_create": {"type": "boolean", "default": False}},
            "required": ["operation_id"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
    },
    {
        "name": "dl_backup_export",
        "description": "Export scoped local snapshots. Use verified SHA-256 and selected scalar paths in dl_object_diff restore, then dl_object_update with expected_revision.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "targets": {"type": "array", "minItems": 1, "items": TARGET},
                "output_dir": {"type": "string", "minLength": 1},
            },
            "required": ["targets", "output_dir"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
    },
    {
        "name": "dl_cleanup_preview",
        "description": "Compute dependency-based preserve and delete sets without deleting anything.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "candidates": {"type": "array", "maxItems": 1000, "items": {"type": "object"}},
                "preserve_roots": {"type": "array", "maxItems": 1000, "items": {"type": "object"}},
                "budget_sec": {"type": "number", "exclusiveMinimum": 0, "maximum": 180, "default": 120},
                "max_provider_calls": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 200},
            },
            "required": ["candidates", "preserve_roots"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
    },
    {
        "name": "dl_cleanup_apply",
        "description": "Delete exact ordered objects from an unchanged preview. repeat_of asserts separate informed "
                       "user authorization for one new attempt after an unknown delete; it never enables automatic retries.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "preview": {"type": "object"},
                "confirmed_delete": {"type": "array", "maxItems": 1000, "items": {"type": "object"}},
                "repeat_of": {"type": "array", "maxItems": 1000, "uniqueItems": True,
                              "description": "Only after the user accepts another possible effect: reference every "
                                             "unknown cleanup for these exact targets using its current store_version. "
                                             "Keep the originals; use a fresh preview and a new operation_id.",
                              "items": {"type": "object", "properties": {
                                  "operation_id": {"type": "string", "minLength": 1},
                                  "object_id": {"type": "string", "minLength": 1},
                                  "receipt_version": {"type": "integer", "minimum": 1}},
                                  "required": ["operation_id", "object_id", "receipt_version"],
                                  "additionalProperties": False}},
                "operation_id": {"type": "string", "minLength": 1},
                "budget_sec": {"type": "number", "exclusiveMinimum": 0, "maximum": 180, "default": 120},
                "max_provider_calls": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 200},
            },
            "required": ["preview", "confirmed_delete"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True, "openWorldHint": True},
    },

]


def list_tools() -> list[dict[str, Any]]:
    return deepcopy(TOOL_SCHEMAS)


def _argument_error(invalid: Any) -> dict[str, Any]:
    path = ".".join(str(part) for part in invalid.absolute_path) or "arguments"
    rule, value = invalid.validator, invalid.validator_value
    if rule == "required":
        missing = [key for key in value if key not in invalid.instance]
        expected = "required fields: " + ", ".join(missing)
    elif rule in {"oneOf", "anyOf"}:
        options = [" + ".join(option.get("required", [])) for option in value]
        expected = ("exactly one of: " if rule == "oneOf" else "at least one of: ") + "; ".join(options)
    elif rule == "additionalProperties":
        expected = "only fields: " + ", ".join(invalid.schema.get("properties", {}))
    else:
        expected = f"{rule}={json.dumps(value, ensure_ascii=False)}"
    result = error_response(ValueError(f"{path}: expected {expected}"))
    result.update(argument_path=path, expected=expected,
                  next_action=f"Correct {path} to satisfy {expected}; no provider request was sent.")
    return result


def _text_result(name: str, result: dict[str, Any]) -> dict[str, Any]:
    """Keep structured data intact; do not echo full snapshots in the text channel."""
    if name in {"dl_entry_state_create", "dl_entry_state_get", "dl_html_page_preview"} and (
        "data" in result or "url" in result
    ):
        return {k: v for k, v in result.items() if k not in {"data", "url"}} | {"payload_location": "structuredContent"}
    if name == "dl_authoring_defaults" and result.get("ok") and result.get("recipe_contract", {}).get("templates"):
        # Clients receive the full JSON schema and examples through structuredContent.
        family = result["family"]
        contract = result["recipe_contract"]
        return {
            "ok": True, "family": family, "profile_version": result["profile_version"],
            "applied_sources": result["applied_sources"], "conflicts": result["conflicts"],
            "warnings": result.get("warnings", []),
            "editor_templates": {family: list(contract["templates"])},
            "payload_location": "structuredContent",
        }
    if name == "dl_operation_get" and "results" in result:
        return compact_operation(result)
    if not result.get("ok", True):
        return result
    if name in {"dl_screenshot", "dl_chart_data"} or (
        name in {"dl_dataset_preview", "dl_method_schema"} and len(evidence.json_bytes(result)) > 8192
    ):
        return {key: value for key, value in result.items()
                if key not in {"base64", "temporary_url", "results", "rows", "operation"}} | {"payload_location": "structuredContent"}
    if name not in {"dl_object_get", "dl_dashboard_snapshot", "dl_object_diff"}:
        return result
    summary = {key: result[key] for key in (
        "ok", "identity", "read_view", "full_state", "complete", "partial_reason", "graph_consistency"
    ) if key in result}
    if name == "dl_dashboard_snapshot":
        summary["identity"] = result.get("target", {}).get("identity")
    if "changes" in result:
        summary["changed_fields"] = [change["path"] for change in result["changes"]][:50]
        summary["changed_field_count"] = len(result["changes"])
    summary["payload_location"] = "structuredContent"
    return summary


def call_tool(name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    handler = TOOLS.get(name)
    if handler is None:
        raise ValueError(f"unknown tool: {name}")
    schema = next(tool for tool in TOOL_SCHEMAS if tool["name"] == name)
    supplied = {} if arguments is None else arguments
    invalid = next(Draft202012Validator(schema["inputSchema"]).iter_errors(supplied), None)
    if invalid is not None:
        # Do not echo the offending payload: it may contain source or credentials.
        result = _argument_error(invalid)
        if name == "dl_object_diff" and "artifact_path" not in supplied and (
                "expected_revision" in supplied or "artifact_sha256" in supplied):
            result["message"] = (
                "In dl_object_diff, expected_revision and artifact_sha256 require artifact_path. "
                "Omit both for inline previews. Use changes[].expected_revision in dl_object_update.")
        if name == "dl_object_publish" and isinstance(supplied.get("targets"), list) and any(
                isinstance(t, dict) and ("revision_id" in t or t.get("branch", "saved") != "saved")
                for t in supplied["targets"]):
            result["message"] = ("Use targets[].expected_saved_revision from the verified saved read. "
                                 "Omit revision_id and the published branch. No write was sent.")
    else:
        try:
            ordinary_read, mutation = _delivery_budget(name, supplied)
            if ordinary_read:
                with read_budget(DataLensConfig.from_env().read_budget_sec):
                    result = handler(**supplied)
            elif mutation:
                config = DataLensConfig.from_env()
                synchronous_sql = name == "dl_sql_run" and supplied["change"]["mode"] == "sync"
                seconds = config.sql_timeout_sec if synchronous_sql else config.operation_budget_sec
                with operation_budget(seconds, synchronous_sql=synchronous_sql):
                    result = handler(**supplied)
            else:
                result = handler(**supplied)
        except Exception as exc:  # noqa: BLE001 - failures belong to CallToolResult, not JSON-RPC parsing.
            effect_possible = name in {"dl_object_create", "dl_object_update", "dl_object_publish",
                                       "dl_cleanup_apply", "dl_entry_state_create"} or (
                                           name == "dl_screenshot" and supplied.get("s3") is True)
            result = error_response(exc, effect_possible=effect_possible)
        if not result.get("ok", True) and "issues" in result and "status" not in result:
            if name == "dl_cleanup_preview":
                # Old provider envelopes retain only issues; they are still not argument failures.
                code = next((issue.get("code") for issue in result["issues"] if issue.get("code")),
                            "incomplete_relations")
                result = {**result, "status": code, "code": code,
                          "next_action": "Resolve incomplete provider/dependency evidence before deletion."}
            else:
                result = {**result, "status": "input_error", "code": "input_error",
                          "next_action": "Correct the listed field or argument issues before another provider request."}
    return {
        "content": [{"type": "text", "text": json.dumps(_text_result(name, result), ensure_ascii=False, sort_keys=True)}],
        "structuredContent": result,
        "isError": not bool(result.get("ok", True)),
    }


def _success(message_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": message_id, "result": result}


def _error(message_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": message_id, "error": {"code": code, "message": message}}


def handle_request(request: dict[str, Any]) -> dict[str, Any] | None:
    method = request.get("method")
    if method == "notifications/initialized":
        return None
    message_id = request.get("id")
    if method == "initialize":
        return _success(
            message_id,
            {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "datalens-dev-mcp", "version": __version__},
                "instructions": "Direct DataLens domain operations; no internal task orchestrator.",
            },
        )
    if method == "ping":
        return _success(message_id, {})
    if method == "tools/list":
        return _success(message_id, {"tools": list_tools()})
    if method == "tools/call":
        params = request.get("params") or {}
        if not isinstance(params, dict) or not isinstance(params.get("name"), str):
            return _error(message_id, -32602, "tools/call params must contain a string tool name")
        try:
            return _success(message_id, call_tool(str(params.get("name") or ""), params.get("arguments")))
        except (TypeError, ValueError) as exc:
            return _error(message_id, -32602, str(exc))
        except Exception as exc:  # noqa: BLE001 - MCP must return an error instead of terminating stdio.
            return _error(message_id, -32603, f"tool call failed: {type(exc).__name__}: {safe_error_text(exc)}")
    if method == "resources/list":
        return _success(message_id, {"resources": []})
    if method == "prompts/list":
        return _success(message_id, {"prompts": []})
    return _error(message_id, -32601, f"method not found: {method}")


def _run_domain_request(request: dict[str, Any], cancellation: Event,
                        emit: Callable[[dict[str, Any] | None], None],
                        availability: dict[str, Any] | None = None) -> None:
    """Bound responses while the single SDK worker retains ownership until unwind."""
    token = request_cancellation.set(cancellation)
    responded = False
    try:
        params = request.get("params") or {}
        name = params.get("name") if isinstance(params, dict) else None
        args = params.get("arguments", {}) if isinstance(params, dict) else {}
        schema = next((item["inputSchema"] for item in TOOL_SCHEMAS if item["name"] == name), None)
        ordinary_read, mutation = _delivery_budget(name, args)
        if (not mutation and name not in {"dl_cleanup_preview", "dl_cleanup_apply"} | BOUNDED_READ_TOOLS or schema is None
                or not Draft202012Validator(schema).is_valid(args)):
            emit(handle_request(request))
            return
        fresh_operation_id = mutation and not args.get("operation_id")
        if fresh_operation_id:
            args = {**args, "operation_id": str(uuid4())}
            request = {**request, "params": {**params, "arguments": args}}
        config = DataLensConfig.from_env()
        synchronous_sql = name == "dl_sql_run" and args["change"]["mode"] == "sync"
        seconds = (config.sql_timeout_sec if synchronous_sql else
                   config.read_budget_sec if ordinary_read else config.operation_budget_sec if mutation
                   else args.get("budget_sec", 120))
        # Leave time to encode/flush the response. This is within, not added to,
        # the caller's budget; OS scheduling/host delivery cannot be guaranteed.
        reserve = min(0.25, seconds * 0.1)
        context = (read_budget(seconds, response_reserve_sec=reserve) if ordinary_read else
                   operation_budget(seconds, args.get("max_provider_calls", 200), response_reserve_sec=reserve,
                                    synchronous_sql=synchronous_sql))
        with context as budget:
            if availability is not None:
                availability["budget"] = budget
            response_lock = Lock()

            def respond(response: dict[str, Any] | None) -> None:
                nonlocal responded
                with response_lock:
                    if not responded:
                        responded = True
                        emit(response)

            def expire() -> None:
                nonlocal responded
                with response_lock:
                    if responded:
                        return
                    progress = budget.expire()
                    code = "operation_cancelled" if progress["cancel_requested"] else (
                        "read_budget_exhausted" if ordinary_read else "operation_budget_exhausted")
                    result = {"ok": False, "complete": False, "status": code,
                              "code": code, "worker_active": True, "progress": progress,
                              "error": "Response deadline reached; the provider call may still be unwinding.",
                              "next_action": "No further provider dispatch is admitted. Incomplete preview cannot "
                                             "authorize deletion. Inspect remaining reads before a fresh scoped preview."}
                    if ordinary_read:
                        result["next_action"] = ("No further provider dispatch is admitted. The single domain worker "
                                                 "remains occupied until the read unwinds; retry only when available.")
                    if name == "dl_chart_data" and code == "read_budget_exhausted":
                        result.update(method="getChartData", next_action=CHART_READ_DEADLINE)
                    if mutation:
                        result["operation_id"] = args["operation_id"]
                        result["effect_outcome"] = ("not_applied" if fresh_operation_id and not progress["provider_effects"]
                                                    else "unknown")
                        try:
                            receipt = dl_operation_get(args["operation_id"])
                            if receipt.get("status") != "not_found":
                                result["receipt"] = receipt
                                items = receipt.get("results", [])
                                if receipt.get("effect_outcome") == "applied" or (
                                    items and all(item.get("effect_outcome") == "applied" for item in items)
                                ):
                                    result["effect_outcome"] = "applied"
                        except (OSError, ValueError, TypeError):
                            result["receipt_unavailable"] = True
                        result["new_provider_effects_admitted"] = bool(progress["provider_effects"])
                        result["next_action"] = ("Read this operation receipt with dl_operation_get. Wait for the worker "
                                                 "to unwind, then reconcile read-only; never replay completed or unknown items.")
                    if name == "dl_cleanup_apply":
                        operation_id = args.get("operation_id") or args["preview"].get("operation_id")
                        if isinstance(operation_id, str) and operation_id:
                            result["operation_id"] = operation_id
                        # Zero new admissions say nothing about an older effect
                        # when this call is reconciling an existing operation ID.
                        result["effect_outcome"] = "unknown"
                        result["new_provider_effects_admitted"] = bool(progress["provider_effects"])
                        result["next_action"] = ("Read the operation receipt with dl_operation_get. The single domain "
                                                 "worker remains occupied until the in-flight call unwinds; then use "
                                                 "read-only reconcile. Never replay an unknown delete.")
                    responded = True
                    emit(_success(request.get("id"), {
                        "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                        "structuredContent": result, "isError": True,
                    }))

            timer = Timer(max(0, budget.deadline - time.monotonic()), expire)
            timer.daemon = True
            timer.start()
            try:
                response = handle_request(request)
                if ordinary_read and time.monotonic() >= budget.deadline:
                    expire()
                else:
                    respond(response)
            finally:
                timer.cancel()
    except DataLensApiError as exc:
        # read_budget checks the deadline again when its context exits. A late
        # return must release the worker without a second reply or traceback.
        if not responded or exc.remote_code not in {"read_budget_exhausted", "operation_cancelled"}:
            raise
    finally:
        request_cancellation.reset(token)


def serve_stdio(lines: Iterable[str] | None = None) -> None:
    # One domain worker owns the SDK, credential refresh and runtime registry.
    # No domain queue: a slow provider cannot consume unbounded pending work.
    output_lock, active_lock = Lock(), Lock()
    active: dict[Any, Event] = {}
    availability: dict[str, Any] = {}

    def worker_status() -> dict[str, Any]:
        with active_lock:
            if not active:
                return {"worker_active": False, "available": True}
            budget = availability.get("budget")
            progress = budget.progress() if budget else {"phase": "admission",
                "elapsed_sec": round(time.monotonic() - availability["started"], 3)}
            return {"worker_active": True, "available": False, "active_request_id": next(iter(active)),
                    **progress, "deadline_remaining_sec": max(0, budget.deadline - time.monotonic()) if budget else None}

    def emit(response: dict[str, Any] | None) -> None:
        if response is not None:
            with output_lock:
                sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
                sys.stdout.flush()

    def run(request: dict[str, Any], cancellation: Event) -> None:
        try:
            _run_domain_request(request, cancellation, emit, availability)
        finally:
            with active_lock:
                active.pop(request.get("id"), None)

    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="datalens-domain") as worker:
        for line in sys.stdin if lines is None else lines:
            try:
                request = json.loads(line)
                if not isinstance(request, dict):
                    emit(_error(None, -32600, "JSON-RPC request must be an object"))
                    continue
                message_id = request.get("id")
                if message_id is not None and type(message_id) not in {str, int}:
                    emit(_error(None, -32600, "Request ID must be a string or integer"))
                    continue
                if request.get("method") == "notifications/cancelled":
                    params = request.get("params") or {}
                    cancelled_id = params.get("requestId") if isinstance(params, dict) else None
                    if type(cancelled_id) in {str, int}:
                        with active_lock:
                            if cancelled_id in active:
                                active[cancelled_id].set()
                    continue
                params = request.get("params") or {}
                with active_lock:
                    duplicate = message_id in active
                if duplicate:
                    emit(_error(None, -32600, "Request ID is already active"))
                    continue
                control = request.get("method") != "tools/call" or (
                    isinstance(params, dict) and params.get("name") in {"dl_server_info", "dl_operation_get"}
                )
                if control:
                    response = handle_request(request)
                    if (isinstance(params, dict) and params.get("name") == "dl_server_info"
                            and response and "result" in response):
                        payload = response["result"]["structuredContent"]
                        payload["domain"] = worker_status()
                        response["result"]["content"] = [{"type": "text", "text": json.dumps(
                            _text_result("dl_server_info", payload), ensure_ascii=False)}]
                    emit(response)
                    continue
                with active_lock:
                    busy = bool(active)
                    if not busy:
                        cancellation = Event()
                        active[message_id] = cancellation
                        availability.clear()
                        availability["started"] = time.monotonic()
                if busy:
                    response = _error(message_id, -32000, "Domain operation active; control-plane calls remain available. "
                                      "No provider dispatch was made for this request.")
                    response["error"]["data"] = {"code": "domain_busy", "request_sent": False,
                                                  "next_action": "Wait for availability; do not repeat reads while busy.",
                                                  **worker_status()}
                    emit(response)
                else:
                    worker.submit(copy_context().run, run, request, cancellation)
            except (TypeError, ValueError, json.JSONDecodeError) as exc:
                emit(_error(None, -32700, str(exc)))


def main(argv: list[str] | None = None) -> int:
    del argv
    serve_stdio()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
