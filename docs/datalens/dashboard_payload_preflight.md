# Reviewing a dashboard before saving

Read the selected edition's schema and the full current object before preparing an edit. Check the native definition generated for the requested API version. For v3 keep at least one dashboard tab and use the current annotation and theme settings for new definitions. Preserve unrelated fields on existing objects.

- Confirm each tab, global item, widget and chart tab ID. Map draft references to the intended objects. Check unique primary views, order, titles and hints.
- Preserve manual geometry. Validate bounds, visible overlap, selector rows, reset placement and remaining room. A styling warning must not silently change a business formula.
- Confirm dataset field types, alias mappings, default parameters, direction and exclusions. Check actual target chart tabs, including an existing array of IDs.
- Use `dl_object_diff` with an addressed `dashboard_patch`. Review the changed paths and the latest revision before saving. Structural or scope errors require correction. Nonblocking advice retains its path and message.

Inspect the saved state and all relevant chart data. Verify publication when authorized. Use [interaction checks](dashboard_interactions.md) and [native placement](../../skills/datalens-dashboard/references/composition.md#native-placement-in-api-v3) for visual review.

[Archived edition for v1.7.2](https://github.com/ADIKANT/datalens-dev-mcp/blob/v1.7.2/docs/datalens/dashboard_payload_preflight.md)
