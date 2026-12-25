# Authoring property consumers

Recipe output is accepted only when the named consumer applies the property. A value merely present in `visual_contract` is not runtime proof.

| Property | Applying consumer | Observable check |
| --- | --- | --- |
| `bindings.template` | Packaged layout and corresponding recipe renderer | The same template survives a connection change. Altered compiled tabs fail revalidation. |
| Dataset `row_fields` | Saved field readback, projected Sources and Prepare | Required roles resolve by GUID and title. Unknown and missing roles fail before a write. |
| `calendar_window` | Independent daily KPI calculation | Compare selected and prior ranges, leap days, ISO week-years and incomplete coverage. |
| `date.step_parameter` | Shared selector and time-series aggregation | Change the step once and verify each bound chart, its unit and totals. |
| `date.source_grain` | Calendar coverage and allowed selector options | Compare both period ends in the tooltip and export. Keep supplied partial ranges and reject steps that split totals. |
| Source timestamps | `source_status` | Keep the business cutoff separate from the verified time and kind of update. |
| Object name | SDK create/update metadata | Saved object metadata contains the requested name. |
| Visible title and owner | Dashboard widget, Wizard title, or Editor renderer | The title appears exactly once at the selected owner. |
| Hint | Dashboard nested chart-tab `enableHint` and `hint`; explicit body exceptions use Editor renderer | Hover opens the requested explanatory content. |
| Tooltip | Wizard datum tooltip or Editor `tooltip.renderer` | Hover contains the bound metric, unit, periods, value and comparison limitations. |
| Labels, precision, unit and sign | Wizard role/format settings or Editor formatter | Rendered labels resolve concrete formatting; `from_field` is not left unresolved. |
| Gridlines, ticks and zero baseline | Wizard chart settings | Saved settings and rendered axes match the selected family. |
| Legend | Wizard series settings or Editor renderer | Only the configured, visible semantic items appear in configured order. |
| Comparison | Dataset fields/source prepare plus family renderer | Method, current/previous boundaries, cutoff, missing values and delta kind remain distinct. |
| Table structure | Wizard table settings or Editor table renderer | Column order/widths, sticky headers/edges, totals and internal scrolling are rendered. |
| Theme and geometry | DataLens theme tokens, dashboard widget geometry and renderer viewport | Check the actual light and dark surfaces. Preserve saved widget size during narrow updates. |
| Automatic and explicit colors | Wizard color bindings, Editor renderers and the shared color plan | Automatic marks reach 3:1 on the two reference backgrounds. Keep explicit colors, check both readings and verify actual text against its immediate background. |
| KPI slots and value size | Effective template, source plan and KPI renderer | Check that only requested queries run and the longest signed value fits under the shared `presentation.kpi.max_value_size_px` limit. |
| Selector semantics | Native SDK group members or external Editor params and dashboard bindings | Default, empty/clear, select-all and every declared consumer use the same parameter. |

The [recipe implementation matrix](datalens/template_family_implementation_matrix.md)
lists the actual registry bindings and technology for each family. Use `cross_tab_totals`
for a native Wizard pivot where its properties are sufficient. Always preserve the
existing technology when editing.

Static renderer tests prove property application in the packaged function. Provider save/readback, Dataset/source execution and Browser rendering are separate evidence levels.

## Effective contract

Profile version 2 normalizes `title` to `visible_title` per input layer. Precedence
is family, reference, common policy, user, project, explicit. Old references do
not reinstate internal headers or grids; explicitly configured installations keep
their choices. Generic family metadata cannot override common presentation rules.
Personal migrations are narrow, backed up and never performed during MCP startup.

Recipes and direct typed Wizard/Dashboard builders consume this resolver. Wizard
labels use actual roles; formatting uses `measure_format`. Grids are off on x/y/y2;
supported explicit overrides remain valid without a reason. A single categorical bar is
monochrome, so filtering cannot reassign category colors. Multi-measure colors are
GUID keyed, with deterministic collision resolution and an advisory beyond the palette; supply `measure_colors` for
semantic roles. Period-series renderer colors come from bound series, not position.

New chart placement enables hints only when explanatory text is supplied. New recipe source is checked
against its compiled presentation before batch dispatch, and local Dashboard
validation runs the SDK converter. Wizard drafts with `dataset_fields` also run
the actual local SDK converter; without that readback, field/type validity remains
a scoped server preflight read before the first batch write. Pure local validation
never needs a provider call. Existing raw imports and narrow updates retain their separate
preservation validation. No extra save or automatic restyle is performed.

For Wizard v3 the serialized palette uses visible series names. The authoring keys remain GUIDs. When setting a series title, check the new legend item and its color after applying a filter. A chart-local field goes into the chart's source updates and must leave the observed dataset unchanged. Validate the [local field and style contract](../skills/datalens-dataset-wizard/references/dataset-wizard-contracts.md#chart-local-fields-and-styling) before saving.

## Dataset weekly source semantics

The `weekly_totals_table` Dataset shortcut reads aggregation from the selected metric's Dataset field readback and/or `metric.aggregation`. It sums group/date rows into ISO weeks only when the known aggregations are `sum` or `count`; conflicting or unknown aggregation (including `none`) is rejected. `metric.additive: true` alone does not establish aggregation, and cannot override an average, ratio or distinct count. A Dataset query must represent the intended group/date partitions: additive totals do not deduplicate overlapping source populations.

For averages, ratios and distinct counts, supply an explicit `source` transform or `prepared_data` with `rows[].total`, `total_values` and `grand_total` computed at the source's proper grain. An explicit prepared result takes precedence over the Dataset shortcut even when `dataset_id` is retained as context. For example, 8/10 and 18/20 require a combined ratio of 26/30; neither adding percentages nor averaging those ratios gives the correct total. Supplied totals remain unchanged.

Explicit null, absent metric values and empty/whitespace strings stay unknown. Any unknown component makes the corresponding weekly cell and row/column/grand total null, rendered as a dash. Actual numeric zero remains zero. Missing group/week combinations default to null; `rows[].value_states` distinguishes `missing`, `unknown` and `value`. For count measures only, `metric.missing_combinations: "zero"` declares absent combinations to be zero, while explicit unknowns still propagate. The default policy is `"unknown"`. Weeks are drawn from the returned rows, not an invented calendar range.

Dataset parameters accept a scalar or singleton array, normalized to one string value in `{id, value}`. Numeric zero and boolean false become `"0"` and `"false"`. Null, undefined, empty string and empty/cleared arrays omit the parameter; omitted parameters use the Dataset's own behavior. Multiple nonempty values are rejected because this binding does not support multivalue Dataset parameters. Selector filters keep their separate `where` contract and clear policy.

Weekly and matrix Dataset shortcuts request one extra row to detect bounded overflow. At the provider maximum, a full-cap result remains conservatively incomplete. Incomplete sources expose no grand total and render an explicit incomplete message; exactly the requested count is complete when the extra-row probe finds no overflow. Backup manifests separately report file creation, target revision and content coverage; snapshots are not verified restores.
