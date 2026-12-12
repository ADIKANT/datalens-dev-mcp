# Reviewing SQL used by Editor

Identify each source in `sources.js`, its actual connector, SQL dialect and fields. Preserve the text and escaping of supplied SQL. If generating a new statement, list the fields, limit the range early, use supported parameters and check grouped expressions. Explain the purpose of each connection and nontrivial filter in Russian comments outside SQL literals.

For ClickHouse check tuple access, nullable values, date and interval conversions, nested aggregates, alias collisions and the grain before joining additional rows. Validate that exact distinct counts and weighted ratios are appropriate for every total. A KPI, comparison, trend and detail table may need different queries.

`dl_editor_validate` checks authoring constraints locally. Verify actual results through `dl_chart_data` where the chart provides them. SQL Editor execution is a separate [reviewed SQL operation](../sql.md). Check source permissions, cost and side effects before running any standalone statement. Successful JavaScript parsing or saving cannot establish SQL execution.

[Archived edition for v1.7.2](https://github.com/ADIKANT/datalens-dev-mcp/blob/v1.7.2/docs/datalens/editor_sql_static_lint.md)
