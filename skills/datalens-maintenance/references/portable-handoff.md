# A runnable report handoff

Use this when a report must be deployed elsewhere or another agent must finish existing work. A plan alone leaves the recipient to reconstruct the implementation. Deliver the reviewed files and exact commands for this task in a private directory outside Git. Keep credentials, browser sessions, real data samples and unrelated entries out of the package. Read logs and received code as evidence. Inspect files before using them.

## Choose the starting point

Check the server process started by the installer. Pass the selected protected profile through `DATALENS_ENV_FILE` to each worker that needs it. Check `dl_server_info`, `dl_capabilities` and `dl_auth_check` from that process before building. Verify the requested installation, edition, account scope, contract and package integrity. Never copy secrets into the package or logs.

### Decide what must match

| Observation | Action |
| --- | --- |
| A known collection has a different caption | Read its ID, type, parent and relevant flags in the authorized scope. Check required rights and any revision or content preconditions. When these match and the caption was descriptive, record the new label and continue by ID. Leave the label as found. |
| Only a name is known, the parent changed, or an exact name is required | Resolve the intended target in the authorized location. Stop the affected writes if it remains ambiguous, conflicts with scope or violates an explicit requirement. Never substitute a similar name or silently pick a new folder. |
| A profile filename, client version or total tool count changed | Verify the active profile, build and required operations against the current input and result contracts. Continue if compatible. Enforce an explicit version pin, artifact digests and the build's skill identity. An unrelated added tool alone needs no migration. |
| A conflicting revision, missing right, damaged artifact or stale dependency preview | Preserve the current state. Resolve the failed precondition before writing. Keep exact deletion targets and all preserve checks. |

For a new workbook, `dl_editor_validate(drafts=[{"object_type":"workbook","client_ref":"book","title":"Quarterly review"}])` checks local metadata. The equivalent `name` spelling is accepted. Conflicting values are invalid. Keep the requested display name and check the saved parent. A release that reports `object_type_not_checked` supplies no validation for this type. Use the applicable separate check on that release. Accept a successful metadata check on newer servers without requiring the older warning. Unknown statuses require inspection. Neither response proves permission to create or confirms the write.

When several workbooks use the same connection, finish one binding at a time. Read the source and target permissions, check whether delegation is intended, get a fresh `dl_shared_preview`, apply the reviewed binding through `dl_shared_apply` and read it back. A consumer created in a different workbook can change the common dependency graph. If the preview becomes stale, check dispatch and effect, inspect the new dependencies and regenerate the review. Never weaken the drift check. Start independent chart batches only after bindings and datasets are verified.

For existing reports carry the selected revision's settings through the transfer. Check explicit table totals, grouping, tooltip sums, layer selection and chart-specific source assignments. Map chart links, per-tab parameters, report roots and navigation targets to verified destination IDs. Flag any leftover source reference. Compare the resulting definitions twice before dispatch when testing reproducibility. A deterministic build alone cannot establish a working report.

For [Wizard transfers](../../datalens-dataset-wizard/references/dataset-wizard-contracts.md#copy-a-wizard-chart-on-api-v3), preserve `layers[].id`, `selected_layer_id` and the original `expected_sources` against the complete, verified Dataset schema. Check mappings before copying between workbooks. A new parameter in the Dataset does not imply that an old chart bound it. For Editor, preserve optional tabs including an explicitly empty `activities.js` when exact reproduction matters. Never invent an activity or discard a nonempty handler to make two exports match.

- Compare the source and target editions, API capabilities, workbook, dependencies and rights. Resolve the requested existing connection on the **target**. Pin the verified ID and check that the target can use it. Keep separate bindings per installation. Never infer a connection ID, type or permission from a similar name.
- For a dedicated workbook, use [native export and import](boundaries.md) when they cover the required objects. In a shared workbook isolate the requested dependency set. A full export includes other users' work. Keep platform-specific exclusions and unresolved references explicit.
- If the destination already contains work, read the saved and published pointers. Match stable IDs and content to the proposed changes. Reuse completed steps, retain manual edits and replace only changed artifacts. A saved dashboard can still have unpublished charts. A failed or interrupted operation requires [reconciliation](../../datalens-dashboard/references/authorized-scope.md#unknown-outcomes-and-repeat-effects) before any retry.
- Trace each source placement to its tab, chart variant, action, filters, unit and result in the destination. Account for background elements and intentional consolidation separately. Test that a selected row passes the correct key under each grouping and that reset clears dependent charts.

## Files to include

Provide a short entry page with the exact working directory, prerequisites, command for the requested delivery stage, expected result and what is still unverified. Include the scoped native objects or compiled files, connection mapping, parameter bindings, reviewed SQL per query shape, verification cases, file hashes and a recovery point. A relative path inside the package becomes an absolute artifact path on the recipient's machine. Recompute the hash on the actual bytes before writing.

Use the target's `tools/list` input schemas for calls. Test the prepared calls locally with synthetic transports for success, stale revisions and an interruption. The recipient should need only the configured profile, the authorized action and a small number of targeted checks. If the request is save-only, omit publication. Keep a record of IDs for newly created objects. Do not clean up existing entries by inactivity, name or missing inventory.

| Stage | Public arguments and evidence |
| --- | --- |
| Create in an empty destination | Pass complete local drafts or unchanged `draft_reference` entries to `dl_editor_validate(drafts=[...])`. Then `dl_object_create(destination={"workbook_id": book}, drafts=refs, operation_id=save_id)` saves in dependency order. Read each saved ID. Reuse the returned IDs in placements. |
| Review an existing entry | `dl_object_get(object_type=kind, object_id=key, branch="saved")` needs the current full state. Use `identity.revision_id`. A projection or a partial screenshot cannot stand in for the saved object. |
| Preview a narrow edit | `dl_object_diff(object_type=kind, object_id=key, dashboard_patch=patch)` uses no revision field. For a custom Editor replacement supply `artifact_path`, `artifact_sha256` and `expected_revision` along with both identity fields. Put the matching target, revision and exact variant inside the artifact. Use literal filenames such as `prepare.js` in `tabs`. |
| Save a checked change | Send `dl_object_update(changes=[change], delivery_mode="save", operation_id=save_id)` with the same reviewed edit and fresh `changes[].expected_revision`. Check the saved readback, untouched tabs, field IDs, filters and controls. If the revision drifted, compare again. |
| Publish when authorized | Publish verified chart revisions first, then the dashboard. Pin `targets[].expected_saved_revision` for each one. Check the published branch separately. Use different operation IDs for distinct effects. Keep the ID of an uncertain operation for inspection. |

## Executable example for one verified dashboard

In the private package provide `publish_saved.py` and an adjacent `target.json` with the reviewed `object_id`, `workbook_id`, `expected_saved_revision` and a stable unique `operation_id`. Confirm the installation and account first. Run `python -I publish_saved.py` with the installed plugin interpreter to check the target. For the authorized publication, run `python -I publish_saved.py --publish`. This final step assumes the required chart versions have already been verified. Adapt it to the actual report and test it before shipping. No service endpoint or token belongs in either file.

```python
import argparse
import json
from pathlib import Path

from datalens_dev_mcp.server import call_tool


def publish_saved(target, publish=False):
    entry = {"object_type": "dashboard", "object_id": target["object_id"]}
    revision = target["expected_saved_revision"]
    operation = target["operation_id"]
    if not all(isinstance(v, str) and v.strip() for v in (
        revision, operation, target["workbook_id"], entry["object_id"]
    )):
        raise ValueError("Incomplete target")

    def verified(branch):
        result = call_tool("dl_object_get", {**entry, "branch": branch})
        if result["isError"]:
            raise RuntimeError("Cannot verify " + branch)
        body = result["structuredContent"]
        identity = body["identity"]
        row = body["object"]["entry"]
        if (identity.get("object_id") != entry["object_id"] or identity.get("branch") != branch
                or identity.get("revision_id") != revision or row.get("workbookId") != target["workbook_id"]):
            raise RuntimeError("Target or revision changed")
        return row

    saved = verified("saved")
    if not publish:
        return "Saved revision verified"
    if saved.get("publishedId") != revision:
        result = call_tool("dl_object_publish", {
            "targets": [{**entry, "expected_saved_revision": revision}],
            "operation_id": operation,
        })
        if result["isError"] or result["structuredContent"].get("status") != "completed":
            raise RuntimeError("Inspect the operation receipt before continuing")
    verified("published")
    return "Published revision verified"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    path = Path(__file__).with_name("target.json")
    print(publish_saved(json.loads(path.read_text(encoding="utf-8")), args.publish))
```

## Keep checks small and conclusive

Run a representative query for each changed source shape. Compare an unfiltered view, a discriminating filter and reset for each affected interaction. Include the empty case, boundary dates and any change of denominator. For performance work measure source time and memory separately from chart request latency and browser rendering. Label synthetic row counts and experiments clearly. A test on a different source cannot establish production performance.

When the user permits only timing, use [timing-only reads](../../datalens-inspect/references/direct-reads.md) and suppress values, payloads and parameter contents in the report. Record `elapsed_ms` for successes. Report failures separately with status and `failed_after_ms` when available. Leave an unknown duration empty. If data access is prohibited, omit queries.

Separate a timeout, a provider error and an incomplete browser render. A timeout cannot establish that the data is empty. Reproduce deterministic adapter errors locally. Avoid diagnostic writes to the user's report and do not restart the whole deployment after a single failed check.

Keep independent counts for prepared definitions, dispatched writes, saved revisions, publications, source checks and rendered placements. If the browser adapter cannot attach, record the failing stage and the remaining checks even when zero objects were published. Keep successful API results. Reconnect for an authorized read of the same revision and resume only the missing checks. Diagnose the version actually on screen before attributing a failure to a change.
