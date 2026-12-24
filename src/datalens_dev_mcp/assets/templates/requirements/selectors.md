# Selectors

Record selector names, parameters, options, defaults, widths, and affected
widgets.

| Selector | Role | Parameter/field | Default | Width | Affected tabs/objects | Update behavior |
| --- | --- | --- | --- | --- | --- | --- |
| `<CONTROL_KEY>` | `<PERIOD_COMPARISON_GRAIN_FILTER>` | `<PARAM_OR_FIELD>` | `<EMPTY_MEANS_ALL_OR_VALUE>` | `<PERCENT>` | `<EXPLICIT_IDS>` | `<MANUAL_OR_EXPLICIT>` |

Rules:

- use left labels and automatic widths with room for the actual buttons. Check the final control and every action at the narrowest supported size.
- one calendar Period control owns the selected interval;
- Comparison is separate, contextual to Period, and falls back only to a valid option;
- empty selection means all when the business contract allows it; do not invent a magic `All` value;
- controls do not mutate parameters during recalculation and defaults live only in initial/reset state;
- apply immediately by default. Keep explicit apply and reset behavior when requested.
