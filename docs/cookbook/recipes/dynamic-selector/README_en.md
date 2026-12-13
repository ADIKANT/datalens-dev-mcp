# Dynamic selector

[Русский](README.md) · **English**

[← Cookbook](../../README_en.md) · [Web](https://adikant.github.io/datalens-dev-mcp/recipes/dynamic-selector/?lang=en)

![Dynamic selector](preview_en.svg)

Options come from a dataset source.

## When to use it

A dictionary that updates with the data.

## Specific behavior

Duplicate values are removed; title may be null.

## Sources contract

| Alias | Purpose | Type / format | Null behavior | Example |
| --- | --- | --- | --- | --- |
| `value` | Stable option value written to Params | `string` / stable option key | The option is discarded | `"segment_a"` |
| `title` | Displayed option label | `string` / display label | value is used | `"Segment A"` |

## What to change

Set the dataset in Meta, then check the fields in Sources and parameter names in Controls.

## Files

- [`meta.json`](code/en/meta.json)
- [`params.js`](code/en/params.js)
- [`sources.js`](code/en/sources.js)
- [`controls.js`](code/en/controls.js)
- [`schema.json`](code/en/schema.json)
- [`example_input.json`](code/en/example_input.json)
