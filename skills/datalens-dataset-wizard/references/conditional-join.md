# When a parameter changes the dimension

A parameter can change the displayed value while the source still reads both tables. In this example, the left key and the default [CASE](https://datalens.ru/cloud/docs/ru/datalens/function-ref/logical-functions) branch return the same codes. The branch for area names references a hidden helper that reads the right table. Keep every branch and the author's default intact.

## Reproducible Dataset

Use `dl_editor_validate` on this synthetic draft. For an authorized creation, replace the placeholder connection with a confirmed ClickHouse connection. The parameter controls a formula and does not need SQL template access.

```json
{
  "object_type": "dataset", "client_ref": "area_view", "name": "Areas by day",
  "dataset": {
    "connection_id": "existing-connection-id",
    "sources": [
      {"alias": "areas", "source_type": "CH_SUBSELECT",
       "parameters": {"manual": true, "subsql": "SELECT '01' AS area_key, 'North' AS label"}},
      {"alias": "facts", "source_type": "CH_SUBSELECT",
       "parameters": {"manual": true, "subsql": "SELECT '01' AS area_key, 7 AS amount, '2024-02-28' AS event_day UNION ALL SELECT '1', 5, '2024-02-29'"}}
    ],
    "relations": [
      {"left": "facts", "right": "areas", "join_type": "left", "required": false,
       "conditions": [{"left": "area_key", "right": "area_key", "operator": "eq"}]}
    ],
    "parameters": [
      {"name": "View", "guid": "mode", "type": "string", "default": "code",
       "value_constraint": {"type": "regex", "pattern": "^(code|area)$"}}
    ],
    "fields": [
      {"guid": "fk", "title": "Code", "source_alias": "facts", "source": "area_key", "kind": "dimension",
       "cast": "string", "hidden": false},
      {"guid": "pk", "title": "Area key", "source_alias": "areas", "source": "area_key", "kind": "dimension",
       "cast": "string", "hidden": true},
      {"guid": "label", "title": "Label", "source_alias": "areas", "source": "label", "kind": "dimension",
       "cast": "string", "hidden": false},
      {"guid": "amount", "title": "Amount", "source_alias": "facts", "source": "amount", "kind": "measure",
       "cast": "integer", "aggregation": "sum"},
      {"guid": "day", "title": "Day", "kind": "dimension", "source": "event_day", "source_alias": "facts",
       "cast": "string"},
      {"guid": "area", "title": "Safe label",
       "formula": "IFNULL([Label], \"Unknown\")", "kind": "dimension", "cast": "string", "hidden": true},
      {"title": "Display", "guid": "display", "kind": "dimension",
       "cast": "string", "formula": "CASE [View] WHEN \"area\" THEN [Safe label] ELSE [Code] END"}
    ]
  }
}
```

## Check the dependency

Read back the same published Dataset and chart revisions. Confirm the relation direction by avatar ID, the string keys, `required=false`, the hidden helper, both formulas and the parameter default. The two keys `01` and `1` must stay distinct. Check unique keys on the right and compare totals before and after grouping. A duplicate lookup can inflate a measure.

Use a Wizard indicator for the first row and flat tables for the others. Compare them with bounded `dl_dataset_preview` calls using the listed column GUIDs. Omit `fields` so the tool reads Dataset metadata. Run the sequence once with `filters=[{"guid":"day","operation":"in","values":["2024-02-28"]}]`, then again with both dates in `values`. Only the fifth preview sets `params=[{"guid":"mode","value":"area"}]`. On the dashboard, change the bound selector and reset it. Wait for all consumers each time.

| View | Preview columns | View parameter | Expected `right_reference` |
| --- | --- | --- | --- |
| KPI | `["amount"]` | default | `not_detected` |
| Direct code | `["fk","amount"]` | default | `not_detected` |
| Direct label | `["label","amount"]` | default | `direct` |
| Dynamic code | `["display","amount"]` | default | `via_formula` |
| Dynamic label | `["display","amount"]` | `area` | `via_formula` |
| Dynamic code after reset | `["display","amount"]` | default | `via_formula` |

The totals are 7 for the first date and 12 for both. Direct and dynamic codes must agree before and after reset. The label for `01` is North. If the unmatched label for `1` is NULL, the helper returns Unknown. Check the actual missing value. An empty string passes through `IFNULL`.

## What the warning establishes

`optional_join_unverified` flags an explicitly optional LEFT relation with a ClickHouse SQL endpoint. A Dataset draft, provider validation or a relevant diff can warn without a projection. A successful preview with saved metadata adds `right_reference` and `sql_verified=false`. It follows the requested columns, filters, sort and named Dataset formulas. Direct references take precedence over indirect ones when all names resolve. Missing, ambiguous or cyclic references give `unknown`. A minimal fields-only call can skip metadata entirely.

`not_detected` means those fields show no right reference. Neither that result nor the absence of a warning proves that a join was removed. The preview cannot see all chart-local formulas, hidden filters, security constraints or widget overrides. Check the actual chart request and the provider's revision selectors. `metadata_revision` identifies the schema read, and `complete` describes pagination.

## Compare source work

1. Keep the source, revisions, role, filters, time window and cache state comparable. Record each widget's effective parameters, including defaults. Compare a direct code with the same code selected by `CASE`. The hidden helper can keep the right read and JOIN in the plan for **both** values, including after reset. Preserve the formula. [DataLens join optimization](https://datalens.ru/cloud/docs/ru/datalens/concepts/data-join) has limits for SQL sources.
2. Use only authorized evidence from the actual chart. Match its executed SQL to the interaction by query IDs where available. Separate selector `SELECT DISTINCT`, metadata probes, totals, retries and other widgets. One timed chart call may issue several statements. `dl_chart_data(timing_only=true)` cannot establish the plan or verify values.
3. On ClickHouse, compare [EXPLAIN PLAN](https://clickhouse.com/docs/reference/statements/explain) for the captured statements under matching settings. Look for the right source read and JOIN. Compare completed [query log](https://clickhouse.com/docs/operations/system-tables/query_log) events for rows and bytes read, duration and failures. A plan alone cannot measure actual reads. Record the comparison without exposing query text or data. If the SQL cannot be matched, leave the cost unverified.
4. If the extra work matters, compare a separate direct view within scope. Preserve filters, access restrictions, unmatched keys, aggregation and reset behavior. Never drop a branch, force a join or rewrite a metric based on this warning alone.

## Removing a lookup

Only remove a source when the requested result no longer needs it. Check chart-local fields, selectors, security rules, alias bindings and hidden fields. Compare key uniqueness and measures on matched and unmatched rows before changing the join.

1. Read the saved Dataset and retain its revision. Map source IDs to avatars and direct fields. Keep the GUID and order of each retained field. If a region label now comes from the fact source, keep its visible GUID and verify that the new expression has the same meaning.
2. Prepare one patch with complete replacement lists. Remove the lookup, its avatar, the relation and only the obsolete helpers. Update formulas and `result_schema_aux.inter_dependencies.deps` together. A removed GUID cannot remain in `dep_field_id` or `ref_field_ids`. Keep dependencies between surviving fields. Preserve parameters, constraints and row security.
3. Inspect `dl_object_diff(include_proposed=true)`. Omitting a list can retain old edges. Resolve stale references before saving with `expected_revision`. Compare the saved projection to the preview and check that the published revision stayed unchanged.
4. Validate the Dataset and preview the affected fields. After publication, reopen the published revision. Check visible GUIDs, source and avatar IDs, dependencies, representative values, period changes and reset. If the outcome is uncertain, reconcile the original operation. A successful preview alone cannot confirm the publication or SQL plan.
