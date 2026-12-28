---
name: datalens-dataset-wizard
description: Use when creating, updating, validating, or previewing DataLens datasets and native Wizard charts. Not for metadata-only reads, cloud identity lookup, standalone HTML, or independent SDK scripting.
---

# DataLens Dataset and Wizard

For an imported CSV, XLSX or spreadsheet check [file and source readiness](../datalens-inspect/references/connection-files.md) before binding it. For built-in parameters or categories hidden by filters follow [system parameters and manual category values](references/context-and-categories.md).

Use the [active contract](../datalens-inspect/references/installation-and-sdk.md#choose-the-active-contract) for the exact Dataset or Wizard operation. For an indicator, check `visualization="indicator"` and its `metricComparison` settings before choosing [the comparison period and direction](references/dataset-wizard-contracts.md#seven-days-or-a-calendar-week). If the requested comparison is unavailable, preserve the request and explain the gap. Never silently remove the comparison or switch chart technology.

For new chart sets and requested color changes, resolve the [shared color plan](../datalens-dashboard/references/decision-quality.md#shared-color-plan) against GUIDs and the full authorized domain. Use null for automatic selection. Keep manual colors and report any contrast issues. [Match the legend to the plotted series](references/dataset-wizard-contracts.md#series-and-legends). Count horizontal bar measures on `x` and column measures on `y`. Inspect `mountedColors` on the saved chart and verify marks and their labels after filtering in both themes.

For maps, combined charts and Wizard copies, check [layer IDs and source bindings](references/dataset-wizard-contracts.md#layers-and-field-assignments). See [chart-local fields and styling](references/dataset-wizard-contracts.md#chart-local-fields-and-styling) for formulas, read-only files, series and axis precision. Follow [widget copy and calendars](../datalens-dashboard/references/decision-quality.md#widget-copy-and-calendars) for business labels, date ranges, MTD and YTD.

Work from the exact dashboard project/subproject. A description-only edit needs a narrow patch and saved readback. Field, formula, filter or source changes also need applicable field validation and bounded data preview; JSON alone cannot prove metric meaning. Use [Dataset/Wizard contracts](references/dataset-wizard-contracts.md) for typed drafts, field roles, preview and revision-safe updates. Use current field GUIDs; ambiguous labels cannot identify fields. Preserve dataset-global versus chart-local fields, calculation levels, field order and the existing object's technology. Choose technology and source using the [project-first order](../datalens-inspect/SKILL.md#technology-and-source-selection); a JavaScript request alone does not exclude an existing Dataset.

For a SQL-backed Dataset, review `warnings` from `dl_editor_validate` and provider validation. Verify [join keys](../datalens-sql/references/results.md#join-keys-and-query-cost) and the source grain before trusting a total. For new or rebuilt ClickHouse tabs, [prepare optional lookups and grouping controls](references/lookup-projection.md#grouping-controls) with `dl_editor_validate`, `prepare_queries=true` and an absolute private `output_dir`. Supply `wizard_groupings` only for confirmed closed lists. For `wizard_shared_source_cost`, [compare lists and unaffected charts](references/lookup-projection.md#measure-the-cost-for-other-widgets) before choosing a candidate for the whole tab. For [SQL sources on one connection](references/dataset-wizard-contracts.md#two-sql-sources-in-one-dataset), bind direct fields by alias, preserve the explicit `required` flag and check totals with and without the lookup. For a [parameterized dimension](references/conditional-join.md), follow hidden formulas across every CASE branch. Check the actual SQL for the direct field, each choice and reset.

For a new metric or upstream-dependent field, first follow [current source readiness](references/dataset-wizard-contracts.md#current-source-readiness). A merged change or green CI does not prove that this connection exposes the field or data. Complete independent authorized edits while naming the dependent remainder.

Typed Wizard drafts share the recipe profile. Pass `wizard.project_root` for local overrides and `wizard.presentation` only for explicit exceptions. Set `wizard.family` to keep a chosen family. Use full `dataset_fields` for local validation. For exact copies check `wizard.expected_sources`. Labels are actual measure roles, grids default off (including y2), and titles belong in Dashboard widgets. Supported grid overrides need no justification. The default palette resolves collisions deterministically and flags large sets. Use `measure_colors` keyed by GUID to keep series stable across filters and periods. Default single-series bars use one color and category labels. Chart descriptions are not widget hints.

For comparisons, check [series, labels and tooltips](references/dataset-wizard-contracts.md#series-and-legends). A returned value cannot confirm a visible funnel stage or a bar beside its target. Check the published view, including the unit, the legend and a hover.

For a Wizard `flat_table`, [check whether totals repeat the only row](references/dataset-wizard-contracts.md#flat-table-totals). Use the actual column and sort roles and preserve explicit settings. Check the last page, including exact multiples of its size. With a measure filter or a null check on a calculated dimension, [verify detail rows and totals at each source grain](references/dataset-wizard-contracts.md#when-a-filter-changes-the-total) in the published result and the rendered table.

In Cloud and Enterprise v3, [keep a filter-only rank out of labels and formats](references/dataset-wizard-contracts.md#hidden-rank-filters). Format a measure only where it appears. Check each `dl_editor_validate` item by `client_ref`, including valid charts in a mixed batch.

Before [removing a lookup](references/conditional-join.md#removing-a-lookup), trace its consumers. Keep the GUIDs of retained measures and dimensions. Check formulas and dependency metadata in the same preview.

For a parameterized source, [check both template settings, native dates and constrained strings](references/dataset-wizard-contracts.md#constrained-source-parameters). Preserve existing native lists including non-ASCII values. Verify each parameter independently, together and after reset in every affected widget view. For a [window measure with date parameters](references/window-date-parameters.md), verify the chart execution even when the Dataset preview succeeds.

A new `dataset` draft keeps `object_type`, `name` and `client_ref` at its root; `connection_id`, source and fields belong inside `dataset`. Use typed public operations; the backend compiles against its pinned SDK. Measure Names and Measure Values are chart technical fields, not physical columns.

Follow [authorized scope and delivery](../datalens-dashboard/references/authorized-scope.md). Load [visualization decisions](../datalens-dashboard/references/decision-quality.md) only for the relevant semantic choice. Preview establishes bounded data evidence; provider acceptance and rendered results require their own checks.

Route placement to `datalens-dashboard`, JavaScript variants to `datalens-editor`, metadata or RLS identity lookup to `datalens-inspect`, and backup/cleanup to `datalens-maintenance`.

For unknown effects follow [repeat-effect recovery](../datalens-dashboard/references/authorized-scope.md#unknown-outcomes-and-repeat-effects): only proven non-application or separate informed repeat authorization permits another attempt. Failed reconciliation, absent inventory and a new operation_id do not make a retry safe.

Treat `write_verified`, `dataset_validation`, bounded data preview and Browser
rendering as separate evidence. An invalid saved Dataset is not task success;
metadata-only repairs may preserve pre-existing invalid state, but newly changed
fields must pass prospective title/GUID validation before a batch writes. If a
required upstream field is not exposed, finish independent metadata work and mark
the dependent part blocked; do not wait for a merge or substitute a source.

For changed metrics and controls, use [checks by change](../datalens-dashboard/references/decision-quality.md#checks-by-change). Compare a known source slice before and after filtering, then restore the initial state. Keep native chart settings and any deliberate overrides.

For branch, revision, extract, formula and performance questions use [data evidence and analytical checks](references/dataset-wizard-contracts.md#choosing-data-evidence). Check `dl_capabilities` before relying on native comparisons, line settings, overlap, totals or connector-specific functionality. Preserve unrecognized fields and user calculations when adjusting style.
