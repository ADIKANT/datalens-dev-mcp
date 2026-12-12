# Connecting a source and preparing fields

Inspect the source through `dl_object_get`. Verify the active installation, connector type and settings, SQL mode, supported source types and connector access. Use `dl_method_schema` for the applicable provider method. Cloud and Enterprise can expose different source types or nullable fields even on the same API version.

1. Preserve the existing connection and dataset where they fit. Identify the actual table, subquery or supported managed source. Check dialect, extraction, time zone and permissions.
2. Confirm source-field types and relationships before assigning dimensions and measures. Record the grain, key, null semantics and expected join multiplicity.
3. Use stable field GUIDs. Define formula dependencies, aggregation, denominator and unit. Keep repeated aggregations on one physical field where possible. Preserve unknown provider extensions in an addressed edit.
4. Compare the selected saved or published schema with the queried data. Check typed [validation and freshness](../data-validation.md) and downstream dependencies before deleting or renaming fields.

[Connection rules](dataset_connection_official_notes.md) · [Wizard integration](wizard_charts.md)

[Archived edition for v1.7.2](https://github.com/ADIKANT/datalens-dev-mcp/blob/v1.7.2/docs/datalens/datasets_connectors_fields.md)
