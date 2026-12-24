# Native Wizard authoring

Preserve existing Wizard objects. Start new standard charts in Wizard. For a saved object read the full target through `dl_object_get`, including the selected revision, datasets, layers and native settings.

1. Resolve the actual dataset field GUIDs, dimensions, measures, aggregations and formats. Check aliases, sorting, filters and the source's available functions.
2. Inspect native features by visualization and installation through `dl_capabilities`. Select the [native options](wizard_chart_templates.md) supported by that type and layer. For a recipe use the [registered bindings](template_family_implementation_matrix.md).
3. Check the proposed object through `dl_object_diff`. Preserve missing or unknown settings that are outside the requested edit. Report any effect that cannot be represented in this installation.
4. Save with the latest revision guard, check the actual configuration and verify [data](../data-validation.md). When release is requested, publish the verified saved revision, then check published state and the rendered result.

Use [chart selection](../route-policy_en.md) and [field rules](datasets_connectors_fields.md) when evaluating a new design.

[Archived edition for v1.7.2](https://github.com/ADIKANT/datalens-dev-mcp/blob/v1.7.2/docs/datalens/wizard_charts.md)
