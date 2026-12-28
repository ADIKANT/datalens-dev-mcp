---
name: datalens-editor
description: Use when authoring or diagnosing DataLens JavaScript Editor table, Gravity, Advanced, Markdown, selector charts, or HTML inside an Editor chart. Not for standalone HTML Pages, native Wizard charts, or independent SDK scripts.
---

# DataLens Editor

Use [technology and source selection](../datalens-inspect/SKILL.md#technology-and-source-selection) first. For an existing chart, go directly to [targeted edits](#targeted-edits) unless the user requests a redesign.

For **every visual change**, including a copied or hand-edited renderer, keep the widget responsive and its controls usable. Record the initial view, make it narrower, select a series or change a mode if available, resize again, then restore the initial view. Check both edges, visible values and real pointer targets at each step. Follow the [resize and interaction checks](references/javascript.md#layout-checks-for-custom-editor-charts) even if validation is clean. A previous chart carries its own code after a plugin upgrade.

For a version-sensitive edit, check the [active contract](../datalens-inspect/references/installation-and-sdk.md#choose-the-active-contract) for the actual Editor method and `editor_variant`. Use only supported tabs. If validation returns `editor_contract_unavailable`, check `dl_capabilities(method="createEditorChart", editor_variant=...)` and the selected schema before editing any tab. A control can work without raw chart output. Keep its behavior and follow the [chart query checks](../datalens-inspect/references/direct-reads.md#installation-and-data-evidence).

## New charts and redesigns

Start with the installed [template catalog](references/templates.md). Read `dl_authoring_defaults().editor_templates` once, then read `structuredContent.recipe_contract` from `dl_authoring_defaults(family=recipe_id)` once per selected family. Use the exact `bindings.template` name in `dl_compile_recipe`. Keep the packaged layout, legend, labels, hover, export, theme and empty states. Change the data, field roles, metric semantics, parameter values and business copy. Prefer a saved Dataset and `row_fields` when supported. If JavaScript is needed, confine it to the verified source and the data transform.

Read `recipe_contract.render_check` for the family and inspect the returned `placement`. Mark fixed examples in the widget hint when `source_kind="prepared"`. Map selector consumers to the actual dashboard items. Check both [calendar boundaries](references/templates.md#calendar-and-comparison) and at least one excluded chart through selection and reset.

Reuse the same selection for equivalent widgets. A layout change needs an explicit user request. When a required behavior has no matching template, identify the exact gap and preserve the closest supported structure. Never silently replace a chart with handwritten rendering code. These rules apply after choosing the technology and leave small updates to existing objects on the narrow edit path.

Use the dashboard's [shared color plan](../datalens-dashboard/references/decision-quality.md#shared-color-plan) in generated and custom charts. For categorical `period_series`, set `color_plan.series_dimension`. For custom code key color lookup by stable identity before filtering. Check [text and marks](references/templates.md#check-the-rendered-result) separately on both themes. Keep the key beside the controls and check narrow layouts. Follow [compact figures](../datalens-dashboard/references/decision-quality.md#reading-order-and-compact-figures).

Apply [widget copy and calendars](../datalens-dashboard/references/decision-quality.md#widget-copy-and-calendars) to visible text and time windows. Test both direct calendar input and a link carrying the same date interval. For dense matrices keep row labels visible while moving through columns. Check narrow layouts after switching series and clearing a selection.

## Targeted edits

For a known Editor, start with that target's current identity, parent and subtype/renderer; no workbook-wide inventory is needed. Use inventory when selecting an unknown target or discovering a suitable existing example. If that evidence is insufficient, inspect the business workspace's root navigation and only relevant project `AGENTS.md`/`CONTEXT.md` files; confirm a candidate's live ID and type. A Wizard-only project does not establish that Editor is unavailable. For authorized creation, use a supported recipe or example in the requested workbook, remapping aliases and dependencies to authorized objects or read-only sources. Dependencies do not expand mutation scope.

Work from the exact dashboard project/subproject. For a single-tab edit, read that target in full, patch only the requested tab, and verify the changed behavior; do not recompile the entire chart or traverse its workbook. Read [Editor authoring](references/editor-authoring.md) for the actual runtime variant (`table_node`, `d3_node`, `advanced-chart_node`, `markdown_node` or `control_node`). Preserve that technology, untouched tabs, Meta aliases and source bindings. Diagnose missing aliases, upstream errors and valid empty results separately.

## Compilation and verification

For new or rebuilt ClickHouse charts and external selectors, [prepare queries](references/editor-authoring.md#prepare-chart-queries) with `dl_editor_validate`, `drafts`, `prepare_queries=true` and a private absolute `output_dir`. Check [each group's lists](references/editor-authoring.md#external-clickhouse-lists). Review the returned drafts together before creation. A `trial_reference` needs separate measurements.

For interactions and data export, verify [client activities and empty slices](references/javascript.md#client-activities-and-empty-slices). A missing export can affect `dl_chart_data` even when the widget renders.

Each `dl_compile_recipe` call creates a separate private directory under the selected output root. Give each chart a unique `client_ref`. Pass the returned `draft_reference` unchanged to validation and creation. For an update combine both `artifact_path` and `artifact_sha256` with the exact target identity and fresh saved revision. On a digest mismatch inspect the change and rebuild from the reviewed inputs.

For a small edit to one existing tab, use its observed contents. Reuse the packaged renderers. New KPI, period and table recipes use the widget's title and hint. Supply the calculation in `bindings.hint` and carry it into the placement. Keep business labels, units and source IDs in bindings or project overrides.

Choose the named KPI template that matches the intended comparison and sparkline. Its slots take precedence over inherited defaults. Verify the effective queries before saving.

For a new calendar KPI, start with `placement.suggested_height` from `dl_compile_recipe`. [Check both dates and the trend](references/templates.md#check-the-rendered-result) in the space below the widget title. Preserve existing placements unless the task includes resizing.

`dl_editor_validate` checks static tabs, aliases and runtime restrictions. Review warnings for [row coverage](references/metric-examples.md#row-coverage) and [join keys](../datalens-sql/references/results.md#join-keys-and-query-cost). For a shared step, [validate the selector and all its consumers together](references/templates.md#one-selector-for-two-charts). Verify [observable behavior](../datalens-dashboard/references/decision-quality.md#checks-by-change) with the actual data and a read-only Browser. HTML generated inside an Editor/table cell follows that Editor contract; standalone Page CSP and host messaging do not apply.

For period-series recipes, comparison must apply to the series: `comparison.enabled=false` disables it; an explicit `true` retains an unavailable state when previous data are missing. `legend.mode=hidden` hides the legend. Scope optional `tooltip.hide_null`, `tooltip.hide_zero_multi` and `legend.hide_empty_series` to the requested presentation; they do not change Dataset rows or share denominators. Follow the project's accepted profile and [visualization decisions](../datalens-dashboard/references/decision-quality.md); existing-tab changes still use a narrow patch.

Follow [authorized scope and delivery](../datalens-dashboard/references/authorized-scope.md) and, for a visual/semantic change, the relevant [visualization decision](../datalens-dashboard/references/decision-quality.md). Route Wizard to `datalens-dataset-wizard`, placement to `datalens-dashboard`, discovery to `datalens-inspect`, and standalone Page/backup/cleanup to `datalens-maintenance`.

For source changes, use the effective presentation to identify active consumers. Period KPI comparison/sparkline flags determine previous-total/trend queries; value-only needs only the current aggregate. Other explicit per-alias Dataset projections use `dataset_source` in the same recipe compiler. Inspect `summary.source_plan`, actual DataSetData/SQL and results at the same grain. Projection does not prove reduced inner SQL cost. Follow [query needs and portable presentation](references/editor-authoring.md#explicit-dataset-query-needs); preserve custom source code and metadata-only edit paths.

For unknown effects follow [repeat-effect recovery](../datalens-dashboard/references/authorized-scope.md#unknown-outcomes-and-repeat-effects): only proven non-application or separate informed repeat authorization permits another attempt. Failed reconciliation, absent inventory and a new operation_id do not make a retry safe.

For a recipe argument failure, repair the single example from its field path and
allowed keys before compiling the batch. Do not fan out the same unsupported
`presentation/colors` field. Keep custom Sources/Prepare on narrow tab or metadata
edits; compiler success does not establish source data or rendered correctness.

For new or changed code read [JavaScript and SQL conventions](references/javascript.md). Keep nontrivial comments in Russian. Retain unchanged tabs byte for byte. For tables, matrices, heatmaps, scatter or timelines use the corresponding [specialized checks](references/javascript.md#specialized-views). Check the active variant before using `activities` or raw data export.
