# Units, shares and detail

Start from the measure's metadata and the reader's decision. Keep explicit precision and reviewed project formatting. Use [the native contracts](../../datalens-dataset-wizard/references/dataset-wizard-contracts.md#native-visualization-settings) first for standard charts. Use the following Editor examples for an existing Editor chart, a direct request or a documented native gap.

## Choose the display before aggregating

| Meaning | Binding | Check |
| --- | --- | --- |
| Number of events | `metric.number_kind="count"` | Count and distinct count default to integer labels. A distinct count across groups still needs a source total. |
| Physical quantity | `metric.number_kind="volume"` with the actual unit | Label whole quantities and hundreds compactly. Retain extra digits in hover and raw numbers in export. Preserve meaningful differences near zero. |
| Price per unit | `metric.number_kind="unit_price"` | Keep two decimals by default. Compute the overall price from compatible amounts and quantities. An item price is not additive. |
| Rate | `metric.value_scale="fraction"` for 0.8 or `"percent"` for 80 | Both mean 80%. Compare rates in percentage points using `delta_kind="percentage_points"`. A move from 80% to 80.04% is +0.04 points or +0.05% relative. Use a second digit for a small gap and increase precision if rounding would hide a nonzero result. |

Keep a consistent unit, precision and signed direction across body and tooltip. An explicit format, including `precision=0`, takes precedence over presentation defaults. Use the raw quantity for sorting and export. A lower value can be favorable. Define direction only where verified.

Use `тыс. шт.` or `thousand units` only when the source already supplies thousands. The default display uses one decimal. It never scales the source. Keep whole counts for close values when possible. For example, 10 240 and 10 220 convey more than two labels of 10.2 thousand. Check prices, thresholds, share changes and signs independently from axis ticks.

## A denominator that survives selection

Both calls below are complete synthetic `dl_compile_recipe` inputs. Use an actual source and verified labels in a live delivery. Send each returned `draft_reference` to `dl_editor_validate`. Check the result on the intended runtime.

```json
{
  "recipe_id": "part_to_whole",
  "bindings": {
    "template": "share-column",
    "client_ref": "contribution",
    "metric": {"label": "Вклад в потери", "number_kind": "volume", "unit": "кг"},
    "hint": "Доля показывает, какая часть всех потерь за выбранные дни пришлась на группу.",
    "prepared_data": {"rows": [
      {"label": "Север", "value": 15, "total": 60},
      {"label": "Запад", "value": 30, "total": 60}
    ]}
  }
}
```

The first group stays at 25% when the second one is hidden. The remaining 75% belongs outside the selection. The same rows work with `share-bars` for a ranking. Reject repeated groups, a changing denominator or overlapping contributions. Treat an unknown base and a measured zero separately. Use a complete population for a donut or treemap.

## A detail table with an action

Follow the [Editor table contract](https://yandex.cloud/ru/docs/datalens/charts/editor/widgets/table). Keep a fixed approved HTTPS host and one `{value}` placeholder in the path or query. The key is encoded. Missing keys yield plain labels. Keep sensitive keys and credentials out of URLs. A native link opens the intended record. It cannot replace an existing dashboard selection event.

```json
{
  "recipe_id": "editor_table",
  "bindings": {
    "template": "detail-table",
    "client_ref": "exceptions",
    "object_name": "Отклонения по товарам",
    "columns": [
      {"key": "product", "label": "Товар", "header_link": {"url": "https://example.org/catalog", "target": "_blank"},
       "link": {"field": "key", "template": "https://example.org/item/{value}"}},
      {"key": "gap", "label": "К плану, кг", "kind": "delta", "data_bar": true, "hint": "Объем поставок за вычетом плана."}
    ],
    "prepared_data": {"rows": [
      {"product": "Группа 1", "key": "x/y", "gap": -12},
      {"product": "Группа 2", "key": null, "gap": 6}
    ]}
  }
}
```

In Cloud the heading opens the catalog and the first row opens its own item. `header_link.url` takes a fixed HTTPS address or a path starting with a single slash. Set `text` to change the visible link while keeping the export label. Omit `target` for the native `_auto` behavior. The other choices are `_blank` and `_self`. On an existing Enterprise installation check support for `head[].markup` before relying on this navigation.

Check both destinations, the negative and positive extents, the numerical sort, the second row without a link and the exported columns. Keep totals numeric and compute non-additive totals at the source.

## Row coverage

Use this synthetic input with `dl_compile_recipe` and validate the returned draft. Replace the synthetic identifiers with confirmed Dataset metadata before any live work.

```json
{
  "recipe_id": "editor_table",
  "bindings": {
    "client_ref": "volume-table",
    "object_name": "Объем по группам",
    "hint": "Количество единиц по каждой группе за выбранный период.",
    "dataset_id": "sample-dataset",
    "fields": [{"guid": "group", "title": "Группа"}, {"guid": "units", "title": "Объем"}],
    "row_fields": {"group": "group", "units": "units"},
    "columns": [{"key": "group", "label": "Группа"}, {"key": "units", "label": "Объем, шт.", "kind": "number"}],
    "source_limit": 3,
    "selectors": [{"param_name": "group_filter", "field_guid": "group", "operation": "IN",
                   "empty_selection": "all", "default": []}]
  }
}
```

Inspect `summary.source_plan.queries` for `limit=4`, `output_limit=3` and `coverage=limit_plus_one`. Start with four matching groups. Expect a limit notice, no partial total and no raw data export. Select three groups with values 0, NULL and 2. All three must be present with distinct values in the raw output. Choose a missing group to check the empty state. Reset and wait for the limit notice again. A provider error must still surface separately.

The packaged row templates, matrix, weekly totals and daily KPI check for one extra row. At the provider cap, equality can leave coverage unknown. A lower upstream cap, a failed source or an incomplete page still needs independent investigation. With separate period totals each total requests up to two rows to detect a grouping error. A full total can remain visible when the trend is incomplete. The card explains why the line is hidden and suppresses raw export until the series is complete.

For a grouped selector, check the query limit and the visible choices separately. The list signals a partial result if either limit applies. A dynamic control keeps the current codes, search, other controls and reset. Static choices and date ranges remain independent. Confirm that the complete list can be reached through a narrowing selector or a supported search at the source. Local search only covers loaded choices.

For an existing Editor chart, `source_row_limit_throw` flags common guards that abort Prepare on a row count. Inspect the exact path and query. Keep checks for incomplete results, bad columns, source errors and invalid grain. A threshold in code is specific to that chart. Verify the number of qualifying records independently, including the exact limit and the next row. Push filters or safe aggregation to the source. For detail, use stable paging only when the source provides it. A table paginator can only display rows that reached the chart. Never hide excess rows with a slice or show a partial total.

## Source shape and failures

Check the named source event, cutoff and schema before extracting the payload. For a [ClickHouse sumMap](https://clickhouse.com/docs/sql-reference/aggregate-functions/reference/summap) with one value array, bind the two parallel arrays by position. A two-element array of pairs is ambiguous. Choose its shape from the verified source contract. The following adapter accepts a day-of-month tuple for **one month**. It preserves gaps, null and measured zero. For several months include the month in the key.

```js
// Номер дня связывает две части ответа. Пропуск не равен измеренному нулю.
function monthValues(payload, days) {
  const pair = typeof payload === 'string' ? JSON.parse(payload) : payload;
  if (!Number.isInteger(days) || days < 28 || days > 31 ||
      !Array.isArray(pair) || pair.length !== 2 || !pair.every(Array.isArray) ||
      pair[0].length !== pair[1].length) throw new Error('Expected day and value arrays');
  const values = Array(days).fill(null);
  const seen = new Set();
  for (const [i, key] of pair[0].entries()) {
    const day = Number(key);
    const raw = pair[1][i];
    if (!['string', 'number'].includes(typeof key) || !Number.isInteger(day) ||
        day < 1 || day > days || seen.has(day)) throw new Error('Invalid or repeated day');
    seen.add(day);
    if (raw === null) continue;
    if (!['number', 'string'].includes(typeof raw) || !String(raw).trim() ||
        !Number.isFinite(Number(raw))) throw new Error('Invalid daily amount');
    values[day - 1] = Number(raw);
  }
  return values;
}
```

The static checker detects an unescaped line break in a quoted JavaScript string. For literal SELECT or WITH statements in `sources.js` it can flag mismatched delimiters or a call to `if` with too many arguments. Check the [conditional function signature](https://clickhouse.com/docs/sql-reference/functions/conditional-functions) before changing an expression. Dynamic SQL, aliases, row shapes, runtime support and filter effects still need targeted evidence. Keep diagnostic experiments in local synthetic fixtures where possible.
