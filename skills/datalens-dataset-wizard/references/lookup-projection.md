# Optional lookups for Wizard selectors

A list of regions can make ClickHouse build the product dictionary when the Dataset embeds both joins in the same SQL statement. For a new build or a fresh copy, try moving independent lookups to optional Dataset relations. A direct region list can then read the sales source alone. A chart filtered by product still needs the product lookup. Keep native selectors and Wizard charts on the same Dataset. Existing consumers outside the requested scope keep their current source and revision.

## Prepare a candidate

Start from the authorized project and its current Dataset draft or complete native creation snapshot. Record the source grain, required restrictions, default parameters, visible field identifiers and baseline results. Use `dl_editor_validate` with `drafts`, `project_selectors=true` and an absolute private `output_dir`. Omit `destination` in this step. This local operation reads no data and writes no DataLens objects.

For keys that need physical type or name resolution, pass `clickhouse_columns`. Map each connection ID to the exact table names in its SQL. Use all current column names and their native ClickHouse types for each supplied table. Verify the catalog on that connection through authorized metadata access. A sample of projected fields cannot rule out a physical column shadowing a group alias. Omit tables whose schema is unknown. Never infer types from displayed values.

This synthetic input contains a fact measure, a local dimension and a product label. Replace the example location and connection before using a real project.

```json
{
  "project_selectors": true,
  "output_dir": "/private/example/wizard",
  "clickhouse_columns": {
    "connection": {
      "demo.sales": {"region": "String", "units": "Int64", "product": "UInt64"},
      "demo.products": {"id": "UInt64", "label": "Nullable(String)"}
    }
  },
  "drafts": [{
    "object_type": "dataset",
    "client_ref": "sales",
    "name": "Sales",
    "dataset": {
      "connection_id": "connection",
      "source": {
        "alias": "facts",
        "source_type": "CH_SUBSELECT",
        "parameters": {
          "manual": true,
          "subsql": "SELECT f.units AS units, f.region AS region, CAST(ifNull(nullIf(toString(p.caption), ''), 'Unknown') AS Nullable(String)) AS product FROM demo.sales AS f LEFT JOIN (SELECT id AS k, if(uniqUpTo(1)(label)=1, any(label), NULL) AS caption FROM demo.products GROUP BY id) AS p ON f.product = p.k"
        }
      },
      "fields": [
        {"guid": "units", "title": "Units", "source": "units", "kind": "measure", "cast": "integer", "aggregation": "sum"},
        {"guid": "region", "title": "Region", "source": "region", "kind": "dimension", "cast": "string"},
        {"guid": "product", "title": "Product", "source": "product", "kind": "dimension", "cast": "string"}
      ]
    }
  }]
}
```

Expect `selector_projection.status=projected`, one optional relation and a `draft_reference` with a digest. The generated draft keeps `units` and `region` on the root. It binds `product` to a formula over hidden fields. An unmatched product or a blank caption still displays `Unknown`. The grouped lookup emits at most one row per product. Conflicting labels for that product yield the same default as before.

Review the original warnings and candidate. The projection handles a restricted set of grouped LEFT lookups, including some chains, composite keys and aligned `UNION ALL` branches. A filter, missing type evidence, ambiguous reference or nonunique key can keep a join in the root. Already joined sources, extracts and snapshots with row policies or mandatory filters stay unchanged. If the status is `unchanged`, inspect the reason and keep the original draft. Never remove a restriction to make the rewrite eligible. Validation in the ordinary mode does not generate a candidate.

## Verify the result and its cost

1. Pass the returned `draft_reference` in `drafts` to `dl_editor_validate` without `destination` or `output_dir`. Use the verified workbook destination for `dl_object_create` and follow the usual [save and readback steps](dataset-wizard-contracts.md). Compare all source bindings, optional flags, key pairs, formulas, parameters and field GUIDs after readback. Keep hidden helpers out of chart roles and controls.
2. Compare original and candidate against an independent aggregation at the same grain. Include duplicate and missing lookup keys, blank labels, nulls, period boundaries, totals and filters on the right side. Compare each ordered list through the last page, including search and selected values outside the first page. Record any unverified tail.
3. Use `dl_dataset_preview` with matching GUIDs, parameters, filters, sort and limits. Compare a direct field, a lookup, a measure filtered by that lookup and any [conditional dimension](conditional-join.md). Match the executed SQL for each case when authorized. Count actual joins, rows and bytes read. An `optional_join_unverified` warning identifies a check to run. Only the executed plan and query log can establish what ClickHouse read.
4. Alternate the request order, keep cache conditions comparable and report data calls separately from end-to-end timings. `query_elapsed_ms` sums provider data calls across preview pages, including transport. The full tool call also includes metadata and validation. ClickHouse statement durations and elapsed time until a dashboard is ready are different measurements. Compare both typical and slow requests and name regressions.
5. Reopen the published copy. Change and reset the affected controls, including dependent lists and groups with an Apply button. Wait for the charts and pivot tables, scrolling lazy widgets into view. Compare data and rendering as well as speed. For a mismatch keep the original source and investigate the differing rows before switching consumers.
