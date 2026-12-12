# Checking data against a selected revision

Use the selected installation's `dl_method_schema` and `dl_capabilities` before requesting data. Confirm the dataset, source, grain, unique key, time zone, field GUIDs, formulas, filters, extract and effective row-level access. Establish the expected result before querying.

## Branch and historical revision

Use `branch="saved"`, `branch="published"` or `revision_id` where the active method supports that choice. Never combine a branch and a revision. A selected saved or historical version can query the source directly. Published and default reads may use an older extract. Keep the observed metadata revision and freshness warning. If a deployment has no revision argument, a default query proves only the observed rows.

A dataset branch read can require two metadata calls. Check the object ID before following its pointer, the returned `revId` against the second request's `rev_id`, and the selected pointer against that response. A historical selection requires the exact returned revision even when it happens to match a current pointer. Resolve mismatches by reading the selected version again before querying. Do not supply a replacement identity, branch, scope, workbook or revision in a content patch.

## Evidence

1. `dl_dataset_validate` checks field declarations locally. For an authorized provider check use the saved dataset ID and `provider=true`. A refreshed candidate must be reviewed and saved separately.
2. Use `dl_dataset_preview` with matching GUIDs, source parameters and filters. Include all sort columns and an actual unique tie-breaker for multiple pages. Inspect boundary and duplicate warnings. A stable order does not isolate a changing source.
3. Use `dl_chart_data` with the same period and scope. Keep each table's schema and positional rows together. Check repeated labels, numeric strings, nulls and Editor `rawData`. The display limit and a provider page are separate bounds. Check all relevant pages before claiming completeness.
4. Compare key sets and measures against the expected result even when row counts match. Recompute distinct and weighted totals at the correct grain. Distinguish missing history, an empty period, stale data, failed access and a measured zero.

An API error, a data limit or a withheld sensitive result cannot establish an empty table. Report which branches and sources were actually observed. Verify saved, published and visual evidence separately. [Tool reference](tools_en.md) · [Acceptance](editor-authoring.md#composition-and-verification).

[Archived edition for v1.7.2](https://github.com/ADIKANT/datalens-dev-mcp/blob/v1.7.2/docs/data-validation.md)
