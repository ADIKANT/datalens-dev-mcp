# Authoring an Advanced Editor visualization

Preserve existing Editor variants and user-authored tabs. For a new chart check the native alternative and the selected installation's tab schema first. Keep user calculations and labels outside the render callback. Use two-space indentation and a target line length of 100. Break generator-owned HTML, SVG and SQL expressions into logical segments. Never split a user's literal to satisfy a line length target.

1. Declare only required links. In `sources.js`, explain in Russian which source each alias selects and how period, category and other nontrivial filters affect the query.
2. In `params.js` keep the expected export shape. Preserve comments, string escaping and reserved parameter names.
3. In `prepare.js` distinguish unavailable sources, empty results, gaps and zeroes. Explain calculations, comparison windows, units and non-additive totals. Use `Editor.setRawData` only for an appropriate verifiable representation.
4. Pass a small serializable model to `Editor.wrapFn`. Keep callback functions self-contained. Adapt label density to real space and render themes through DataLens variables.
5. Run `dl_editor_validate`, inspect `dl_object_diff` and read the changed tabs back after saving. Validate actual behavior through [data checks](../data-validation.md) and [browser review](../editor-authoring.md#composition-and-verification).

[Methods](advanced_editor_methods.md) · [Rendering contract](advanced_editor_contract.md) · [JavaScript rules](../../skills/datalens-editor/references/javascript.md)

[Archived edition for v1.7.2](https://github.com/ADIKANT/datalens-dev-mcp/blob/v1.7.2/docs/datalens/advanced_editor_template_guide.md)
