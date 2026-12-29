---
name: datalens-maintenance
description: Use for DataLens collections, folder and workbook moves, entry locks, native export and import, backup and recovery, dependency-safe cleanup, standalone HTML Pages, or publishing Cloud DataLens skills. Not for Editor HTML cells, host plugin installation or RLS identity lookup.
---

# DataLens Maintenance

For a Cloud `datalens_skill` entry follow [skill publication](references/cloud-skills.md). For changes to a Page's dataset access check [linked datasets](references/html-pages.md#linked-datasets). For an acknowledged structural deletion with incomplete verification follow [read-only confirmation](references/boundaries.md#confirm-an-acknowledged-container-deletion).

Keep each operation receipt in the [profile that issued it](../datalens-inspect/references/installation-and-sdk.md#choose-the-active-contract). If a prior save is unresolved, [read the operation and its items](../datalens-inspect/references/direct-reads.md#reconcile-without-replay) before any new change. Check the destination contract separately for a transfer.

For a transfer to another installation or agent, use [a scoped, runnable handoff](references/portable-handoff.md). Verify identity, parent, rights and required capabilities. Record incidental label changes without renaming or blocking a verified target. Respect an explicit naming requirement. Distinguish a first deployment from continuation on saved objects. Include the verified sources, ready commands, expected revisions and a minimal check for each changed behavior.

Read [maintenance boundaries](references/boundaries.md) for backup completeness, dependency previews and supported administration. For standalone HTML reports load [HTML Pages](references/html-pages.md); a reference describes a contract, not proof that this installation exposes it.

Work from the exact project/subproject. Inventory the requested scope completely when discovering a set or claiming a workbook-wide backup/cleanup; retain partial/unresolved results. Exact known backup targets need only their addressed readbacks. Exact known cleanup candidates need a fresh complete dependency preview and preserve checks, not an additional workbook inventory. A partial listing cannot prove absence; reuse sufficient current evidence. An administration inventory or exact Page metadata question needs only the corresponding addressed reads; it does not start a cleanup or visual cycle. Do not repeat completed cleanup merely to validate another change.

Follow [authorized scope and delivery](../datalens-dashboard/references/authorized-scope.md) for effects and multi-object completion. Route licenses, permissions, delegation, metadata audit, embedding and subscriptions to `datalens-access-admin`. Route ordinary reads and cloud RLS subject resolution to `datalens-inspect`, dashboard composition to `datalens-dashboard`, native fields/charts to `datalens-dataset-wizard`, and HTML inside JavaScript charts to `datalens-editor`.

For a [rate-limited batch](../datalens-dashboard/references/authorized-scope.md) separate a local request limit, an HTTP 429 response and deferred items. Check for an acknowledged write before attempting any continuation.

For unknown effects follow [repeat-effect recovery](../datalens-dashboard/references/authorized-scope.md#unknown-outcomes-and-repeat-effects): only proven non-application or separate informed repeat authorization permits another attempt. Failed reconciliation, absent inventory and a new operation_id do not make a retry safe.

For installation switching, version and service account diagnostics use [one active installation](references/boundaries.md#one-active-installation). Follow the observed contract and scope. Do not request keys, tokens or signed links in chat.

For Enterprise upgrades, connector changes, model restrictions and UI-only features, use [edition-specific checks](references/edition-checks.md).
