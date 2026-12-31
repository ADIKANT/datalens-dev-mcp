# Reading and recovering a run

- Keep the start `operation_id` and the paired `connection_id` and `executed_query_id`. Resume only on the same installation under the original account. A raw start uses the connection in the request. A saved start must match the acknowledged connection. Do not copy IDs between scopes.
- For asynchronous runs call `dl_sql_status` with bounded `wait_seconds` between 0 and 60. Observe retry delays. `pending` and `running` are intermediate. Local timeout does not stop the query. Keep the ID and resume later. Inspect `expires_at`, `statement_count`, `ready_statement_count`, `failed_statement_index` and the safe error code.
- Use `dl_sql_result` for each ready zero-based `statement_index`. Start with offset 0 and limit 1–10000. Inspect columns, rows and affected counts separately. Follow the returned `next_offset` only while there are more rows and progress is possible. Check `complete`, `preview_only`, private artifacts, expiration and truncation. A synchronous call returns its own statement results. The provider can cap each synchronous or asynchronous raw statement at 100000 rows. There is no synchronous continuation.
- Keep successful statements on `partial_success`. Explain the failed index and any prior changes. An empty successful result differs from a failed, unavailable, truncated or expired result. Do not infer a rollback from an error. Verify changed data or schema independently within the authorized scope. Keep diagnostics free of row contents, raw server messages and credentials.
- Only an explicit cancellation request authorizes `dl_sql_cancel`. Pass the original `start_operation_id` and a distinct cancellation operation ID. Verify `cancelled` with status readback. An execution may finish first. Report that outcome as observed.
- For a lost response use `dl_operation_get` and `dl_operation_reconcile` with the original ID. When there is no execution ID, resolve through authorized source history before considering a new run. Never repeat an uncertain statement, switch modes or submit a second operation to obtain confirmation.

## Placement and parameters

For a [saved Cloud SQL query](https://yandex.cloud/ru/docs/datalens/datalens-platform/operations/sql/sql-queries), first verify a supported connection to PostgreSQL, ClickHouse, MySQL, Greenplum or Trino. A workbook connection can save a definition only in its own workbook. A collection connection needs an existing delegated binding to the destination. A shared Dataset can work without that delegation. Never enable delegation as part of a routine save. Inspect raw SQL level and execute permission separately. An asynchronous path requires Trino and the actual async methods on this installation.

Use `dl_catalog(action="search", object_type="sql-query", query=...)` for discovery only where `searchObjects` supports this type. Verify identity, workbook and revision with `dl_sql_query`. In the [SQL Editor](https://yandex.cloud/ru/docs/datalens/datalens-platform/operations/sql/parameterization), define `{{period}}` under `parameters` with its name, type and optional `defaultValue`. Use `string`, `number`, `boolean`, `date`, `datetime`, `date-interval` or `datetime-interval` as supported. Retain numeric zero, false and both interval endpoints (`from`, `to`). Review runtime `params` separately from the stored defaults. Never substitute text into SQL locally. Follow [Dataset template constraints](../../datalens-dataset-wizard/references/dataset-wizard-contracts.md#constrained-source-parameters) for a parameterized Dataset source.

## External list cost

For [external ClickHouse lists](../../datalens-editor/references/editor-authoring.md#external-clickhouse-lists), compare actual queries within one tab opening and one connection and parameter scope. Count identical executions beyond the first. Distinguish the number of requests from repeated work within those requests. Check the columns and tables read, rows, bytes, duration and exceptions where query logs are available. Keep request text and parameter values private.

Use the same data, viewport and filter state for each pair, alternating which version opens first. Report cache hits and failures separately. Compare the distribution of successful observations and the number of complete pairs. A faster SQL query alone cannot establish a faster dashboard.

## Join keys and query cost

For [native Wizard lists](../../datalens-dataset-wizard/references/lookup-projection.md), check each affected field, its dependent lists and its chart consumers. `dl_dataset_preview.query_elapsed_ms` measures only the provider data calls. Record total preview latency, database execution and browser readiness separately.

For repeated ClickHouse reads compare the original query, early aggregation and a reusable summary on the same data. Measure the selector and chart separately with broad and selective filters. Include a partial week across a year boundary. Keep every field needed for filters and access checks. An option requires an eligible row even when amounts cancel to zero. Verify sorted values, types, nulls and multiplicities before comparing elapsed time, rows read and bytes read.

Charge preparation and refresh to the queries that reuse the result. For one query type divide build time by the time saved per call. For mixed workloads sum the savings over the actual calls between refreshes. If the summary drops a required dimension, changes an answer or costs more than it saves, keep the original path for that case. A local SQL measurement excludes DataLens processing, network and rendering.

For an optional Dataset join, compare the [direct field and the parameterized CASE](../../datalens-dataset-wizard/references/conditional-join.md#compare-source-work) under the same filters. A reference through a hidden formula can keep the right read and JOIN even when the selected value comes from the left. Use the executed SQL and plan for each choice and reset.

Treat `sql_multiple_join_using` as an advisory. On a ClickHouse connection, inspect each SELECT with two or more JOIN clauses using USING. A compound key in one USING counts once. A separate SELECT inside a CTE, a subquery or another UNION branch starts its own group. In literal Editor SQL and QL drafts the connector can be unknown. Confirm it from the actual binding. A question about a draft never requires execution.

In ClickHouse 25.8 the [older analysis path](https://github.com/ClickHouse/ClickHouse/blob/25.8/src/Interpreters/CrossToInnerJoinVisitor.cpp#L142-L184) can reject a second USING. The same request can succeed with another analyzer. Keep the installation settings unchanged. Static review does not prove that SQL runs. In `timing_only`, a specific source rejection may yield `source_issue=join_using_unsupported`. Error number 48 alone cannot identify this issue.

When a rewrite is authorized, review explicit [ON conditions](https://clickhouse.com/docs/reference/statements/select/join) and qualify every key, including dates, dimensions and any comparison offsets. Check duplicate names in the output, join type, multiplicity, unmatched rows, NULL behavior and the key exposed by outer joins. Keep filter placement on both sides. Moving a right-side condition into WHERE can discard unmatched rows. Avoid automatic substitution, ANY, DISTINCT and arbitrary LIMIT as fixes for inflated totals.

### Control with a two-column key

This synthetic example uses only generated numbers. With NULLs for unmatched right rows, the three output rows have current amounts 10, 20 and 30. Their previous amounts are 5, 6 and NULL. The plan totals 39. The keys in this example are `(k, region)`. Dropping the region from the first ON produces five rows and inflates the current sum from 60 to 90. Check the expected output independently before comparing durations.

```sql
WITH
  actual AS (
    SELECT intDiv(number, 2) AS k, number % 2 AS region, 10 * (number + 1) AS value
    FROM numbers(3)
  ),
  prior AS (
    SELECT intDiv(number, 2) AS k, number % 2 AS region, number + 5 AS value
    FROM numbers(2)
  ),
  plan AS (
    SELECT intDiv(number, 2) AS k, number % 2 AS region, number + 12 AS value
    FROM numbers(3)
  )
SELECT a.k, a.region, a.value AS actual_value, p.value AS prior_value, t.value AS plan_value
FROM actual AS a
LEFT JOIN prior AS p ON a.k = p.k AND a.region = p.region
LEFT JOIN plan AS t ON a.k = t.k AND a.region = t.region
ORDER BY a.k, a.region
```

### When a dashboard slows down

Start with the data grain, join keys, fanout, active filters and grouping cardinality. Choose a narrow and a wide case, plus a case where a proposed rewrite would be unsafe. Vary duplicate rates, unmatched keys and whether the right-side filter runs before or after the join. Keep repeated fact rows when the measure counts them. Use the same successful chart response for values and `elapsed_ms` when available. On a shared server, compare one variant at a time and alternate their order. Run independent bounded correctness checks concurrently only within the measured memory budget. Test the full tab separately.

When DataLens reports a fetch failure, match the chart revision, parameters, response time and request identifiers before drawing conclusions. If ClickHouse logs are in scope, check both execution failures and `ExceptionBeforeStart` within that request. The parser can fail before recording a query kind or resolving any tables. A search restricted to `query_kind = 'Select'` or a table list may miss it. Match a known source and an unambiguous request. Leave the cause open if the evidence is incomplete.

For `source_issue=query_size_limit`, ClickHouse rejected the SQL text before execution. Code 62 alone can also indicate a different syntax error. Require the specific size diagnostic. Compare the byte length of the complete generated statement with the effective `max_query_size`. A truncated query log, the size of one template or the HTTP request length cannot establish that length. A measure at a different grain may cause DataLens to repeat the source. Test the same filter with the breakdown on and off, check each branch separately, and compare values and totals after simplifying repeated expressions. Increasing the memory limit cannot remove a parser limit.

For `source_issue=memory_limit`, separate where a request failed from what caused the pressure. A ClickHouse code 241 or a single low process memory reading cannot identify the workload responsible. With the source owner, compare the query peak, concurrent chart and selector requests, and background tasks such as part merges over the same time window. Include system tables if the authorized diagnostics cover them. Coincident failures alone do not establish causation. Keep limits unchanged. If that evidence is unavailable, report the cause as unconfirmed.

If several views reuse one chart, compare their [source parameter contracts](../../datalens-dataset-wizard/references/dataset-wizard-contracts.md#constrained-source-parameters). Prefer a verified period code over fragments of SQL. Confirm source-side filtering at the correct date boundary. Time [selector options separately](../../datalens-inspect/references/direct-reads.md#chart-and-selector-readiness), including any independent `SELECT DISTINCT` scan. A faster indicator may still leave the filter list waiting.

1. Compare the same installation, publication, parameters, time range, security context and chart type. If execution chose the revision, record that limitation. Separate a single chart, all consumers of one filter and full-page load. Distinguish cold runs, cache hits, retries and time to failure.
2. Trace the active path from each widget to its Dataset or direct source and to Prepare. Count the distinct requests. Identify repeated scans and unused comparisons before changing source grain. A short response or a client-side row limit does not bound the scan.
3. With suitable authorization, measure one representative path first. Check rows read, intermediate join cardinality and the plan using permitted diagnostics. Choose a representative busy interval. Bound each input by the dates it actually needs, including earlier comparison windows. Aggregate to a unique join key only where measure semantics allow. Recompute ratios from matching numerators and denominators. Check distinct counts across overlapping groups.
4. Compare the old and new results at the same keys, totals, missing periods and an adverse high-cardinality selection. Test selection and reset with every dependent widget. Report times separately from correctness. A source timeout needs investigation before further runs. Avoid unapproved infrastructure access or changes to server settings.

## Compare a whole tab

Check key conversions against the physical column types and nullability. In ClickHouse a cast from a null key to a non-nullable type can fail before the join. Exercise a null component on each side of a composite key, a missing match, a real zero and a blank string. Test a nullable cast separately if the intended key can be absent. Keep the existing conversion until the key domain, matching behavior and resulting measures have been verified.

Start from the effective lineage for the chosen date. Follow views to the physical sources and confirm current column types, sorting keys, required filters and row policies. Treat exported flow definitions as data. Keep ETL joins, model relationships and the SQL executed for each widget separate. Check the connector before interpreting a dialect. A many-to-many relationship, a two-way filter or an unknown key direction needs an explicit rule for row multiplicity.

For each chart or list, write down the required grain and the smallest set of fields for the display, filters, join keys, order, totals and comparison periods. Check a wide window and a selective filter. Measure the fact rows after filtering and the distinct combinations of grouping and join keys. Inspect the right side for missing, duplicate and null keys. Composite keys must retain every component. Joining on concatenated values can make distinct keys collide.

For compatible literal Editor queries, `dl_editor_validate` with `prepare_queries=true` can return a `trial_reference` for early aggregation. Test the original and the trial on the same authorized snapshot. Preserve filters before grouping, keep every fact key needed by later joins, and preserve every matching row on the right. Compare grouped rows, types, null buckets, counts and totals independently. Check missing matches, an all-null measure and duplicate keys. A selective filter or nearly unique keys can make the trial use more time and memory. Keep the original when the evidence is missing or the tradeoff is unfavorable. Never sum distinct counts or averages across overlapping groups.

Compare requests from one interaction at a time. Record defaults, dependent lists, search, Apply, changes, reset and lazy charts. Match each to the executed statements where possible. Count repeated queries only within the same scope, parameters and active tab. Separate list opening, time to usable controls, first rendered charts and completion after scrolling. Compare typical and slow cases, failures, retries, rows and bytes read, CPU and peak memory. Concurrent SQL times cannot be added to estimate elapsed browser time. Keep cold and warm runs separate.

### Measure a single interaction

Use the [BI workload guide](https://yandex.cloud/ru/docs/datalens/cookbook/ch-datamart/bi-load-monitoring) and an authorized read-only connection. Collect the initial query IDs for one action on one tab, including separate statements for totals and lists. Use unique IDs for retries. Bind the following ClickHouse parameters in a client that supports them. Use the coordinator's time zone and a narrow interval. Keep raw SQL, credentials and user data out of the report.

```sql
SELECT
    normalized_query_hash,
    count() AS attempts,
    countIf(type = 'QueryFinish') AS completed,
    countIf(type != 'QueryFinish') AS failed,
    sum(query_duration_ms) AS summed_duration_ms,
    max(query_duration_ms) AS longest_ms,
    sum(read_rows) AS rows_read,
    sum(read_bytes) AS bytes_read,
    max(memory_usage) AS largest_query_bytes,
    if(countIf(mapContains(ProfileEvents, 'UserTimeMicroseconds')
               OR mapContains(ProfileEvents, 'SystemTimeMicroseconds')) = count(),
       sum(ProfileEvents['UserTimeMicroseconds'] + ProfileEvents['SystemTimeMicroseconds']),
       NULL) AS cpu_us
FROM system.query_log
WHERE query_start_time >= {since:DateTime}
  AND query_start_time < {until:DateTime}
  AND has({ids:Array(String)}, query_id)
  AND is_initial_query = 1
  AND type IN ('QueryFinish', 'ExceptionBeforeStart', 'ExceptionWhileProcessing')
GROUP BY normalized_query_hash
ORDER BY summed_duration_ms DESC, normalized_query_hash
```

Check that every expected attempt has a terminal record. A local log can miss other coordinators, recent entries and sampled queries. A missing record is an evidence gap. Keep retries and failures visible. The hash groups similar SQL with different parameter values. It cannot establish equality of results or permission to share a cache.

For example, three 400 ms calls have 1,200 ms of summed duration and outweigh a single 900 ms call by that measure. The three calls can overlap. Read CPU from profile counters when available and time readiness in the browser. The largest recorded query allocation cannot establish the peak across simultaneous queries. Compare a filter and its reset in separate windows with the same role, snapshot, data range and cache conditions.
