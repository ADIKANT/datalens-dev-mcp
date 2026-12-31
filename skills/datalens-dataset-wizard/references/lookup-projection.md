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

## Grouping controls

For a new build, use `prepare_queries=true` in place of `project_selectors=true`. It includes lookup preparation. Supply Dataset creation snapshots and their Wizard drafts with complete original `dataset_fields`, distinct `client_ref` values and any `expected_sources`. With several imports, set each `wizard.dataset_id` to an explicit reference such as `{"$object_ref":"sales"}` to the intended Dataset draft. Equal titles or identical schemas cannot identify the target. Compare `matched_charts` per Dataset to the expected consumers. Split ambiguous batches by verified source. Save and check each new Dataset and its actual field IDs before binding the charts to that saved ID.

Read the actual control, default and allowed values first. Pass `wizard_groupings` in a single-Dataset batch only for a required single choice with a closed list. For example, the mapping `{"view": ["region", "brand", "total"], "step": ["day", "week", "month"]}` uses parameter GUIDs as keys. Include every allowed value, including the reset value. Check links, saved states, dependent controls and direct chart consumers. Leave out free text, optional blanks, multiple selections and unknown domains. Enabling a source template adds a constraint. A value outside the list may be rejected even if the original formula had a fallback. Keep the original contract if a consumer needs that fallback.

Review the Dataset and chart references together before use.

- A flat string `CASE` can bind a selected label to its lookup and the same fallback on the fact. A local choice needs no lookup rows. The ordinary fields still serve filters and other charts. Inspect a real plan to see which tables were read.
- A matched pair of date formulas can share period boundaries in a template. Check a partial week, leap day, year boundary, each allowed step and a null date. A missing end formula, conflicting calendar, different offset or unknown type leaves those formulas in place.
- Compare `query_preparation` on the Dataset and each chart. Check the matched chart count, changed fields, date boundaries and omitted parameter updates. Verify hidden formulas, filters, roles, totals and field IDs on readback. A parameter used only in SQL still matters.
- Revalidate all returned references together. Keep source and consumers paired when binding the new Dataset. Never apply a partial group of references to a shared Dataset. Compare each choice and reset against the original chart, including simultaneous selections and empty results. Follow the [plan and read checks](conditional-join.md).

## Check the common SQL

For a grouped dictionary inside a nested `UNION ALL`, the candidate checks every branch, including those after a direct branch. One optional relation can serve equivalent lookups with different local table aliases and missing-value fallbacks. The key order, dictionary query and output mapping must agree. A dependent join, a predicate on the label or a local definition can keep a join in place. Verify the result per branch for missing keys, conflicting names, an empty label and a label containing only spaces.

Include a typed dashboard in the same `prepare_queries=true` call to see [which consumers share a tab](../../datalens-dashboard/references/composition.md#check-the-load-on-each-tab). Compare the original and the candidate using the [ClickHouse query log](../../datalens-sql/references/results.md#measure-a-single-interaction).

After moving a lookup, the candidate can omit its unused `WITH` definition from the root. A reference in another definition or a different union branch keeps it. A shorter query can still read the same bytes. Compare physical reads for the lists, charts and totals at rest, with a filter on the right side of the join and after reset.

`selector_projection.shared_query` counts repeated qualified table names in grouped SQL with joins, supplied chart consumers and tables with totals. It can also appear when the source stays unchanged. Inspect actual statement counts, read bytes, peak memory and overlapping requests on the busiest tab. A table reference alone cannot establish a scan. Check whether moving a join prevents early filtering.

With verified string types, a Dataset `trial_reference` can test a single-label check using `min` and `max`. The ordinary `draft_reference` retains the distinct aggregate. Compare null-only groups, blanks, duplicate and conflicting labels, the full result, totals and filters. Keep the ordinary version unless the trial improves the measured workload within its memory budget.

## Check which charts need a parameter

`selector_projection.grouping_consumers` maps a parameter GUID to the supplied chart `client_ref` values that may use it. It is computed from the original drafts before choices move into the SQL template. It includes nested formulas, hidden calculations and filters. Only partial lists are shown. If an entry is absent, keep the existing links. A matching chart count does not prove that all consumers of a shared Dataset were supplied.

Check each dashboard separately. Find the exact required single-choice control and its default, then inspect every widget view, parameter override, alias, action, connected selector and cross-tab setting. A chart outside the batch or a view with unknown dependencies keeps receiving the parameter. Preserve existing links on an exact copy. For a new layout with a verified audience, [limit affected widgets](../../datalens-dashboard/references/composition.md#limit-a-grouping-parameter) and measure a selection and reset. Keep the whole tab connected if any required value or option changes.

## Test the largest grouping

For ranks sorted by a measure, compare the displayed order separately from values by key. If rows move, check the full set, the score at each position and membership of each tie. Repeat both queries. When the order must be stable, verify a secondary sort by a unique group key in the saved chart and in the actual output. A tie at a page or top-N boundary can change which groups appear. Keep the original sort for an exact copy and disclose the difference.

For `wizard_grouping_result_size`, a prepared dimension participates in a chart with a cross-group calculation. Check explicit scopes and [window functions](https://datalens.ru/on-premises/docs/ru/function-ref/window-functions.html) with an implicit scope, including ranks, offsets, moving and running totals. For `LAG`, include a gap and the first row of the comparison period. A table can show 50 rows while the source sends several complete grouped results to DataLens. A hidden `RANK_UNIQUE` filter can reduce thousands of groups to ten after the SQL has returned. Compare the rows returned by each SQL statement with the chart response. Check measures used only for sorting too. The number of options in a switch tells you little about the number of groups in each option.

1. Estimate distinct keys for each allowed grouping and split, including their joint grain and the comparison interval. Use permitted statistics or bounded read-only queries. A truncated list establishes only a lower bound. An identifier can produce nearly one group per row.
2. On the heaviest branch, start with one parent and a short period. Check the returned rows per SQL statement, server peak memory, result size, chart response and rendered values. Increase the interval separately from the number of parents. Verify a total at its own grain and restore the original parameters on a safe branch.
3. Stop widening a failing branch. Distinguish a database memory limit from a provider result cap and a client timeout. Raising one limit may leave the others unchanged. Keep bounded successes separate from full-range checks. If the complete choice is impractical, propose a detail view after a parent selection. Preserve the requested filters and verify the denominator and totals against the intended population.

## Check disabled breakdowns and filtered lookups

A closed string `CASE` in a native Wizard dimension can return a constant when the user switches off a breakdown. The prepared chart keeps reachable string literals from `WHEN` and `ELSE` in that dimension. For example, if the only options are `brand` and `off`, `CASE [mode] WHEN 'brand' THEN [Brand] ELSE 'All' END` can return `'All'` immediately for `off`. Other options use the prepared lookup and its existing fallback. Compare each literal choice, a real label, a missing key, a filter on that label and the reset. A formula that returns a constant can still cause the provider to include the lookup in SQL.

A `wizard_lookup_key_filter` warning counts remaining joins whose right side includes an `IN` subquery. See `selector_projection.retained_key_joins`. The original predicate stays in the candidate. Check how many times the query reads the fact and builds the right side, especially for measures that ignore a filter or aggregate at a different grain.

Only test a smaller set of keys on a separate source after identifying the rows each consumer can use. Include comparison periods, shifted dates, all union branches, selector search, totals and filters applied after aggregation. Keep the original restrictions and all dictionary rows for each eligible key. A date filter on dictionary rows can change the selected label or hide a conflict between duplicates. Compare missing, reused and null keys with an independent result. If a single chart has a narrower window, keep its restriction out of the shared Dataset. Check a short period and the widest supported period with the same memory budget.

## Compare two formulas on one Dataset

Several dynamic dimensions with a rank or a measure at a different grain can increase the cost of intermediate grouping. A `wizard_grouping_trial` warning points to a separate chart `trial_reference` for comparison. It keeps the original dimension formulas, prepared period boundaries, parameter cleanup and the same prepared Dataset as `draft_reference`. Never include both variants with the same `client_ref` in a creation batch. Use the trial only in an authorized comparison.

Compare the default, different and equal choices, a missing lookup, a filter on the right, and the reset. Check row order, null groups, totals, peak memory and the number of rows before and after each join. Alternate the order of the two variants on the same source. Include slow branches even when the default improves. Retain the verified original if the new variant changes the result or exceeds the budget.

## Measure the cost for other widgets

When `wizard_shared_source_cost` appears, inspect `selector_projection.shared_root`. It compares the UTF-8 size of the root SQL after lookup projection alone (`lookup_only_bytes`) with the size after grouping preparation (`prepared_bytes`). Both sizes refer to the template before binding parameters. `charts_without_grouping_rewrite` counts matched charts whose local grouping and period formulas stayed intact. These charts and native lists can still send the longer source to ClickHouse. SQL size alone cannot predict request time.

Prepare a comparison from the same original Dataset and Wizard drafts, with the same column catalog. Keep `prepare_queries=true` and omit `wizard_groupings` to retain lookup projection and unused parameter cleanup. For lookup projection alone use `project_selectors=true` without either preparation option. Keep each candidate with its matching fields, charts and controls. Use separate private output directories.

Compare three groups separately on the same data and access scope. Open direct and joined lists, then measure charts with rewritten formulas and charts without them. Compare page readiness and the wait after filtering and resetting. Favor the configuration that preserves the results and works best for the actual mix of interactions. If the added cost outweighs the gain, keep the leaner candidate for the whole tab. Do not create a second Dataset or move selectors to another source on the strength of a SQL estimate.

## Verify the result and its cost

1. Pass the returned `draft_reference` in `drafts` to `dl_editor_validate` without `destination` or `output_dir`. Use the verified workbook destination for `dl_object_create` and follow the usual [save and readback steps](dataset-wizard-contracts.md). Compare all source bindings, optional flags, key pairs, formulas, parameters and field GUIDs after readback. Keep hidden helpers out of chart roles and controls.
2. Compare original and candidate against an independent aggregation at the same grain. Include duplicate and missing lookup keys, blank labels, nulls, period boundaries, totals and filters on the right side. Compare each ordered list through the last page, including search and selected values outside the first page. Record any unverified tail.
3. Use `dl_dataset_preview` with matching GUIDs, parameters, filters, sort and limits. Compare a direct field, a lookup, a measure filtered by that lookup and any [conditional dimension](conditional-join.md). Match the executed SQL for each case when authorized. Count actual joins, rows and bytes read. An `optional_join_unverified` warning identifies a check to run. Only the executed plan and query log can establish what ClickHouse read.
4. Alternate the request order, keep cache conditions comparable and report data calls separately from end-to-end timings. `query_elapsed_ms` sums provider data calls across preview pages, including transport. The full tool call also includes metadata and validation. ClickHouse statement durations and elapsed time until a dashboard is ready are different measurements. Compare both typical and slow requests and name regressions.
5. Reopen the published copy. Change and reset the affected controls, including dependent lists and groups with an Apply button. Wait for the charts and pivot tables, scrolling lazy widgets into view. Compare data and rendering as well as speed. For a mismatch keep the original source and investigate the differing rows before switching consumers.
