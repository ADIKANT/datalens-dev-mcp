# Advanced Editor rendering contract

Check the [Editor methods](advanced_editor_methods.md) and the active chart variant. Use the [Advanced guide](advanced_editor_template_guide.md) when a custom renderer is justified.

## Render Lifecycle

1. `sources.js` defines data bindings and query output names.
2. Top-level `prepare.js` reads loaded data and params, normalizes rows, performs
   aggregation, builds tooltip rows, and creates a compact serializable `model`.
3. `module.exports` exposes `render: Editor.wrapFn({args, fn})`.
4. The wrapped `fn` receives chart options as its first argument. Template
   convention is:

```js
// Передаём в отрисовку компактную модель без обращения к источнику.
const model = {rows, style};

module.exports = {
  render: Editor.wrapFn({
    args: [model],
    fn: function(options, data) {
      return Editor.generateHtml('<div>...</div>');
    },
  }),
};
```

The canonical shape is `render: Editor.wrapFn({`, `args: [model]`,
`fn: function(options, data)`, and `return Editor.generateHtml(...)`.

## Correct `wrapFn` Usage

Wrap only callbacks that DataLens executes later:

- `render`
- `tooltip.renderer`
- event callbacks such as click handlers, when explicitly needed

The callback must be self-contained. Anything it uses must be:

- defined inside the callback;
- a standard JavaScript global such as `Math`, `Number`, or `String`; or
- passed through `args` as serializable data.

Imported helpers, top-level helper functions, and top-level constants are not
safe inside the wrapped callback unless their values are passed through `args`.

## What must not be wrapped

These parts must not be wrapped:

- source/data binding in `sources.js`;
- top-level prepare-time data normalization;
- schema/config objects;
- table `prepare.js` for `table_node`;
- Markdown `prepare.js`;
- control definitions unless a specific control callback is required.

## Correct Return Behavior

- Advanced `render` callbacks return `Editor.generateHtml(...)`.
- Do not export `render: Editor.generateHtml(...)` directly.
- Do not return raw DOM nodes unless immediately wrapped in
  `Editor.generateHtml(...)`.
- `table_node` returns `{head, rows}` and must not use `Editor.generateHtml`.
- Markdown returns `{markdown}` and must not use `Editor.wrapFn`.

## Data Access Pattern

- Read data with `Editor.getLoadedData()` at prepare time.
- Normalize event-stream rows from metadata plus row events before array
  operations.
- Use `Editor.getParam(name)` or `Editor.getParams()` for normalized params.
- Do not mutate the params object. `Editor.updateParams(params)` is last-resort
  interaction logic and should not appear in standard chart templates.
- Resolve dataset and connection aliases with `Editor.getId(alias)` only when `Meta.links` declares the alias.
- Keep source limits and row reduction in `sources.js`/`prepare.js`; do not transfer unnecessary raw rows into `wrapFn.args`.

## Titles and help

For dashboards keep the visible title and the methodology hint on the widget's chart tab. Keep a point tooltip inside the visualization where it provides additional information. Do not duplicate a dashboard-level title in the body.

## Common failures

| Symptom | Check |
|---|---|
| Rendering fails after a successful save | Actual callback signature, serialized arguments and browser scope |
| Missing helper or variable | Move each required implementation into the callback or pass serializable values |
| Empty renderer with a populated source | Result shape, field aliases, null handling, source limits and actual selected revision |
| Incorrect comparison | Normalize intervals, alignment, units, history and denominator before rendering |
| Dense labels or clipped extremes | Reserve space for values, legend, axes, comparison traces and the current width |

Use `dl_editor_validate` before saving and `dl_chart_data` for the intended revision when supported. Test the complete renderer in the supported DataLens environment. An offline check cannot establish provider behavior. See [acceptance checks](template_quality_gate.md).
