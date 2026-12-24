# Saving, publishing and reconciling a change

[Русский](safe-apply.md) · [Tools](tools_en.md) · [Access](access_en.md)

1. Identify the target, authorized scope and delivery intent. Read-only excludes changes. Save-only excludes publication. An explicit request to change and publish authorizes those steps within its stated scope.
2. Read the complete current entry, published revision and dependencies. Check technology, permissions and requested scope. Preserve untouched fields and tabs.
3. Inspect the addressed edit with `dl_object_diff`. Save via `dl_object_update` with the current revision or create via `dl_object_create`. Use a unique `operation_id`. Re-read the object on conflict.
4. Check each result and verify saved settings and data. For authorized publication set `expected_saved_revision` on each item in `targets` for `dl_object_publish`. Re-read published state, verify data and extract freshness and inspect the rendered view.
5. For an incomplete or lost response inspect `dl_operation_get` and `dl_operation_reconcile`. Never repeat an unknown write with a new identifier. Distinguish provider acceptance from verified state.

For deletion use fresh dependencies and `dl_cleanup_preview`, the exact unchanged `confirmed_delete` in `dl_cleanup_apply` and a preservation check. A preview cannot expand authorized scope. [Administration](administration.md), [SQL](sql.md), [relocation](workbook-transfer.md) and [infrastructure](platform.md) each have separate checks for effects.

[Archived edition for v1.7.2](https://github.com/ADIKANT/datalens-dev-mcp/blob/v1.7.2/docs/safe-apply_en.md)
