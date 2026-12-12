# Dashboard layout

Start with the [typed placement example](../../skills/datalens-dashboard/references/composition.md#native-placement-in-api-v3). A single analytical widget owns the visible title and methodology hint. Group alternate charts in one widget with distinct inner tab IDs and titles, individual hints and exactly one primary tab. Keep their filters and links when reordering.

Place selector labels on the left. The recommended maximum sum of widths is 94% per logical row, leaving room for gaps. One row uses height 2, two rows height 4. Split dense groups by business meaning. Native member widths use percentage placement. A freshness block may have its own width and height. Apply immediately by default and keep an explicitly requested Reset on the right. An empty selection usually means all permitted values. Check its declared meaning and avoid restoring an initial value on every rerender.

Maintain existing native geometry, namespaces, global controls and unaffected links. Verify both saved and published entry states where requested. Check actual data and [rendered behavior](../../skills/datalens-dashboard/references/decision-quality.md#evidence-and-interactive-acceptance) for every affected view. A static screenshot cannot establish scrolling, synchronization, selection or hover behavior.
