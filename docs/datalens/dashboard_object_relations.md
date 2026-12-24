# Dashboard widgets, parameters and relations

Identify the native tab, widget, internal chart tab and source entry separately. Preserve stable IDs, aliases, parameters, exclusions, filter directions and unknown fields. Read direct dependencies through `dl_object_relations` in both directions. Continue pagination before claiming a complete set. For an overview use `dl_dashboard_snapshot` with its bounded continuation.

When composing new items follow the [native placement example](../../skills/datalens-dashboard/references/composition.md#native-placement-in-api-v3). A `chart_group` keeps one primary view and separate labels, explanations and parameters for the other views. Use automatic field widths and reserve space for the group's action buttons. Confirm field type and actual GUID in every relevant dataset. For cross-dataset actions map equivalent fields explicitly and prevent unintended cycles. Keep an existing `widgetTabIds` array when reading older single-ID metadata.

Use an addressed `dashboard_patch` for edits. Compare the proposed structure with `dl_object_diff` and verify saved and published readback separately. Test selection, clearing one filter, reset, scope, links and cross-filtering with observed data. Check every view and confirm unrelated widgets keep their previous values. A saved state for a specific dashboard can be reopened using `dl_entry_state_get`.

[Layout](dashboard_layout_contract.md) · [Titles and hints](native_titles_hints.md) · [Acceptance](../../skills/datalens-dashboard/references/decision-quality.md)

[Archived edition for v1.7.2](https://github.com/ADIKANT/datalens-dev-mcp/blob/v1.7.2/docs/datalens/dashboard_object_relations.md)
