# JavaScript, Sources and data acceptance

Apply this to new code and the requested part of an existing chart. Read the actual subtype, allowed tabs and revision first. Verify `activities` with `dl_capabilities(editor_variant=...)` for Table, Gravity UI Charts, JS selectors and any other advertised variant. Keep all existing tabs, custom keys and links, including tabs unknown to a recipe. Only send the changed source tabs for an update. Re-read their exact bytes after saving. A metadata change or a publish must leave JavaScript alone.

## Layout checks for custom Editor charts

On migration, compare the original widget with the current [packaged behavior](templates.md#check-the-rendered-result) before copying layout code. Preserve manual business logic, saved bindings and unrelated tabs. A fresh compiler cannot repair a stored JavaScript string. Recheck custom code even if the names of functions match the template.

1. Recompute the plot, scales, label positions and pointer areas **inside each render** from `options.width` and `options.height`. Subtract padding, wrapped keys, axes and visible headings once. Keep the outside transparent so the host draws matching corners. Paint backgrounds locally under text, sticky cells and tooltips. Check both themes.
2. Fit ordinary plots to the actual body. A fixed SVG or a minimum width proportional to every category can push the last group out of view (`editor_svg_fit_review`). Try shorter values, staggered names and aligned rows of numbers keyed by series. Keep signs and units clear. Separate neighboring values even if their text boxes barely fit. Keep keys that share a rounded target together when they wrap. For dense detail with deliberate scrolling, keep context visible and check the last item. Avoid stretching text or hiding overflow to pass the check.
3. Use `Editor.wrapFn` for Editor events. Give the swatch and its caption the same action or pass pointer events to their parent. Keep hint targets separate. A pointer cursor needs an action (`editor_interaction_review`). A floating control or hover layer can intercept a click (`editor_hit_target_review`). Use a single hint on a key. A data tooltip can keep the action that preceded a click until the pointer moves. Anchor focus to the current view and series identity. Preserve unrelated state and clear stale focus after a change of keys.
4. After data checks, use the same open widget at narrow, intermediate and wide widths, including where a key wraps. Hover the first and last mark. If a previous tooltip covers the next mark, check the element under the pointer. Leave the plot and approach the mark again. Record any obstruction during normal movement. Click the actual swatch, resize while selected, then click the caption to restore. If the same chart appears twice, verify the other widget kept its own state. Verify the values, denominator, tooltip and raw export independently. Try long labels, one group and an empty slice. Report unavailable UI evidence separately. A successful API call cannot show overlap or an intercepted click.

Use `data-id` for event targets in `Editor.generateHtml`. Cloud rejects `data-role` even on a plain `div`. Check `js_html_attribute` warnings and test the actual chart after saving. A local browser can display markup that Editor rejects.

Keep the packaged renderer for a supported view. When adapting an existing custom widget, place the controls, individual legend keys and unit in the same wrapping flex row. The period template uses `seriesToolbar(controls, keys, unit)` inside its render function. Escape dynamic text before composing markup. Let each key wrap independently. Give the plot the remaining height. Test widths where the controls and the first key just fit. Keep each mode's question, dimension and unit consistent with the widget title.

Allow a short sparkline to scale horizontally to its content width. Use an ordinary stroke, a full-width SVG and `preserveAspectRatio="none"` for sparklines. Omit `vector-effect` because the DataLens Cloud sanitizer rejects the whole chart. Verify stroke thickness and pointer targets inside DataLens even when the browser preview succeeds. Verify plotted endpoints against the value row. For a wide table keep the header and row label visible on scroll, expose column definitions through hover, and test both sorting and hover on the same header. Keep date, source and unit evidence in sync with the selected period.

## Authoring

For a new chart follow the [installed template contract](templates.md) first. Let the compiler generate the runtime tabs and the wrapper around the data transform. These code conventions apply to any required source fragments and authorized custom edits. Never include visual code, HTML or export calls in a template's data transform.

Use two spaces and aim for 100 characters per line. Group constants, data access, transformation and rendering. Name business quantities, split long SVG and SQL at safe boundaries and pass prepared values to isolated render callbacks. Leave an indivisible literal intact. Preserve escaping, regexes, Unicode, template whitespace, line-sensitive returns and existing comments. The formatter verifies syntax and tree equivalence. Also execute the before/after code on a controlled sample and compare the actual SQL, calculations and rendered nodes. Avoid `eval`, embedded credentials, unbounded queries, external scripts and ad-hoc HTML in restricted nodes.

Use short Russian comments to explain *why* a block exists, in the project's vocabulary. Keep unconditional empty exports simple. Explain a non-obvious helper immediately above it. A label copied from an identifier cannot explain a denominator. Do not invent business meaning or repeat every statement.

| Tab | What the next editor needs |
|---|---|
| `params.js` | Parameter meaning, initial values and clearing behavior |
| `sources.js` | Link used by each `Editor.getId`, source alias, query grain, filter target, bounds and empty values |
| `prepare.js` | Failed and empty sources, normalization, joins, formulas, missing values and rendering |
| `controls.js` | Dependencies of choices, application and reset |
| `config.js` | Scale, sort keys, axes, column widths and presentation units |
| `activities.js` | Trigger, emitted value, receiving widgets and selection clearing |

For example, a dataset exposed under the link `dataset` can supply selected categories to a chart. The actual dataset field titles and link must come from readback. In `params.js` use an object export. A leading comment is safe.

```javascript
// При первом открытии и после очистки показываем все доступные категории.
module.exports = {
  category: []
};
```

In `sources.js` keep the same parameter name and explain the filter next to the query.

```javascript
// Связанный датасет содержит число событий по категориям с учетом прав пользователя.
const {buildSource} = require('libs/dataset/v2');
const datasetId = Editor.getId('dataset');

// Фильтр category применяется до агрегации. Пустой выбор снимает только это ограничение.
const selected = Editor.getParams().category || [];
const values = Array.isArray(selected) ? selected : [selected];
const where = values.length ? [{
  column: 'Категория',
  type: 'title',
  operation: 'IN',
  values
}] : [];

module.exports = {
  events: buildSource({
    id: datasetId,
    columns: ['Категория', 'События'],
    where,
    limit: 100
  })
};
```

In `prepare.js`, check `Editor.getLoadedData()` for an absent alias or error event before extracting rows. Preserve zero, empty result and unavailable value separately. Reconcile the limit against the expected grain. In a supported variant, expose the display dimensions and *raw numeric values* through `Editor.setRawData(rows)` with a header row. Verify the result with `dl_chart_data`. Avoid double-counting totals and omit diagnostic keys or restricted details. Report truncation, access errors and missing export data explicitly.

Review `sql_multiple_join_using` against the [actual ClickHouse binding](../../datalens-sql/references/results.md#join-keys-and-query-cost). Static review can inspect a quoted SELECT, a plain template literal or generated string fragments joined without a separator. Expressions with dynamic interpolation need separate review. For `source_row_limit_throw` follow [the row coverage example](metric-examples.md#row-coverage) and preserve the checks that withhold incomplete results.

For direct SQL use the verified engine, permissions, parameter binding and source role. Write multiline expressions with one select item per line, explicit joins, grouping and aliases. Add short Russian comments to explain CTE roles, grain, filters, time zone, deduplication and nontrivial aggregates. Restrict fields and rows before a heavy join. Do not build SQL from untrusted selector strings. Preserve the exact text of a supplied query, including line comments and newlines. Compare reconstructed SQL to it byte for byte. A save alone cannot verify a query. See [dataset checks](../../datalens-dataset-wizard/references/dataset-wizard-contracts.md).

Run `dl_editor_validate` on the complete relevant draft. Resolve syntax, binding, safety, shape and revision errors. Review the exact paths of `js_connector_comment_missing`, `js_filter_comment_missing`, `js_function_comment_missing` and `js_long_expression`. These are nonblocking. Update comments and structure of generated code. Preserve unrelated user code. Use a scoped diff, save/readback and the [interactive checklist](../../datalens-dashboard/references/decision-quality.md).

## Client activities and empty slices

Check the active subtype and Activities tab before proposing a [client activity](https://yandex.cloud/ru/docs/datalens/charts/editor/methods#runactivity). On an Advanced chart, place `Editor.runActivity({params: {selection: key}})` in a client handler inside `Editor.wrapFn` in Prepare. Never execute the activity in server code or as an argument evaluated before wrapping. Tables, Gravity UI charts and selectors use their supported event configuration. A declared tab alone cannot establish method support.

Pass the intended JSON values explicitly to `sources({params})` and `handleResponse({data, params})`. Chart parameters remain unchanged and are not merged automatically. The method returns no result. Handle completion in Activities. Further launches on the chart can be ignored while one is pending. In an authorized test check a single trigger, rapid clicks, completion, clearing and failure. Do not replay a possible write to find out whether it ran. Treat `activity_async` as review guidance, and validate the actual handler in the target client.

For an Advanced indicator that exports data, test populated, zero, empty and failed slices. After a successful zero-row response, call `Editor.setRawData` with the header row only, such as `[["Day", "Orders"]]`, and show the empty state. Do not invent a fact row. Numeric zero remains a real value. Keep partial or failed source responses visible as failures. Without raw data an empty path can return HTTP 422 `CHART_RAW_DATA_REQUIRED`. A successful timing check alone cannot verify what the viewer sees.

## Scale, comparison and interaction

- Use one divisor per visible numeric axis. Show the scale on that axis, for example `0, 3 млн, 6 млн`. Use `4,1` for a 4,100,000 bar or point. Apply the same scale to stacked segments and their totals. Keep full values and units on hover and raw numbers in exports. Keep percentages, percentage points, prices and already scaled data distinct. When an axis is hidden or a selector changes the unit, verify where the new unit is visible.
- Measure the final label at the actual font size. Compare it with center spacing, plot edges, neighboring labels and line paths on each render. Try the center above its own bar first. Thin complete groups before moving labels to another row. On narrow screens keep marks, hover targets and export available. On expansion restore every label that fits. Check both close and widely separated values.
- Compare like periods at the same grain and filter scope. For a composition tooltip show count, share and signed growth in the count. Use `(current - previous) / previous` for a positive comparable base. Explicitly identify that base. Explain zero, missing, nonadjacent or partial periods instead of showing invented growth. A change in share uses percentage points. Preserve the denominator under legend focus.
- Use the same tooltip structure for a matrix cell as for a point. Show category and period, then measure and value with its unit. Anchor on a stable cell ID, with one hover target for padding and digits. Avoid a second browser title. End each explanatory paragraph without a final full stop. Keep sentences inside it punctuated and preserve abbreviations.

## Links and paging

For `editor_query_link_review`, check the rendered anchor. Editor can reject a query-only destination such as `?tab=details` that works in a native Markdown link. Take the absolute dashboard URL and tab ID from the verified target. Preserve intentional filters, encode parameter values and omit temporary viewer state. Rebind and retest the URL when copying between installations.

For `editor_paging_review`, test the published widget. Scroll down, go to the last page, then return to the first. Check the first and last row keys, counter and scroll position. Also try next, previous, the lower boundary, a partial last page, a filter change, reset and resize. Zero is a valid page index. Keep the active sort and measure on page changes.

If the handler receives the `data-id` of a row when the viewer clicks a button, check the HTML order. In a column flex container place the controls before the variable list in the markup. Put them below the list visually with CSS `order`. Reserve their height outside the scrolling area. For example, assemble `controls + heading + list` with `order:3;flex:none` on the controls and `min-height:0;flex:1;overflow:auto` on the list. Verify clicks on both the symbol and its padding in the viewer. A test that passes the expected button ID directly skips hit testing.

## Specialized views

- For currency values already in millions, supply a matching unit such as `млн ₽` or `USD million`. KPI, series, heatmap and row charts already use `labels.compact_millions=true` by default. For period series set the original `unit` and an empty `labelUnit` when the title supplies the unit. Keep the decimal format for tooltips. Compare the actual value with its rounded label. For table_node use `head[].group=true` on a repeated parent key, order children by that key and check sorting and export.

- For a cascading selector, try zero results, a full page and one extra option in each field, including the first and middle fields. Review `selector_overflow_throw` in `controls.js`. This advisory detects common length checks that throw. Keep the parent filters, selection and clear action usable at the page boundary. Preserve selected keys and disclose a partial list. Search beyond the page needs source support. A blank search or `[""]` after clearing should not start a search. Retain checks for source errors and invalid rows.
- Prefer a native table or `table_node`. Left-align headers, right-align numeric values, measure widths, wrap at words and freeze only useful, opaque headers and key columns. Start with the primary entity link, move secondary IDs to the end and test actual destinations in this installation. Keep the agreed column order for a reference spreadsheet. Group by real parent ID, leave child events separate. Keep native numeric sort and export. Use a separate scale per bar column. Give formulas, units, windows, denominators and exceptions in header hints for computed or ambiguous fields, or every column when requested. Use pagination for large tables and check the last cell on every page. Preserve significant seconds, handle the actual Excel date system and avoid multiplying records while expanding JSON.
- Timelines, Gantt and roadmaps need a shared row height for the pinned hierarchy and the scrollable time axis. Pin the header too. Allow wrapping, hierarchy toggles, real source links and a compact status key. Check local start/end edges and inclusivity at day boundaries. Place undated rows explicitly. Keep typed dependencies attached to their actual endpoints. Highlight active links and dim others. Test a synthetic pair overlapping on one included day, a cancelled third row and an undated fourth row. Only active overlaps count. Hover should include meaningful details, including allowed comments. Verify long scroll on both axes. Use an addressed implementation for this task.
- Heatmaps need the full ordered axes, including all 24 hours for hourly data, numeric labels and an intelligible common intensity scale. Missing cells must differ from observed zeros. Allow horizontal scrolling when narrow.
- Matrix headers can span levels. Preserve versions and alphanumeric IDs as strings. Distinguish NA, dash, missing, unknown and configuration errors. Keep manual classifications in one editable layer separate from computed statuses. Compare snapshots independently. Match colors to the status key.
- Scatter and bubble plots need both numeric scales with units. Document one point's grain, color and area. Include a parity line only for comparable quantities. Avoid label overlap and keep details accessible on hover. Correlation alone cannot establish causation.

### Data status

When the source provides explicit evidence, set the prepared `state` to `loading`, `source_missing`, `permission_denied`, `source_empty`, `stale`, `extract_stale`, `missing_fields`, `no_data`, `limit_exceeded`, `unsupported_version` or `error`. The renderer shows a localized state instead of a fabricated measurement. Do not infer the reason from an empty array. An observed zero belongs in the actual value. Verify the source status, the HTML and any raw export independently.
