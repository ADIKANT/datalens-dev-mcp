# Project Journal — historical

> **Historical reference.** These workflows and names have been retired. Use the [current tools](./tools_en.md) or [русский справочник](./tools.md).

<details>
<summary>Archived design and prior examples</summary>

> Archived pre-1.2 direct-domain replacement design. Task tools, task journals and planner paths below are not the current runtime. See [current instruction ownership](architecture/runtime_instruction_model.md) and the five installed domain skills. Mutation receipts retain write evidence; they are not task journals.

Each autonomous task has a project-local journal under `.datalens-mcp/tasks/<task-id>/`. It contains the immutable contract, target/server identity, append-only hash-chained events, materialized state, compact checkpoint, receipts, evidence, snapshots, and a process lease.

Resume is allowed only when contract hash, project root, target identity, server build, branch, and source tree still match. Successful transition idempotency keys prevent a completed save from running again after restart. A transport failure during a write moves the workflow to reconciliation instead of repeating the write.

`checkpoint.md` is bounded operator context. `compact-context.json` separates stable policy/contract/binding/checkpoint identity from the last state change, active blocker or hypothesis, and next transition. Identical polls and timestamp-only changes do not churn the stable context hash.

The journal is local runtime state and must not be committed. Exact receipts expose resource URIs and SHA-256 identities without returning full object payloads to the model.

</details>
