# Current DataLens Docs Reconciliation

> **Historical reference.** These workflows and names have been retired. Use the [current tools](../tools_en.md) or [русский справочник](../tools.md).

<details>
<summary>Archived design and prior examples</summary>

Source update report: `reports/update_report.md` generated at `2026-08-26T06:47:15.895632Z`.
Applied delta reports:
- `reports/update_check_delta_2026-08-03.md` generated at `2026-08-03T04:22:02.049761Z`.
- `reports/update_check_delta_2026-08-11.md` generated at `2026-08-11T10:27:37.720053Z`.
- `reports/update_check_delta_2026-08-26.md` generated at `2026-08-26T06:13:44.465470Z`.

This file is a distilled policy matrix. It does not copy raw documentation pages into the repository.

## Corpus Counts

- Current pages: `707`.
- Current chunks: `5932`.
- Changed-page observations across applied deltas: `150`.
- New pages across applied deltas: `115`.
- Removed candidates: `61`.
- Failed page checks: `0`.
- OpenAPI operations/paths: `96` / `96`.
- Required validation checks OK: `True`.

## New Pages Covered

- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Access/index.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Access/rpcbatchListMembers-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Audit/index.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Audit/rpcgetAuditEntriesUpdates-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Audit/rpcgetAuditEntryPermissionsForUser-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Collection/index.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Collection/rpccreateCollection-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Collection/rpcdeleteCollection-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Collection/rpcdeleteCollections-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Collection/rpcgetCollection-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Collection/rpcgetCollectionBreadcrumbs-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Collection/rpcgetRootCollectionPermissions-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Collection/rpclistCollectionAccessBindings-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Collection/rpcmoveCollections-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Collection/rpcupdateCollection-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Collection/rpcupdateCollectionAccessBindings-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Connection/rpcdeleteConnection-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Connection/rpcupdateConnection-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Dashboard/index.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Dashboard/rpccreateDashboard-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Dataset/index.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Dataset/rpccreateDataset-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Dataset/rpcdeleteDataset-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Dataset/rpcupdateDataset-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Dataset/rpcvalidateDataset-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Editor/rpcdeleteEditorChart-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/EmbeddingSecrets/index.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/EmbeddingSecrets/rpccreateEmbeddingSecret-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/EmbeddingSecrets/rpcdeleteEmbeddingSecret-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/EmbeddingSecrets/rpcgetEmbeddingSecret-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/EmbeddingSecrets/rpclistEmbeddingSecrets-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Embeds/index.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Embeds/rpccreateEmbed-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Embeds/rpcdeleteEmbed-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Embeds/rpclistEmbeds-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Embeds/rpcupdateEmbed-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Entries/index.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Entries/rpcgetEntriesPermissions-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Entries/rpcgetEntriesRelations-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Entries/rpcrenameEntry-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/EntryLock/rpccreateEntryLock-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/EntryLock/rpcdeleteEntryLock-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Folder/rpccreateFolder-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Folder/rpcdlsSuggest-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Folder/rpcgetPermissions-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Folder/rpcmodifyPermissions-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Folder/rpcmoveFolderEntry-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/HtmlPages/index.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Licensing/rpcassignLicenses-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Licensing/rpcgetLicenses-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Licensing/rpcgetLicensesLimit-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Navigation/index.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Navigation/rpcgetEntries-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Navigation/rpclistDirectory-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Permissions/index.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Permissions/rpcgetPermissionsBulk-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/QL/index.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/QL/rpcdeleteQLChart-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Reports/index.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Reports/rpccreateReport-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Reports/rpcupdateReport-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/SharedEntry/index.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/SharedEntry/rpclistSharedEntryAccessBindings-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Workbook/index.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Workbook/rpccreateWorkbook-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Workbook/rpcdeleteWorkbooks-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Workbook/rpcgetWorkbook-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Workbook/rpcgetWorkbookEntries-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Workbook/rpcgetWorkbooksByIds-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Workbook/rpclistWorkbookAccessBindings-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/Workbook/rpcupdateWorkbookAccessBindings-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/WorkbookExport/index.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/WorkbookExport/rpcgetWorkbookExportStatus-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/WorkbookExport/rpcstartWorkbookExport-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/WorkbookImport/index.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/WorkbookImport/rpcgetWorkbookImportStatus-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/WorkbookImport/rpcstartWorkbookImport-post.md
- https://docs.yandex.cloud/ru/ru/datalens/api-ref/index.md
- https://docs.yandex.cloud/ru/ru/datalens/concepts/maillists.md
- https://docs.yandex.cloud/ru/ru/datalens/release-notes/2606.md
- https://docs.yandex.cloud/ru/ru/datalens/settings/deleted-objects.md
- https://docs.yandex.cloud/ru/ru/datalens/visualization-ref/funnel.md

## Feature Policy Matrix

| Cluster ID | Classification | MCP surface | Server decision |
| --- | --- | --- | --- |
| `api_versioning` | `supported` | DataLens API client OpenAPI contract | Use the required x-dl-api-version value from the compiled OpenAPI contract for every call. |
| `api_changelog` | `supported` | request compiler and read-only RPC validation | Validate getEntries with arrays, pageToken, and ignoreSharedEntries semantics from the current contract. |
| `release_notes_2605` | `read_only` | dl_reference and feature policy | Index the release note as capability context without inferring new API routes. |
| `release_notes_2606` | `read_only` | dl_reference and feature policy | Index the release note as current capability context without inferring undocumented API writes. |
| `html_pages_lifecycle` | `supported` | html_page lifecycle planners, Safe Apply, readback, and local sandbox validator | Use create/get/update HTML Page methods through the ordinary guarded lifecycle. |
| `table_column_alignment` | `guarded_plan_only` | Wizard table and pivot payload planning | Preserve current per-column alignment and use only documented auto, left, center, or right values. |
| `dashboard_margins` | `guarded_plan_only` | dashboard payload preflight and safe apply | Preserve current dashboard margin fields and allow guarded save plans; do not strip unknown style fields. |
| `dashboard_widget_background` | `guarded_plan_only` | dashboard payload preflight and relation/layout validation | Preserve widget background settings; generate only when an explicit dashboard layout plan owns the widget. |
| `dashboard_rounding` | `guarded_plan_only` | dashboard payload preflight | Preserve rounding fields and keep decorative chart-body rounding out of Editor payloads. |
| `dashboard_background` | `guarded_plan_only` | dashboard payload preflight | Preserve dashboard background settings through safe apply. |
| `dashboard_hide_tabs` | `guarded_plan_only` | dashboard tab update planner | Preserve hide-tabs settings and do not infer tab visibility from local templates. |
| `dashboard_tabs` | `guarded_plan_only` | dl_plan_dashboard_tab_update | Append/replace tabs only through fresh-read guarded plans. |
| `dashboard_title` | `guarded_plan_only` | dashboard native title/hint policy | Dashboard metadata renders titles and hints except narrative Markdown widgets. |
| `dashboard_contents` | `guarded_plan_only` | dashboard layout validation | Treat contents widgets as dashboard structure; preserve through readback and safe apply. |
| `dashboard_ai_widget` | `unsupported_explicit` | reference and preservation only | Do not create AI widgets from MCP; preserve unknown AI widget payloads on fresh-read update. |
| `dashboard_ai_reference_tab` | `unsupported_explicit` | reference and preservation only | Do not create AI/reference tabs from MCP; preserve existing fields when updating other tabs. |
| `workbook_access_basic` | `unsupported_explicit` | reference only | Use DataLens or Yandex Cloud access management for workbook permission changes. |
| `workbook_access_advanced` | `unsupported_explicit` | reference only | Advanced access changes are outside this MCP server. |
| `embedded_objects` | `read_only` | dl_reference and object reads | Embedding docs are retained as reference; create/update embed routes are unsupported unless separately implemented. |
| `roles` | `read_only` | dl_reference | Roles are used for operator guidance and sanitized diagnostics. |
| `editor_methods` | `supported` | Advanced Editor validator and bundle generator | Supported methods feed the Editor runtime allowlist. |
| `editor_identity_methods` | `supported` | Editor runtime allowlist and reference guidance | Allow getUserId and getUserLogin while keeping authorization server-side. |
| `editor_parameter_semantics` | `supported` | Editor runtime contracts and selector validation | Treat initial params as static and selector-driven changes as dynamic runtime input. |
| `custom_theme_variables` | `guarded_plan_only` | Editor visual contracts and dashboard style preservation | Require light and dark values for custom variables and preserve contrast fallback behavior. |
| `selector_override_semantics` | `guarded_plan_only` | selector contract and data validation | Model same-field override, empty selection, and double-filter duplication explicitly. |
| `dashboard_runtime_settings` | `guarded_plan_only` | dashboard composition and payload preservation | Preserve and validate auto-refresh, load priority, pinned selector area, and mobile ordering. |
| `dataset_data_preview` | `supported` | typed internal getDatasetData route | Validate dataset field GUIDs, filters, sorting, limits, and deterministic paging before the API call. |
| `api_reference_relocation` | `read_only` | docs and OpenAPI semantic reconciliation | Resolve current api-ref tag paths without treating a URL relocation as a breaking API change. |
| `editor_tabs` | `supported` | Advanced Editor bundle generator | Generated payloads use current tab contracts for sources, params, prepare, and config. |
| `editor_sources` | `supported` | Editor source validators and SQL diagnostics | Generated source SQL is statically linted and tied to source artifacts. |
| `editor_code_helper` | `read_only` | dl_reference | AI helper docs are reference-only for authoring guidance. |
| `editor_widgets_advanced` | `supported` | editor_advanced route | Advanced widgets use the supported custom chart route. |
| `editor_widgets_gravity_ui` | `unsupported_explicit` | dl_reference | Gravity UI Charts remain documented-reference only under local route policy. |
| `editor_cross_filtration` | `guarded_plan_only` | selector and relation planning | Cross-filtration informs selector wiring and relation validation. |
| `editor_notifications` | `supported` | Advanced Editor validator | Notification APIs are allowed only where current Editor runtime allows them. |
| `visual_table` | `supported` | wizard_native flatTable/pivotTable and specialized table validators | Ordinary flat and pivot tables use Wizard; grouped/pinned capability gaps use the specialized Editor table route. |
| `visual_indicator` | `supported` | VisualDecisionEngine and wizard_native metric | Indicator/KPI requires explicit metric semantics and comparator policy. |
| `visual_bar` | `supported` | VisualDecisionEngine and wizard_native bar/column routes | Bar charts are selected by task, data shape, cardinality, and metric semantics. |
| `visual_line` | `supported` | VisualDecisionEngine and wizard_native line route | Line charts require time/ordered data evidence. |
| `visual_area` | `supported` | VisualDecisionEngine and wizard_native area route | Area charts require additive semantics and appropriate series count. |
| `visual_normalized_area` | `supported` | VisualDecisionEngine and wizard_native area100p route | Normalized area is selected only for part-to-whole over time semantics. |
| `visual_pie_ring` | `supported` | VisualDecisionEngine and wizard_native pie/donut routes | Pie/ring remain available only for small-cardinality part-to-whole tasks. |
| `visual_heatmap` | `supported` | VisualDecisionEngine and editor_advanced route | Heat maps require two-dimensional categorical/date grid evidence. |
| `visual_map` | `guarded_plan_only` | wizard_native route with geolayer visualization | Maps use the Wizard-first geolayer contract and require validated geo evidence. |
| `visual_combined` | `supported` | VisualDecisionEngine and wizard_native combined-chart route | Combined charts require explicit axis/metric compatibility. |
| `visual_choropleth` | `guarded_plan_only` | wizard_native route with geolayer visualization | Choropleth uses the validated Wizard geolayer planning contract. |
| `visual_funnel` | `supported` | VisualDecisionEngine and wizard_native funnel route | New funnel_snapshot charts default to Wizard visualization id funnel; existing charts keep their saved technology. |
| `dataset_cache_invalidation` | `read_only` | dl_reference and dataset diagnostics | Cache invalidation docs are reference-only unless a validated API method is present. |
| `dataset_data_model` | `supported` | dataset planners and guarded update validators | Dataset field/model changes are represented inside dataset payloads. |
| `dataset_versioning_drafts` | `unsupported_explicit` | dl_reference and dataset request validation | Explain draft/current-version behavior but do not invent draft or promotion request fields. |
| `dashboard_trends_preview` | `read_only` | dl_reference and browser QA guidance | Treat preview trends as temporary dashboard UI state, not as a persisted chart/dashboard payload. |
| `audit_entry_scopes` | `read_only` | read-only inventory and audit response projection | Preserve compute as inventory-only and artifact as an audit-only scope value. |
| `datalens_limits` | `read_only` | dl_reference and validators | Limits inform budgets and warnings. |
| `chart_inspector` | `import_only` | dl_diagnose performance evidence | Inspector/HAR evidence may be imported; timings are not fabricated. |
| `troubleshooting_errors` | `supported` | dl_classify_source_error and SQL diagnostics | Known errors feed structured classifier and remediation output. |

## Unsupported Or Reference-Only Decisions

- `release_notes_2605`: StarRocks, mailings, shared objects, roles, cache invalidation, and hidden tabs do not enable guessed mutations.
- `release_notes_2606`: New UI capabilities remain read-only context until an OpenAPI method and guarded lifecycle are verified.
- `dashboard_ai_widget`: Unsupported route returns explicit policy instead of a guessed payload.
- `dashboard_ai_reference_tab`: Unsupported route remains explicit and tested.
- `workbook_access_basic`: Permission mutation is outside the MCP route contract.
- `workbook_access_advanced`: Permission mutation is outside the MCP route contract.
- `embedded_objects`: No embedding secret or embed write route is exposed by default.
- `roles`: Role docs do not enable permission mutation.
- `api_reference_relocation`: Method, path, security, and required-request changes remain blockers; documentation relocation alone is advisory.
- `editor_code_helper`: MCP does not depend on DataLens UI AI behavior.
- `editor_widgets_gravity_ui`: No Gravity UI chart creation route is added.
- `dataset_cache_invalidation`: No cache mutation route is guessed.
- `dataset_versioning_drafts`: Ordinary updateDataset is not treated as draft promotion; requests need exact API evidence before mutation.
- `dashboard_trends_preview`: Preview is dashboard-only, is not saved, and is unavailable in embedded dashboards.
- `audit_entry_scopes`: Neither scope enables a guessed direct reader or lifecycle route; artifact is not a generic MCP object type.
- `datalens_limits`: Limit docs do not add new write routes.
- `chart_inspector`: Missing inspector evidence is reported as timing_unavailable.

</details>
