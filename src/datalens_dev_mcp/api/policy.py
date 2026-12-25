"""Reviewed ownership and effects. A provider specification cannot enable execution."""

from __future__ import annotations

from typing import Any

OBJECTS = {
    "Connection": "connection",
    "Dataset": "dataset",
    "EditorChart": "editor_chart",
    "WizardChart": "wizard_chart",
    "QLChart": "ql_chart",
    "Dashboard": "dashboard",
    "HtmlPage": "html_page",
    "Workbook": "workbook",
    "Report": "report",
}
# The provider forbids MCP use of these job endpoints. Keep them discoverable
# without a dispatcher, even if the active document drops a flag.
BLOCKED_JOB_METHODS = frozenset({
    "parseLakehouseJobConfig", "createLakehouseJob", "getLakehouseJob", "listLakehouseJobs",
    "deleteLakehouseJob", "downloadLakehouseJobFiles", "executeLakehouseJob", "getLakehouseJobInstance",
    "listLakehouseJobInstances", "cancelLakehouseJobInstance", "deleteLakehouseJobInstance",
    "readLakehouseJobInstanceLogs", "downloadLakehouseJobInstanceFiles",
})

# Explicit closed bindings. Only domain handlers may select these operations.
OWNERS = {
    "dl_skill_apply": ["createSkill", "updateSkill"],
    "dl_connection_file": ["getFileStatus", "getFileSources", "updateFileSource", "getFileSourceStatus"],
    "dl_connection_file_apply": [
        "getPresignedUrl", "downloadPresignedUrl", "applySourceSettings",
        "addYandexDocument", "updateS3BasedConnectionData", "addGoogleSheet",
    ],
    "dl_data_catalog": [
        "searchDataCatalog", "batchGetDataCatalogAssets", "getDataCatalogLineage", "getDataCatalogMarkupRules",
    ],
    "dl_data_catalog_apply": [
        "batchUpdateDataCatalogAssets", "updateDataCatalogMarkupRules",
        "createDataCatalogDomain", "updateDataCatalogDomain",
        "createDataCatalogClassification", "updateDataCatalogClassification",
        "createDataCatalogTag", "updateDataCatalogTag",
        "createDataCatalogGlossary", "updateDataCatalogGlossary",
        "createDataCatalogTerm", "updateDataCatalogTerm",
    ],
    "dl_spark_apply": ["createSparkApplication", "cancelSparkApplication", "createSparkJob", "cancelSparkJob"],
    "dl_cluster_apply": [
        "createTrinoCluster",
        "deleteTrinoCluster",
        "startTrinoCluster",
        "stopTrinoCluster",
        "addTrinoClusterCatalog",
        "deleteTrinoClusterCatalog",
        "createSparkCluster",
        "deleteSparkCluster",
        "startSparkCluster",
        "stopSparkCluster",
        "updateTrinoCluster",
        "updateSparkCluster",
        "createAirflowCluster",
        "deleteAirflowCluster",
        "updateAirflowCluster",
    ],
    "dl_data_transfer_apply": [
        "createDataTransfer",
        "updateDataTransfer",
        "activateDataTransfer",
        "deactivateDataTransfer",
        "deleteDataTransfer",
    ],
    "dl_storage_link": ["createBucketUploadUrl", "createBucketDownloadUrl"],
    "dl_data_transfer": ["getDataTransfer", "listDataTransfers", "getDataTransferLogs"],
    "dl_storage": ["getBucketObjectMetadata", "listBucketObjects"],
    "dl_cluster": [
        "getTrinoCluster",
        "listTrinoClusters",
        "getTrinoResourcePreset",
        "listTrinoResourcePresets",
        "getSparkCluster",
        "listSparkClusters",
        "getSparkResourcePreset",
        "listSparkResourcePresets",
        "getAirflowCluster",
    ],
    "dl_spark": [
        "getSparkApplication",
        "listSparkApplications",
        "listSparkApplicationLog",
        "getSparkJob",
        "listSparkJobs",
        "listSparkJobLog",
    ],
    "dl_catalog": ["listCatalogs", "searchObjects"],
    "dl_catalog_apply": ["createRestCatalog"],
    "dl_environment": ["getCloudEnvironment", "listCloudEnvironments"],
    "dl_environment_apply": ["createCloudEnvironment", "updateCloudEnvironment", "deleteCloudEnvironment"],
    "dl_platform_operation": ["getLakehouseOperation"],
    "dl_sql_query": ["getSqlQuery"],
    "dl_sql_query_apply": ["createSqlQuery", "updateSqlQuery", "deleteSqlQuery"],
    "dl_sql_run": ["runSqlQuery", "runRawSqlQuery", "runAsyncSqlQuery", "runAsyncRawSqlQuery"],
    "dl_sql_status": ["getAsyncSqlQueryStatus"],
    "dl_sql_result": ["getAsyncSqlQueryResult"],
    "dl_sql_cancel": ["cancelAsyncSqlQuery"],
    "dl_subscription": ["getSubscription", "getSubscriptions"],
    "dl_subscription_apply": ["createSubscription", "updateSubscription", "deleteSubscription"],
    "dl_embed": ["getEmbeddingSecret", "listEmbeddingSecrets", "listEmbeds"],
    "dl_embed_apply": ["createEmbeddingSecret", "deleteEmbeddingSecret", "createEmbed", "updateEmbed", "deleteEmbed"],
    "dl_admin_set_license_limit": ["setLicenseLimit"],
    "dl_audit": ["getAuditEntriesUpdates", "getAuditEntryPermissionsForUser"],
    "dl_access": [
        "getPermissionsBulk",
        "getEntriesPermissions",
        "getPermissions",
        "listCollectionAccessBindings",
        "listWorkbookAccessBindings",
        "listSharedEntryAccessBindings",
        "batchListMembers",
    ],
    "dl_access_apply": [
        "modifyPermissions",
        "updateWorkbookAccessBindings",
        "updateCollectionAccessBindings",
        "updateSharedEntryAccessBindings",
    ],
    "dl_shared": ["getSharedEntryDelegation", "getSharedEntryBindings"],
    "dl_shared_apply": ["createSharedEntryBinding", "updateSharedEntryBinding", "deleteSharedEntryBinding"],
    "dl_tenant_details": ["getTenantDetails"],
    "dl_html_page_preview": ["getHtmlPagePreviewUrl"],
    "dl_navigation": ["getEntries", "listDirectory", "dlsSuggest", "checkFavorites", "listFavorites"],
    "dl_collections": [
        "getCollection",
        "getCollectionBreadcrumbs",
        "getCollectionContent",
        "getCollectionsByIds",
        "getWorkbooksByIds",
        "getRootCollectionPermissions",
    ],
    "dl_container_apply": [
        "createCollection",
        "updateCollection",
        "moveCollection",
        "moveCollections",
        "deleteCollection",
        "deleteCollections",
        "moveWorkbook",
        "moveWorkbooks",
        "deleteWorkbooks",
        "createFolder",
        "deleteFolder",
        "moveFolderEntry",
    ],
    "dl_entry_lock": ["createEntryLock", "extendEntryLock", "deleteEntryLock"],
    "dl_workbook_export": ["startWorkbookExport", "cancelWorkbookExport"],
    "dl_workbook_import": ["startWorkbookImport"],
    "dl_workbook_transfer_status": ["getWorkbookExportStatus", "getWorkbookExportResult", "getWorkbookImportStatus"],
    "dl_auth_refresh": ["exchangeServiceAccountToken"],
    "dl_workbooks_list": ["getWorkbooksList"],
    "dl_workbook_entries": ["getWorkbookEntries"],
    "dl_object_get": ["get" + kind for kind in OBJECTS] + ["getSkill"],
    "dl_object_create": ["create" + kind for kind in OBJECTS],
    "dl_object_update": ["update" + kind for kind in OBJECTS] + ["renameEntry"],
    "dl_cleanup_apply": ["delete" + kind for kind in OBJECTS] + ["deleteSkill"],
    "dl_dataset_validate": ["validateDataset"],
    "dl_dataset_preview": ["getDatasetData"],
    "dl_object_relations": ["getEntriesRelations"],
    "dl_object_revisions": ["getRevisions"],
    "dl_admin_inventory": ["getLicenses", "getLicensesLimit"],
    "dl_admin_assign_licenses": ["assignLicenses"],
    "dl_chart_data": ["getChartData"],
    "dl_screenshot": ["getChartScreenshot", "getDashScreenshot"],
    "dl_entry_state_get": ["getEntryState"],
    "dl_entry_state_create": ["createEntryState"],
}
PLATFORM_SDK = {
    "createSparkApplication",
    "cancelSparkApplication",
    "createTrinoCluster",
    "deleteTrinoCluster",
    "startTrinoCluster",
    "stopTrinoCluster",
    "addTrinoClusterCatalog",
    "deleteTrinoClusterCatalog",
    "createSparkCluster",
    "deleteSparkCluster",
    "startSparkCluster",
    "stopSparkCluster",
    "createBucketUploadUrl",
    "createBucketDownloadUrl",
    "getBucketObjectMetadata",
    "listBucketObjects",
    "getTrinoCluster",
    "listTrinoClusters",
    "getTrinoResourcePreset",
    "listTrinoResourcePresets",
    "getSparkCluster",
    "listSparkClusters",
    "getSparkResourcePreset",
    "listSparkResourcePresets",
    "getSparkApplication",
    "listSparkApplications",
    "listSparkApplicationLog",
    "listCatalogs",
    "createRestCatalog",
    "getLakehouseOperation",
    "getCloudEnvironment",
    "createCloudEnvironment",
    "updateCloudEnvironment",
    "deleteCloudEnvironment",
    "listCloudEnvironments",
}
SDK_OPERATIONS = (
    PLATFORM_SDK
    | {"getSqlQuery", "createSqlQuery", "updateSqlQuery", "deleteSqlQuery", "runSqlQuery"}
    | {verb + name for verb in ("get", "create", "update", "delete") for name in OBJECTS}
    - {
        "updateDataset",
        "getHtmlPage",
        "updateHtmlPage",
        "deleteHtmlPage",
        "getReport",
        "createReport",
        "updateReport",
        "deleteReport",
    }
    | {"renameEntry", "getHtmlPagePreviewUrl", "createCollection", "moveCollection", "updateCollection", "moveWorkbook"}
)
# Only explicitly admitted adapters enter the strict path. Legacy SDK owners also
# validate domain-specific DTOs where the provider schema is incomplete.
STRICT_METHODS = {
    *BLOCKED_JOB_METHODS,
    *OWNERS["dl_connection_file"],
    *OWNERS["dl_connection_file_apply"],
    *OWNERS["dl_data_catalog"],
    *OWNERS["dl_data_catalog_apply"],
    *OWNERS["dl_skill_apply"],
    "createSparkApplication",
    "cancelSparkApplication",
    "createSparkJob",
    "cancelSparkJob",
    "createTrinoCluster",
    "deleteTrinoCluster",
    "startTrinoCluster",
    "stopTrinoCluster",
    "addTrinoClusterCatalog",
    "deleteTrinoClusterCatalog",
    "createSparkCluster",
    "deleteSparkCluster",
    "startSparkCluster",
    "stopSparkCluster",
    "updateTrinoCluster",
    "updateSparkCluster",
    "createAirflowCluster",
    "deleteAirflowCluster",
    "updateAirflowCluster",
    "createDataTransfer",
    "updateDataTransfer",
    "activateDataTransfer",
    "deactivateDataTransfer",
    "deleteDataTransfer",
    "createBucketUploadUrl",
    "createBucketDownloadUrl",
    "getDataTransfer",
    "listDataTransfers",
    "getDataTransferLogs",
    "getBucketObjectMetadata",
    "listBucketObjects",
    "getTrinoCluster",
    "listTrinoClusters",
    "getTrinoResourcePreset",
    "listTrinoResourcePresets",
    "getSparkCluster",
    "listSparkClusters",
    "getSparkResourcePreset",
    "listSparkResourcePresets",
    "getAirflowCluster",
    "getSparkApplication",
    "listSparkApplications",
    "listSparkApplicationLog",
    "getSparkJob",
    "listSparkJobs",
    "listSparkJobLog",
    "listCatalogs",
    "searchObjects",
    "createRestCatalog",
    "getCloudEnvironment",
    "listCloudEnvironments",
    "createCloudEnvironment",
    "updateCloudEnvironment",
    "deleteCloudEnvironment",
    "getLakehouseOperation",
    "getSqlQuery",
    "createSqlQuery",
    "updateSqlQuery",
    "deleteSqlQuery",
    "runSqlQuery",
    "runRawSqlQuery",
    "runAsyncSqlQuery",
    "runAsyncRawSqlQuery",
    "getAsyncSqlQueryStatus",
    "getAsyncSqlQueryResult",
    "cancelAsyncSqlQuery",
    "getSubscription",
    "getSubscriptions",
    "createSubscription",
    "updateSubscription",
    "deleteSubscription",
    "getEmbeddingSecret",
    "listEmbeddingSecrets",
    "listEmbeds",
    "createEmbeddingSecret",
    "deleteEmbeddingSecret",
    "createEmbed",
    "updateEmbed",
    "deleteEmbed",
    "setLicenseLimit",
    "assignLicenses",
    "getLicenses",
    "getLicensesLimit",
    "getSkill",
    "deleteSkill",
    "getAuditEntriesUpdates",
    "getAuditEntryPermissionsForUser",
    "getPermissionsBulk",
    "getEntriesPermissions",
    "getPermissions",
    "listCollectionAccessBindings",
    "listWorkbookAccessBindings",
    "listSharedEntryAccessBindings",
    "batchListMembers",
    "modifyPermissions",
    "updateWorkbookAccessBindings",
    "updateCollectionAccessBindings",
    "updateSharedEntryAccessBindings",
    "getSharedEntryDelegation",
    "getSharedEntryBindings",
    "createSharedEntryBinding",
    "updateSharedEntryBinding",
    "deleteSharedEntryBinding",
    "getTenantDetails",
    "getEntries",
    "listDirectory",
    "dlsSuggest",
    "checkFavorites",
    "listFavorites",
    "getCollection",
    "getCollectionBreadcrumbs",
    "getCollectionContent",
    "getCollectionsByIds",
    "getWorkbooksByIds",
    "getRootCollectionPermissions",
    "createCollection",
    "updateCollection",
    "moveCollection",
    "moveCollections",
    "deleteCollection",
    "deleteCollections",
    "moveWorkbook",
    "moveWorkbooks",
    "deleteWorkbooks",
    "createFolder",
    "deleteFolder",
    "moveFolderEntry",
    "createEntryLock",
    "extendEntryLock",
    "deleteEntryLock",
    "startWorkbookExport",
    "cancelWorkbookExport",
    "startWorkbookImport",
    "getWorkbookExportStatus",
    "getWorkbookExportResult",
    "getWorkbookImportStatus",
    "getReport",
    "createReport",
    "updateReport",
    "deleteReport",
}
READ_EFFECTS = {"read", "data_read", "validation", "render"}
PERMISSION_CHANGES = {
    "modifyPermissions",
    "updateCollectionAccessBindings",
    "updateWorkbookAccessBindings",
    "updateSharedEntryAccessBindings",
    "createSharedEntryBinding",
    "updateSharedEntryBinding",
    "deleteSharedEntryBinding",
}
COMPUTE = {
    "TrinoClusters",
    "SparkClusters",
    "SparkJobs",
    "SparkApplications",
    "AirflowClusters",
    "CloudEnvironments",
    "RestCatalogs",
    "DataTransfers",
}
EFFECTS = {
    "getPresignedUrl": "data_upload",
    "downloadPresignedUrl": "data_upload",
    "addYandexDocument": "data_import",
    "addGoogleSheet": "data_import",
    "updateS3BasedConnectionData": "data_import",
    "updateFileSource": "data_read",
    "batchGetDataCatalogAssets": "read",
    "createSkill": "publish",
    "updateSkill": "publish",
    "downloadLakehouseJobFiles": "data_export",
    "downloadLakehouseJobInstanceFiles": "data_export",
    "executeLakehouseJob": "compute",
    "readLakehouseJobInstanceLogs": "data_read",
    "parseLakehouseJobConfig": "validation",
    "exchangeServiceAccountToken": "authentication",
    "getDatasetData": "data_read",
    "getChartData": "data_read",
    "validateDataset": "validation",
    "getChartScreenshot": "render",
    "getDashScreenshot": "render",
    "createEntryState": "state_create",
    "assignLicenses": "licensing",
    "setLicenseLimit": "licensing",
    "createBucketDownloadUrl": "data_export",
    "createBucketUploadUrl": "data_upload",
    "startWorkbookExport": "data_export",
    "startWorkbookImport": "import",
    "getWorkbookExportResult": "data_read",
    "createEmbeddingSecret": "secret_create",
    "deleteEmbeddingSecret": "secret_delete",
    "createSubscription": "delivery",
    "updateSubscription": "delivery",
    "deleteSubscription": "delete",
    "getSubscription": "read",
    "getSubscriptions": "read",
    "createQLChart": "write",
    "updateQLChart": "write",
    "createEmbed": "embedding",
    "updateEmbed": "embedding",
    "activateDataTransfer": "data_transfer",
    "deactivateDataTransfer": "stop_transfer",
    "getAsyncSqlQueryResult": "data_read",
}


def effect_of(method: str, group: str) -> str:
    if method in EFFECTS:
        return EFFECTS[method]
    if method in PERMISSION_CHANGES:
        return "permission_change"
    if method.startswith(("get", "list", "search", "batchList", "check", "dlsSuggest")):
        return "read"
    if method.startswith("run"):
        return "sql_execution"
    if method.startswith("cancel"):
        return "cancel"
    if method.startswith(("move", "rename")):
        return "structural"
    if method.startswith("delete"):
        return "resource_delete" if group in COMPUTE else "delete"
    if group in COMPUTE:
        return "resource_change"
    return "write"


def completion_of(method: str, group: str, effect: str) -> str:
    if method in BLOCKED_JOB_METHODS:
        return "provider_mcp_disabled"
    if method == "getPresignedUrl":
        return "private_upload_form"
    if method in {"downloadPresignedUrl", "addGoogleSheet", "addYandexDocument", "updateS3BasedConnectionData"}:
        return "file_status_required"
    if group == "DataCatalog" and effect == "write":
        return "metadata_readback_required"
    if effect in READ_EFFECTS or effect == "authentication":
        return "response"
    if method == "createConnection":
        return "connection_operation_and_readback"
    if group in {"WorkbookImport", "WorkbookExport"}:
        return group + "Status"
    if method.startswith(("runAsync", "cancelAsync")):
        return "sql_statement_status_and_results"
    if method.startswith("run"):
        return "statement_results"
    if group in COMPUTE:
        return "resource_operation_and_readback"
    if method in {"createBucketDownloadUrl", "createBucketUploadUrl"}:
        return "private_url"
    return "readback_required"


def tested_status(method: str) -> str:
    return "schema_and_refusal_tested" if method in BLOCKED_JOB_METHODS else "contract_tested"


def policy(operation: dict[str, Any]) -> dict[str, Any]:
    method, group = operation["method"], operation["group"]
    tool = next((name for name, methods in OWNERS.items() if method in methods), None)
    effect = effect_of(method, group)
    backend = "official_sdk" if method in SDK_OPERATIONS else "public_api_adapter"
    if operation.get("api_version") == "2" and operation.get("legacy_format"):
        if method in {
            "createDashboard",
            "updateDashboard",
            "createWizardChart",
            "updateWizardChart",
            "deleteWizardChart",
            "deleteDashboard",
        }:
            backend = "legacy_document_adapter"
        if method == "updateHtmlPage":
            # v2 has no preview method to verify source before replacing a page.
            tool = "dl_object_publish"
            backend = "public_api_adapter"
        if method in {"getDashboard", "getWizardChart", "getReport"}:
            backend = "legacy_read_adapter"
    if method == "getDatasetData":
        backend = "official_sdk"
    if method == "exchangeServiceAccountToken":
        backend = "enterprise_credentials"
    return {
        "tool": tool,
        "backend": backend if tool else None,
        "effect": effect,
        "readonly": effect in READ_EFFECTS,
        "completion": completion_of(method, group, effect),
        "object_type": "datalens_skill"
        if group == "Skills"
        else next((kind for name, kind in OBJECTS.items() if method.endswith(name)), group),
        "revision_adapter": "public_api_adapter" if method == "getDatasetData" else None,
        "conditional_effects": ["s3_upload"] if effect == "render" else [],
        "implementation_status": ("provider_mcp_disabled" if method in BLOCKED_JOB_METHODS
                                  else "implemented" if tool else "documented"),
        "verification_status": "schema_available",
        "documented": True,
        "schema_available": True,
        "implemented": bool(tool),
        "contract_tested": False,
        "installation_available": None,
        "permission_verified": None,
        "provider_verified": False,
        "readback_verified": False,
        "visual_verified": False,
    }
