# Dashboard titles and hints

Set `visible_title.owner` and `hint.owner` to `widget` by default. Keep technical object names distinct from short visible headings. Use `dashboard.hide_dash_title=true` on a new dashboard unless the project or current request overrides it.

Each analytical widget tab carries its own visible title and a concise methodology hint when its meaning is known. Check native `hideTitle`, `enableHint` and `hint`. Point tooltips show data. For alternative views use a single widget with multiple named chart tabs. Existing in-chart owners can remain where intentional. Never display the same title twice.

Missing explanations warrant a scoped warning. Resolve this from real formulas, units, denominators and exclusions. Preserve manual decisions and unrelated code. See the [visual standard](../../skills/datalens-dashboard/references/decision-quality.md) and [placement example](../../skills/datalens-dashboard/references/composition.md#native-placement-in-api-v3).
