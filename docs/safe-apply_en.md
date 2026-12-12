# Safe Apply

> **Historical reference.** These workflows and names have been retired. Use the [current tools](./tools_en.md) or [русский справочник](./tools.md).

<details>
<summary>Archived design and prior examples</summary>

> Archived pre-1.0 runtime documentation. Its manifest/task lifecycle is not the current contract. Use [direct operations](usage-flow_en.md) and the installed `tools/list`.

[Русский](safe-apply.md) · **English** · [Workflows](usage-flow_en.md) · [Safety](local-only-safety-model_en.md)

Safe Apply connects the original user request, exact target, current revision, DataLens API request, and readback results.

## Sequence

1. Read the target object and relations.
2. Check object type, ID, and saved revision.
3. Build the change over current state.
4. Validate the payload and project materials.
5. Create a plan with normalized mode, target lock, and SHA-256 of the original request.
6. Re-check write/save/publish settings immediately before writing.
7. Save.
8. Read saved state and verify the result.
9. If the task requires publishing, first build and validate publish actions
   for the complete group from saved readbacks.
10. Execute the validated publish group and read every published object.
11. Verify visible changes in the DataLens UI.

An explicit create, fix, update, enhance, or redesign request for a known object authorizes ordinary save and publish within this sequence. The server does not ask again before those steps.

## Request modes

| Wording | Result |
| --- | --- |
| audit, review, diagnose, inspect | Read and report |
| plan-only, dry-run | Plan without writing |
| save-only, no-publish, draft | Save and saved readback |
| create, fix, update, enhance, redesign | Save, saved readback, publish-from-saved, published readback |
| manifest action `retire_legacy_objects` | Deletion plan and exact machine scope |

The mode is stored in the plan and inherited by publish-from-saved. Publishing does not run when the original request was `save-only` or `no-publish`.

## Plan and target lock

`dl_create_safe_apply_plan` writes a plan inside the project root. It records:

- normalized operation mode;
- SHA-256 of the original user request;
- exact target type and ID;
- expected revision and branch;
- changed fields and desired overlay;
- API methods and expected readbacks;
- validation results and blockers.

`dl_execute_safe_apply` receives `plan_path`. Before RPC, it reads the target again, verifies the target lock, and overlays the requested change on current state. IDs, revision, chart technology, and unknown fields are preserved.

After the fresh merge, the request is conservatively projected through the
specific API method schema. Read-only fields are removed only where a closed
schema requires it; extensible `data` remains intact. Execution evidence records
RFC 6901 `dropped_paths` and the final request SHA-256.

Lists merge only through an explicit `overlay_merge_contract`: `replace`,
`merge_by_identity`, or `preserve` at an exact JSON Pointer. Layout and redesign
changes replace declared layout lists by default, so stale widgets cannot be
appended to the reviewed layout.

When `requirements/user_decisions.json` exists, the plan is bound to its
`decision_ledger_sha256`. A later user correction makes the old plan stale and
requires regeneration.

## Final payload and QA attestation

For `standard_dashboard`, `dl_validate_project` rebuilds the actual
Editor/Wizard payloads and dashboard composition. Its
`final_payload_attestation` binds routes, runtime, `title_mode`, selectors,
layout, tabs, and the complete dashboard payload. Safe Apply rejects a missing
or stale attestation, rewritten protected runtime, Wizard-to-Editor drift, a new
noncanonical dashboard, and any payload change after validation.

Final Browser `qa_attestation` is not a publish precondition. Safe Apply
publishes only from verified saved readback and performs published readback;
applicable API-first diagnostics and read-only Browser QA then bind the exact
fresh saved/published identities, final-attestation hash, composition hash, and
payload hashes. The pre-publish saved identity need not equal the new published
identity.

The attestation contains compact Browser-artifact hashes and a per-tab ledger
for activation, top, real scroll checkpoints, bottom, expected objects, and
loading/error results. The default is one desktop viewport; additional widths
are required only by explicit responsive acceptance. `done` is allowed only
after successful final Browser QA of the exact published target. A correction
requires republish and rechecking the affected tabs.

## Hard-off switches

- `DATALENS_MCP_ENABLE_WRITES=0` blocks all write requests.
- `DATALENS_MCP_LIVE_ALLOW_SAVE=0` blocks save.
- `DATALENS_MCP_LIVE_ALLOW_PUBLISH=0` allows a permitted save and ends as `saved_not_published`.

The server checks these settings immediately before the corresponding RPC. They take precedence over request text and local configuration.

## Readback

`readback_mode` values:

- `minimal` — the target and data needed to verify the change;
- `full` — all supplied related objects;
- `debug` — full diagnostic data;
- `none` — only for a no-live-write operation with an explanation.

Saved and published state are read separately. Their reports and artifacts use different names and do not overwrite each other.

## Publish from saved state

Normal updates build publishing from saved readbacks inside
`dl_execute_safe_apply`. Before the first publish RPC, the server validates
every object's saved artifact and the complete action set. A preparation
failure for one object blocks publishing for the whole group.

`dl_create_publish_from_saved_plan` is an explicit resume tool. It receives
saved readback, object type and ID, plus an optional `target_workbook_id`. The
plan records `revId`, `savedId`, and the saved-result path. Publishing is
blocked when saved readback is missing, stale, or belongs to another target.

After publishing, `dl_readback_and_report` reads published state and creates a deployment report. For a UI change, API readback verifies structure and the DataLens check verifies rendering.

For an HTML Page, content is saved through `updateHtmlPage`, while publish is
built as `{entryId, revId, mode: "publish"}` only from verified saved readback.
The local sandbox validator runs before planning. `deleteHtmlPage` is outside
the lifecycle surface.

## Updating an existing object

For updates, desired changes remain separate from the current object. Immediately before writing, the server overlays them on fresh saved state. A dashboard content change preserves untouched widget coordinates; a layout change must declare expected geometry.

A related action group is fully saved and verified first. Publishing begins only after every affected object has successful saved readback.

### Semantic date-range merge

`dl_create_safe_apply_plan` accepts
`maintenance_contract.kind=date_range_selector_merge` for a bounded update to
an existing Editor selector and its dashboard mount. The compiler replaces
exactly two static `datepicker` controls with one `range-datepicker`, changes
only two string array values in Params, synchronizes dashboard defaults, and
preserves other controls, layout, technology, and unknown fields.

The plan includes a sorted selector+dashboard `target_objects` lock,
`workflow_metrics` with a 14-RPC limit, and required `runtime_smoke`. The
maintenance result remains `runtime_smoke_required` until that browser check
is completed.

## Conflicts and unknown outcomes

- Object locks and uniqueness failures return a conflict without another write.
- A stale revision requires a new read and plan.
- A received HTTP 4xx with an API code is `remote_rejected_no_write` and does
  not trigger reconciliation because the server confirmed rejection.
- An error after sending a write without a confirmed result returns `write_outcome_unknown`; current state is read before continuing.
- TLS handshake timeout and unexpected EOF before an API response have explicit transport categories. Reads use bounded retries; a write after dispatch is never retried automatically.
- A retry after an interrupted create begins with `dl_reconcile_partial_creates` to avoid duplicates.

Every action reports `execution_stage`, `write_outcome`, and
`verification_outcome` independently. A confirmed write with a mismatched
readback returns aggregate `status=partial` instead of being flattened into a
no-write failure.

## Delete a complete object

These historical manifest fields describe a machine handshake, not a fresh human-reply requirement. An already explicit deletion request authorizes its exact scope. Revalidate a changed plan against that scope and preservation constraints; ask only for an unresolved conflict or expanded scope. Current typed cleanup uses exact `confirmed_delete` with fresh dependency preview.

Arbitrary whole-object deletion is not part of the standard lifecycle surface.
The only supported path is a project-manifest `retire_legacy_objects` action.
The first call returns `delete_confirmation_required`, exact IDs, relations,
and the plan hash. Execution requires another call with `confirm_delete=true`
for that same plan. Any target or plan change invalidates the confirmation.
Whole-object QL deletion is unsupported.

Removing a legend, filter, column, tab, or widget inside an object is an update and follows the normal write safeguards.

</details>
