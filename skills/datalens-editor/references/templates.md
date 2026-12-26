# Named JavaScript templates

Use these defaults after selecting Editor for a new chart. A small edit to an existing chart keeps its actual subtype, original tabs and manual changes. An explicit request for a different layout can override the relevant choice. For an unsupported requirement explain the specific gap before departing from a template. Preserve the established technology and scope.

## Select and compile

For `dl_editor_validate` on Editor drafts omit `destination` and `output_dir`. Those two arguments request serialization for typed dashboards or v3 Wizard charts. `dl_compile_recipe` has its own optional `output_dir` for the Editor artifact.

1. From the exact dashboard project call `dl_authoring_defaults()`. Its `editor_templates` maps recipe IDs to names. Use `project_root` for the project profile. Read `dl_authoring_defaults(family=recipe_id)` once per chosen family. The text lists template names. Use `structuredContent.recipe_contract` for the schema and examples. Use `templates[name].bindings` as a synthetic example and `bindings_schema` for the actual arguments. The installed catalog is authoritative.
2. Call `dl_compile_recipe` with the recipe ID, `bindings.template`, an actual metric or object name, a specific hint, a unique `client_ref` and one data route. For related charts use the same approved palette. Keep the packaged rendering code intact. Inspect `summary.template`, `summary.source_plan` and `placement`. Fix a contract error at the reported path and compile again.
3. Keep the returned `draft_reference` intact, including its hash. By default the private `draft.json` contains the complete code. Choose `output_dir` for a separate export with `renderer.js`. Each compile owns a new directory. Validate selectors and their consumers together with `dl_editor_validate(drafts=[...])`. Reuse the references for authorized creation. For a redesign pass both `artifact_path` and `artifact_sha256` with the exact identity and fresh saved revision in `dl_object_update`. Preserve title and hint ownership.
4. Verify the saved data and code, then check the actual layout, controls, empty selections, signed changes, tooltips and export. In a narrow widget, read both comparison columns, the period next to a pinned total and the final destination of a flow. If scrolling separates values needed together, [reconsider the placement](../../datalens-dashboard/references/report-decisions.md#choose-the-first-screen) within the requested scope. Check the published revision separately when publication is in scope. A synthetic example only tests local behavior.

## Check the rendered result

Read `recipe_contract.render_check` and apply the [resize and interaction checks](javascript.md#layout-checks-for-custom-editor-charts). `visual_review_required` is a reminder. Select the matching case for the active template and settings.

- Read [scale and interaction rules](javascript.md#scale-comparison-and-interaction) for time series, grouped bars, tables and heatmaps. For a single metric across two years, use one series, years as categories below the bars and a visible metric title. Omit the redundant legend. For several periods and comparable series, keep one short key per series. When the measure changes, update the title and the units together.
- Place the share heading above the ends of horizontal bars. Align the adjacent count heading with its numeric column. Explain coordinate axes with the entity, unit and direction, for example `Северная широта завода, °`. Check readability at the narrowest size.
- For a table pass `row_count` for visible body rows before expansion when known. Start from `placement.suggested_height` in grid rows. Eight or more columns initially reserve at least twelve rows. Verify the actual header, summary, body and footer in the dashboard. In expanded details separate labels and values with a layout gap. Use signal colors only with a known direction, keep the sign and use neutral ink otherwise.

- In `period_series`, tag an actual target as `role="target"`. Only a complete, constant line gets one reference value. If two levels look equal at the displayed precision, keep both keys and compare their exact values on hover. Try each key, resize while focused and restore all series. Confirm the full extent and both numbers in a paired category.
- In a grouped or normalized chart, pick a series, then pick it again to restore all. For `normalized-column` order periods in the source, send one observed amount per period and series and check a zero total separately from a missing part. If one contribution is 25 of 100, focusing it must still show 25%. Use `stacked-100` for horizontal comparisons. Check the original numbers in the export.
- Select a pie or donut row and restore from its sector. Keep the amount separate from the name and the share clear of narrow wedges. Change a treemap from blocks to the full list, read the smallest category, resize and return. Check which measure controls area and whether color carries a second measure. In Sankey, highlight and restore a flow without changing its width. On grouped scatter or bubble plots check that focus keeps both numeric domains and the size scale.

- Start with the [shared color plan](../../datalens-dashboard/references/decision-quality.md#shared-color-plan). Use an automatic hue for an unassigned mark. Keep a pinned color on the mark and choose text independently. Check the active light and dark surfaces, including selected rows and tooltip backgrounds. A static `editor_text_contrast_review` flags a pattern in custom code. Confirm the actual size, computed ink, opacity and backing before deciding to change it.
- For custom HTML or SVG, prefer theme primary text for small labels. Tint it toward the category or status if needed. Translucent secondary text may fade on white. On an opaque colored area choose the more legible black or white label. Across a moving line or a bar edge, move the label or give it a contrasting backing. Check the sign and the name when hue is unavailable.
- For a native Editor table check the normal and highlighted cells, positive and negative bars, the footer and the export. For controls check the focused state, selection, placeholder and reset after a long value. Test actual and target separately and together. Retain a visible distinction through names, dashes, symbols or position.

- In a time chart, keep the first legend key on the same line immediately after any local mode switch. Let individual keys wrap as needed. A change from a time series to a ranking deserves its own widget.
- For a new calendar KPI use the compiled `placement.suggested_height` in grid rows. The base layout uses five rows for the title, date and value. Comparison and trend each add one row. A supplied height takes precedence. The recommendation leaves dashboard coordinates unchanged.
- Check the usable body after the widget title renders. With both dates visible, try a long amount and a change that wraps. Verify the dates, signs, units and both amounts. A trend can be present in the markup with zero visible height. Check the painted line, both end points and the last tooltip. Preserve gaps and the marker for a single observation. If text or the trend still clips, adjust the new placement and check adjacent widgets.
- Pass a precise `hint` on each derived table column. In a custom comparison matrix use `columns[].hint` for leaf headers. A weekly header uses its observed dates or a supplied `weeks[].hint`. Check the tooltip after sorting. Give ratios a denominator and name the period for both values.

- A named KPI sets `kpi.sparkline` and `comparison.enabled` where the template defines them, ahead of inherited user and project defaults. A reference or an explicit `presentation` can still override those choices. For a row of similar KPIs try the same `presentation.kpi.max_value_size_px` (integer from 18 to 48) on all cards. The renderer can still shrink long values to fit. Verify the widest signed amount, unit and delta at the narrowest target width.
- A KPI with a comparison and a sparkline suggests eight grid rows outside calendar mode. Name the baseline in `previous_period` for prepared comparisons or `comparison.label` for a Dataset measure. Check that a target keeps its name on hover. For `value_mode="sum"` verify the first and last observed dates. Check relative change independently of amount precision. Read the small trend and both captions at the shortest planned height.
- In a mixed annual chart count the months, check the first and last hovers, and compare one actual, target and difference to the source. On narrow screens verify that every period is reachable. For a long flow amount use an appropriate display unit and compare the unrounded value. Give a heatmap scale the measure name and unit. Keep the widget title in one place.
- For tables check the first and last column at laptop width, the last row, week boundaries, totals and the longest signed change. Keep a short status column compact. Distinguish a clipped column from a deliberately scrollable detail table. Check both themes.

For compact volume or monetary labels compare adjacent periods and all members of a group. For example, 124.11 and 124.14 need two decimals while 566.14 and 566.24 can use one. Check the underlying unit, configured precision, tooltips and raw export. For dense plots inspect the rendered numbers for **each** series. Give the chart more space or split it when labels would cover a neighboring period.

## Responsive comparisons and tables

For the current year and prior year as two columns, set `comparison.method` to `year_over_year_columns`. Return the selected `metricLabel`, `grain`, current period keys and two bar series in current, prior order. For one annual bucket the renderer uses years below the columns and a metric title in the body. A monthly view keeps the legend. For other single-bucket comparisons give a distinct `periodLabels` value per series and a common `metricLabel`. Keep independent measures as separate series. A target line uses `role: "target"` and `type: "line"`.

For a normalized stack with source counts, supply `counts` alongside each series' percentage `values`, `countLabel` for the measure and `currentRanges` for the actual covered dates. Compare consecutive counts in the same category. Check the first period, a missing count and a zero base. Exports include both amounts and shares. On a narrow grouped chart, check complete pairs against the current width, then enlarge the original widget. Verify exact values even for labels that were skipped.

Use `interactive_table` for expandable detail when native tables do not meet the interaction requirement. Set `dimensions` to the number of leading keys. Keep raw `values`, optional display `text` and `columns` aligned. Set `signed` only for differences. Supply `direction` from the measure definition, or keep it neutral. Pass the widest `column_count` across selectable variants and the known `row_count` for placement. In Enterprise 26.10 set widths on the first row. Editor rejects `colgroup`.

For a source that already returns pages, use `source.pagination` with `parameter`, result `alias`, `size_field` and optional `group_field`. The source supplies one extra record or group for the next-page check. Exclude it from the displayed data. Test the last partial page, first row after returning and filter reset. For chart-local paging the renderer keeps page state scoped to the selection.

## Data slots

Prefer a saved Dataset. Bind its exact `dataset_id`, saved `fields` with GUIDs and titles, and `row_fields` mapping output roles to those GUIDs. This generates Meta, Params, Sources and Prepare. Selectors use the same verified fields. Set `source_limit` to a bounded result size. Use the [row coverage example](metric-examples.md#row-coverage) to check the extra row, independent totals, partial choices and reset. At 100,000 rows no extra row can be requested. Treat a full page there as incomplete. Never render a partial sum as a full total.

For multiple Dataset queries use `dataset_source.queries` and `dataset_source.prepare_js`. For an existing authorized API or explicitly requested QL connection, `direct_source` accepts the verified `connection_id` and the matching request. Map the observed `sourceEvents` into the selected data shape in `prepare_js`. Verify response shape and filter behavior first.

When an adapter needs custom JavaScript, supply `source.meta.links`, `source.sources_js`, optional `source.params` and `source.prepare_js`. The last slot exports data via `module.exports`. Handle absent aliases, error events, cutoff and aggregation here. Keep rendering, raw export, controls and tooltip functions in the package. Use `prepared_data` for explicitly static or synthetic data. Never pass example identifiers or numbers into a live chart. Never put credentials in Meta or code.

The following synthetic call shows the full input shape for a saved Dataset. Replace the IDs, field readback and business copy.

```json
{
  "recipe_id": "category_chart",
  "bindings": {
    "template": "bullet-actual-target",
    "client_ref": "regional_volume",
    "metric": {"label": "Объем по регионам", "unit": "т", "precision": 1, "direction": "higher_is_better"},
    "hint": "Отклонение равно объему поставок за вычетом плана за тот же период.",
    "dataset_id": "example",
    "fields": [
      {"guid": "region", "title": "Регион"},
      {"guid": "actual", "title": "Объем"},
      {"guid": "target", "title": "План"}
    ],
    "row_fields": {"label": "region", "value": "actual", "target": "target"}
  }
}
```

## Choose the data shape

Use the exact spelling below. Each record in `rows` has the listed roles. Supply complete groups at the requested grain. A missing observation stays null. Preserve real zeros.

| Recipe ID | Template names | Data and meaning |
| --- | --- | --- |
| `interactive_table` | `expandable-table` | For expandable rows, bind `columns`, `dimensions` and `rows` with aligned raw `values` and optional display `text`. Set `signed` and a verified `direction` for deltas. Give `column_count` and `row_count` for dynamic data. |
| `diverging_bars` | `signed-ranking` | Supply `dimension`, `columns`, visible `bands`, and ordered `rows` with a `label` and aligned `values`. Other columns stay in hover and export. Test last, first, and previous after changing the filter. |
| `geo_bubbles` | `coordinate-bubbles` | Bind `metric`, `sizeLabel`, `dimension`, two ordered `thresholds` and `rows` with `lat`, `lon`, `label`, `value` and positive `size`. Area encodes size. Check omitted coordinates and both thresholds. |
| `tab_navigation` | `tab-menu` | For a full page of local Markdown links, pass `prepared_data.tab`, the installation `origin` and `parameter_name` for the current dashboard ID. Supply that ID after create, before publish. Check every destination. |
| `kpi_sparkline` | `kpi-value-only`, `kpi-value-delta`, `kpi-value-sparkline`, `kpi-value-delta-sparkline` | Current `value`, plus `previous` for change and `points` of date and value for trend. Use the aggregate Dataset route when available. |
| `kpi_sparkline` | `kpi-day`, `kpi-wtd`, `kpi-mtd`, `kpi-qtd`, `kpi-ytd`, `kpi-last-week`, `kpi-last-month` | One total per calendar day with `date`, `value` and enough history for both periods. Set `metric.additive=true` only for additive daily facts. |
| `period_series` | `line-chart`, `multiline-chart`, `area-chart`, `vertical-bar-time-bucket`, `cumulative-line`, `combo-time-series` | `date`, `value`, optional `series` and aligned `previous`. For an actual and plan pair use a single `value` and `target` per date. Aligned arrays may declare series roles `actual` and `target`. |
| `category_chart` | `horizontal-bar`, `bullet-actual-target`, `funnel`, `waterfall`, `pareto` | `label`, `value`. Bullet needs `target`. Add `previous` for growth and name the comparison. Funnel uses input order and the first stage as denominator. Waterfall takes a start followed by signed contributions and adds the final total. |
| `category_chart` | `grouped-bar`, `stacked-100`, `normalized-column` | `label`, `series`, `value`. One row per pair. Percent stacks need disjoint, nonnegative parts of a complete whole. For vertical columns set `metric.additive=true` and supply periods in display order. |
| `part_to_whole` | `pie`, `donut`, `treemap` | Unique `label`, nonnegative additive `value`. Pass the full set. Tiles show amount and share where they fit. |
| `part_to_whole` | `share-bars`, `share-column` | Give each disjoint `label` its `value` and the same independently computed `total`. Keep date and population filters on both. Apply category or Top N only to the numerator. The column shows the unselected remainder. |
| `sankey` | `sankey` | `source`, `target` and positive `value`. Use a directed acyclic graph. |
| `distribution` | `histogram`, `box-plot` | Contiguous equal-width `from`, `to`, `value` bins or `label`, `low`, `q1`, `median`, `q3`, `high` computed at source. |
| `distribution` | `scatter`, `bubble` | `label`, `x`, `y`, optional `series`. Bubble also needs positive `size`. Supply `x_label`, `y_label` and `size_label` with actual units. |
| `heatmap` | `matrix-heatmap` | `row`, `column`, `value` per cell in calendar order, or aligned arrays. Name the aggregation and unit. |
| `editor_table` | `editor-table`, `detail-table`, `grouped-summary-table`, `status-table` | Bind `columns` by key, label and kind. The first dimension can group adjacent matches. Sort parents together and retain every raw row. |
| `weekly_totals_table`, `comparison_matrix` | `weekly-totals`, `comparison-matrix` | Use each family's [aggregate Dataset bindings](editor-authoring.md#exact-reusable-compositions) or its complete prepared data. Preserve source-computed totals for non-additive measures. |
| `source_status` | `source-status` | One row per source. Keep business `through` separate from verified `updated_at` with explicit offset or `zone` and `kind` of `load`, `file`, `connection` or `model`. Never infer a load from a maximum business date, clock or manual heading. |
| `selector` | `static-selector`, `search-selector`, `time-step-selector` | Use real `consumers`. For general lists provide `parameter` and `options`. The shared step has built-in labels, values and default. |
| `selector_group` | `date-range-selector`, `dynamic-selector`, `selector-group` | Bind `controls` and `consumers`. Date ranges use distinct start and end parameters. Dynamic options use `field` and optional `title_field`. Static controls without a source can use empty prepared rows. |

For `combo-time-series` map both `value` and `target` to their saved GUIDs. Use `metric.label` or `date.series_label` and `date.target_label` to name the series. Confirm that the same measure has the same color in every chart. For a fixed `prepared_data` example include the date or scope in the hint. The returned `placement.source_kind="prepared"` identifies this choice.

For `row_fields` the horizontal and bullet charts rank categories by value. Grouped and 100% bars use the group sum only with confirmed additive amounts and `metric.additive=true`. Otherwise groups use label order. `category_order` accepts `value_desc`, `label` or `source`. Keep `source` for a business sequence or a source query with `sort`. Verify the legend and segment order after filtering and reset. Check a tie and a missing value separately from zero.

## One selector for two charts

The following is a local worked example. Send each item separately as the arguments to `dl_compile_recipe`. Keep the three returned `draft_reference` objects. Pass them together in the `drafts` array to `dl_editor_validate`. Use the same `project_root` for compilation.

```json
[
  {
    "recipe_id": "selector",
    "bindings": {
      "template": "time-step-selector", "client_ref": "step",
      "parameter": {"name": "grain", "default": "week"},
      "consumers": ["deliveries", "orders"]
    }
  },
  {
    "recipe_id": "period_series",
    "bindings": {
      "template": "line-chart", "client_ref": "deliveries",
      "metric": {"label": "Поставки", "additive": true},
      "date": {"aggregation": "sum", "step_parameter": "grain", "default_step": "week"},
      "prepared_data": {"rows": [
        {"date": "2026-01-03", "value": 4}, {"date": "2026-01-04", "value": 3},
        {"date": "2026-01-05", "value": 2}
      ]}
    }
  },
  {
    "recipe_id": "period_series",
    "bindings": {
      "template": "vertical-bar-time-bucket", "client_ref": "orders",
      "metric": {"label": "Заказы", "additive": true},
      "date": {"aggregation": "sum", "step_parameter": "grain", "default_step": "week"},
      "prepared_data": {"rows": [
        {"date": "2026-01-03", "value": 5}, {"date": "2026-01-04", "value": 6},
        {"date": "2026-01-05", "value": 8}
      ]}
    }
  }
]
```

Monday starts a new week. The two weekly series must read `[7, 2]` and `[11, 8]`. Switching to month gives `[9]` and `[19]`. Returning to week must restore both series. A `selector_default_mismatch` points to the consumer whose `date.default_step` disagrees with the selector. Fix the binding and recompile that chart. For live work replace synthetic rows with verified daily data and place the shared control once in its scope.

## Calendar and comparison

Check what one row represents before choosing a time step. Dates on the first of each month can be single observations or monthly totals. For dated observations keep the observed bounds. For a total keyed by the first calendar day of each source period set `date.source_grain` to `week` (Monday), `month`, `quarter` or `year`. Set `day` to confirm individual days. For partial totals pass exact bounds in `currentRanges` and `comparisonRanges` aligned to the original categories. Check both years in the tooltip and export.

For monthly totals use `"date": {"source_grain":"month","aggregation":"sum","default_step":"quarter"}` only with an additive metric. Offer the compatible subset `month`, `quarter`, `year` in the shared selector, with the same default. Auto keeps the input step for pre-aggregated periods. A weekly total can straddle two months. To display calendar months from those weeks, request daily data or monthly totals from the source. Resolve `selector_source_grain_mismatch` before saving.

For compatible daily trends use one `time-step-selector` per scope and set `date.aggregation` on each named time series. The shared parameter defaults to `time_step`. Its default options are `auto`, `day`, `week` and `month`. Append `quarter` and `year` to the explicit options when needed. Auto uses days through 14 days, weeks through 60 days, then months. Agree on the same name and initial value everywhere. Keep fixed windows at their verified grain. Compute ratios, averages, distinct counts and nonstandard calendars at the source.

A date-range picker can send the last selected day at `23:59:59.999Z`. When it represents a calendar label, keep that date in UTC. On a confirmed Dataset `date` field, `GTE`, `LTE` and `BETWEEN` default to `utc_calendar_date`. Set matching start and end defaults on the picker and every consumer. Check an interval ending on Sunday against a separate daily calculation. Monday must be excluded. Repeat via the applied link, an empty interval and reset. Keep machine values such as `week` stable when localizing control labels.

For instants that must follow a business calendar choose the project's actual IANA `date.time_zone` on the KPI and its trend. Use the same `time_zone` with `date_input="project_calendar_date"` on the corresponding Dataset selectors. Bare dates stay unchanged. Instants need an explicit offset. Check midnight and daylight saving in the target runtime. If it lacks Intl date support, return local dates from the source. Keep `utc_calendar_date` for a UTC calendar and `iso_datetime` for instants. Verify both boundaries for current and comparison periods in the tooltip and export.

Use [number formats and tested data shapes](metric-examples.md) for amounts, shares, native links and map results.

For daily cards bind `calendar_window.parameter` to the shared as-of date or interval ending date. It defaults to `as_of`. Without a selection use the last available day. Retain the earlier comparison history when applying filters. The day card compares against the preceding day. WTD starts Monday. Month, quarter and year compare the same elapsed calendar portion in the previous period. A complete period compares to a complete period. The closed-week and closed-month cards exclude the current week and month. Missing current dates produce an incomplete state. Missing prior dates suppress the change. Use another verified source for fiscal periods or a different comparison rule.

Bind `metric.direction` to the approved meaning. A shortfall stays negative even when lower is better. The color expresses favorability. For amounts in millions bind the actual currency unit and source precision. The template rounds large visible figures while retaining comparison detail in tooltips and unrounded export. Follow [widget copy and calendars](../../datalens-dashboard/references/decision-quality.md#widget-copy-and-calendars) for the complete standard.
