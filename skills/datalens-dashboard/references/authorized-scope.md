# Authorized scope and delivery

Work from the exact dashboard project/subproject and reuse its configured installation. The current request defines target, effect, and stopping point. A clear instruction to edit and deliver authorizes the necessary scoped reads, validation, save/readback and requested publish/readback. A compact plan informs the user; it does not add a pause. Resolve routine details from project context, fresh readback and schemas.

| Request | Continue through |
| --- | --- |
| Analyze; change nothing | Scoped read and report only |
| Save a draft; do not publish | Validate, save, saved readback |
| Update and publish this chart; preserve neighbors | Scoped update, save/readback, publish-from-saved, published readback |
| Delete these exact test charts | Dependency preview, preserve checks, exact scope, delete and readback |

`confirmed_delete` is the exact machine delete set matching the authorized scope and fresh preview, not proof of a fresh human click. Resolve a request to clean unused objects in a named workbook to a safe exact set through dependency reads. Revalidate changed previews; stop when changed scope or preservation conflicts cannot be resolved within the request. Failed or uncertain deletion stops the remaining objects; reconcile instead of blind retry or recreation. A list-only request and an explicit preserve instruction prohibit deletion.

Ask only when the target or effect remains ambiguous, the solution materially expands scope (including shared-source meaning, visibility or other objects), explicit constraints conflict, or a human login/secret/platform action is required. Unknown KPI polarity can be neutral; it does not require a questionnaire. A dashboard request does not authorize upstream production database writes, ACL changes, or unowned objects.

Native permission events remain host-controlled. Automatic reviewer `outcome=allow` is not a pending human response. Do not bypass a refusal, modify global configuration, or edit external skills. An external design process remains external; do not attribute its requirements to this plugin or introduce a second domain approval ceremony.

For expired credentials, follow [authentication recovery](../../datalens-inspect/references/installation-and-sdk.md#authentication-recovery) through `dl_auth_refresh`. Its configured external-browser sign-in is distinct from editing dashboard content through Browser. Reuse current same-account login authorization; pause only for an actual host denial, required user password/MFA or unresolved scope.

## Choose the affected path

This is a decision map, not a sequence to execute in full for every task. Metadata-only changes take the short branch; source checks apply when the requested metric or fields depend on them.

```mermaid
flowchart TD
  A[Current request and exact project] --> B{Target known?}
  B -->|Yes| C[Read target and affected bindings]
  B -->|No| I[Inventory requested workbook with completeness]
  I --> C
  C --> D{Requested change}
  D -->|Metadata| M[Narrow patch]
  D -->|View or filter or Editor| V[Relevant tabs, subtype and bindings]
  D -->|Metric or fields| S[Current physical source, GUID, type, grain and unit]
  S --> P{Source ready in this connection?}
  P -->|No| Q[Complete independent work; name dependent remainder]
  P -->|Yes| V
  V --> F[Minimal draft and diff]
  M --> G{Fresh state, scope and authority sufficient?}
  F --> G
  G -->|No| R[Resolve changed fact or scope]
  G -->|Yes| W[Save selected change once]
  W --> E{Outcome known?}
  E -->|No| U[Retain receipt and reconcile; no blind replay]
  E -->|Yes| K[Verify affected fields and revision]
  K --> N{Publication requested?}
  N -->|No| Z[Report saved state]
  N -->|Yes| J[Check publication scope; publish exact saved revision]
  J --> H[Published readback and affected data or UI check]
```

## Narrow change sequence

1. Read the exact object and saved/published branch needed for the request.
2. Identify the properties authorized by the latest request, including cancellations.
3. Build the smallest delta addressed by native IDs; keep unknown fields, chart types, globalItems, sibling group controls, untouched tabs and manual width/height.
4. If the revision changed, reread and rebase only your delta on that state. Never retry a stale full snapshot or remove the revision guard.
5. After save, compare both changed properties and untouched state against the fresh baseline.
6. Before publish, inspect all saved-versus-published differences, not only your delta. Apply the publication boundary below.

For example, if a user cancels intermediate payment/funnel views and retains Orders and Returns, keep those two views and all required detail columns. Remove only the now-cancelled view branches and parameters within scope; an earlier plan must not recreate them on continuation. A shorter hint must retain the metric definition and relevant limits, not completion prose.

## Saved state, publication and restoration

Retain the complete snapshot privately when preservation or replacement needs it; a compact view is not a replacement payload. Read the current saved identity/revision and compare the affected state before writing. After each write, use the verified resulting revision for the next dependent action; a sign of drift needs an addressed refresh, not another full project/history read.

Saved and published are separate states. Before publication, compare the saved/published differences within the object being published, including differences outside your patch. Publishing the exact saved revision can also release someone else's unpublished work. Proceed only when all differences fall within the authorized publication scope; otherwise name the conflict and retain the verified saved result. Do not copy the old published snapshot over newer saved work.

For a temporary change or restore, record your own delta and its before/after values. Freshly read the target, verify that the fields you changed still have your expected values, and apply only the inverse of that delta. Preserve intervening unrelated changes. If those preconditions no longer hold, stop restoration with the exact conflicting paths; never replace the whole object with an old snapshot. Apply the same publication-scope check before publishing a restore.

## Unknown outcomes and repeat effects

Another write attempt requires reliable `not_applied` evidence (a proven pre-dispatch failure or a confirmed provider rejection with no possible earlier effect), or separate informed user authorization for another possible effect after explaining the duplicate risk. This evidence permits an in-scope corrected attempt; it does not add automatic writer retries. An attempted but unsuccessful reconcile, `identity_lookup_unavailable`, a lost object ID, and absence from inventory or name search do not prove non-application. A new `operation_id` does not make a repeat safe; general workbook authorization does not accept duplicate risk.

Keep the original operation ID and receipt. Inspect its prepared identity/destination, client reference, significant fields and content hash; do not print full source. Reconcile exact targets when available. If reliable identity is unavailable, retain unknown and continue independent authorized work. Do not recreate the missing-ID object to finish a batch. A documented provider idempotency guarantee can permit replay with the same key, but the presence of an operation_id in this plugin is only a local receipt binding and is not such a guarantee.

New workbook dashboard creates persist an opaque per-attempt correlation marker in
`entry.meta.datalens_dev_mcp_create_id` and the final expected content before
sending. A lost-ID result triggers one bounded read-only recovery scan; later
`dl_operation_reconcile` uses the same marker automatically. Recovery requires a
complete workbook inventory, all candidate reads and a unique matching marker,
then full content readback. A match with changed content retains the recovered ID
and applied effect, but does not report verified completion. Copies, partial
reads and missing markers remain uncertain. Imported dashboards receive a fresh
marker while retaining other metadata. This is not a provider idempotency key.

Historical receipts without that marker cannot acquire it retroactively.
`investigate_create=true` reports currently observed name candidates and coverage;
no candidates means not observed now, not historical non-application. Repeat
read-only investigation only when visibility or evidence changes. The API's
`getAuditEntriesUpdates` lists last-updated entries, not transaction status by
request ID; request/trace correlation requires provider audit evidence.

The validator's dashboard wire artifact is the SDK template before the per-attempt
metadata marker. Its report names the runtime-added field; the dispatched request
hash may differ. The receipt freezes exact expected content before dispatch.

`not_dispatched` with `not_applied` describes a proven preparation failure. A confirmed provider rejection may instead be `dispatched` with `not_applied`; a missing response, failed readback or possible earlier composite effect remains unknown. Inspect both per-item and overall outcomes; never replay completed items in a partial batch. Historical unknown receipts remain unknown without new evidence.

For cleanup only, the typed `repeat_of` references provide the separately authorized repeat path described in [maintenance boundaries](../../datalens-maintenance/references/boundaries.md). Keep the original unknown receipts and current versions; do not substitute a new operation ID alone. A single SDK mutation that fails during connection or pool acquisition before request bytes is `not_dispatched`/`not_applied`. A write/read timeout, lost response, or later connection failure after an earlier composite effect remains unknown. No case adds automatic mutation retries.

## Compact continuation

Read the exact project's current `AGENTS.md`/`CONTEXT.md` when present, reusing them while current. For a handoff from another task, start with its available short summary or named artifact. Recover the result, accepted decisions, IDs/revisions, remaining work and exact evidence location; read only the missing turns next. Use the current host tool schema for pagination and turn/output limits, not a remembered argument bound. Do not combine several bounded histories or instruction files into one unbounded output; project/filter each result before returning it to the model.

Keep a short private continuation note for a long task: current scope; exact targets and branches; accepted decisions and source version; verified results; uncertain operation IDs; remaining objects; and conditions requiring a fresh read. Do not add a mandatory manifest, memory service or persistent unvalidated cache. A current bounded request is authority for that scope; an old plan is context, not authority for a new write, publish, or cleanup.

After compaction, restore that short note and revalidate mutable facts selectively. A new revision or manual edit invalidates the affected object's saved state; a runtime change invalidates active-runtime evidence; a scope change invalidates the coverage boundary. Keep stable decisions and already verified independent objects. Treat each related source named in the current continuation request as a separate evidence obligation. Read the entity and properties that establish its current state; finding its identity or listing its children does not verify its metadata. If the response omits a required fact, use an addressed object read or report that fact as unresolved. A reconciled write does not close remaining source checks.

When the user narrows or cancels effects during a pending operation, stop dispatching newly cancelled writes. Cancellation of a UI call is not proof that a remote effect was cancelled or undone. Preserve the operation ID and receipt; reconcile an already dispatched effect using `dl_operation_get`, `dl_operation_reconcile` and exact readback before deciding what happened. Continue independent authorized reads. Do not clear receipts, repeat an unknown write after compaction, or claim rollback without evidence.

For multiple workbooks/projects, keep each project's exact root, workbook and object identities separate. Track every requested target from the start; a missing dependency in one does not block independent authorized work in the others. For a request covering six workbooks, account for all six before reporting the result. Maintain one row per requested target:

| Project / workbook / object | Required change | Evidence | Remaining |
| --- | --- | --- | --- |
| `project-a / workbook-a / chart-a` | Rename title | saved readback at current revision | publish only if requested |

If a batch stops with `rate_limited`, respect `retry_after_sec` on the affected result. Distinguish local admission (`stage=local_rate_limit`) from a provider response (`http_status=429`). `rate_limit_deferred` marks an item the server never sent. Check `dl_operation_get` for returned writes and reconcile uncertain items before continuing. Resume a failed or partial batch with the identical request and operation ID. Keep completed items in that request so their positions and dependency bindings stay intact. A changed request needs fresh evidence and a separate operation ID. Never replay a write with an unknown outcome.

Do not claim overall completion until every target has a row and no required remainder. Use compact operation results (changed fields, revision and readback boundary); open `dl_operation_get(include_detail=true)` only for an unresolved detail. An update with `no_change` matched the fresh saved state. For a dashboard, Wizard or Editor publication, `no_change` with `fresh_published_read_no_write` means full saved and published reads matched the requested revision and content. Neither case sends a write. For `published_readback_mismatch` recheck both branches and the intended target. Keep API save/readback, publish/readback, data proof, and Browser proof as separate evidence. A visible selector, Editor, or layout change needs relevant rendered verification; a metadata-only update does not require a full Browser tour.

Scale the final response to the request: a single rename needs the result and relevant readback, while a multi-project task needs per-target change, save/readback, requested publish/render and exact remainder. A status question or compaction continues the existing task unless the user changes it; keep accepted formulas and units rather than asking again.

Ordinary create/update/publish calls share `DATALENS_OPERATION_BUDGET_SEC`
(default 120 seconds, maximum 180) across credentials, preflight, effects and
readback. A deadline preserves the operation ID and available receipt; it does
not free the worker or authorize replay. An ACK remains applied when readback
fails. A `receipt_storage_failed` reply contains in-memory IDs/outcomes which
must be retained: durable state may be older. Reconcile after the worker unwinds.


### Applied historical writes

`dl_operation_reconcile(operation_id=...)` never repeats a provider write. A
retained provider ACK can establish `effect_outcome=applied` even when later
content no longer matches. For an ordinary update/publish or an acknowledged Dataset create, a complete exact
current read and verified provider/target scope can return `status=resolved`,
`verification_status=historical_content_unverified`, `write_verified=false`,
and `write_replayed=false`. This releases the historical hold; it does not
claim the old desired state is current or historically verified. Retained
history preserves prior errors, intent and readback. Read the current full saved
object, preserve manual changes, and submit an intentional narrow change with a
fresh `expected_revision` and a new operation ID. A stale revision cannot pass.
Unknown effects and asynchronous connection provisioning remain held. A new ID,
empty inventory or newer revision alone never establishes the old effect.

Manual parameter inputs (`sourceType=manual`, `elementType=input`) do not accept
`source.fieldType` in SDK 3.0.0. Omit that field; retain `fieldName`, defaults and
required business settings. Reconciliation normalizes only the known legacy
`fieldType=string` on this exact variant; Dataset/date controls and other fields
remain exact. A compact `readback_diff` and `verification_checks` distinguish
missing fields, content mismatch, identity, branch, completeness and revisions.
