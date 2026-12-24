# Using a recipe in a project

1. Confirm the question, correct unit, grain and expected behavior when data is missing. Preserve the target technology and any manual changes. Check the [selection guide](chart_selection_decision_matrix.md).
2. Inspect `dl_authoring_defaults` for the intended family. Check the [registered bindings](template_family_implementation_matrix.md), supported settings and actual field types.
3. Prepare only required fields. Reuse verified dataset GUIDs and source aliases. Compile through `dl_compile_recipe`. Inspect warnings and review the draft or local artifact. Keep its digest and installation scope.
4. For edits use `dl_object_diff` on the full current object. Save the addressed change, then verify the actual output. Follow the [acceptance checklist](template_quality_gate.md).

[Archived edition for v1.7.2](https://github.com/ADIKANT/datalens-dev-mcp/blob/v1.7.2/docs/datalens/chart_template_playbook.md)
