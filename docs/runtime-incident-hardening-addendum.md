# Diagnosing an operation with incomplete evidence

First record the active installation and build with `dl_server_info`. Retain the local operation ID, stage, error code, safe request IDs and whether a response was received. Exclude credentials, signed URLs, source rows and raw provider bodies from diagnostics.

| Observation | Next action |
|---|---|
| Authentication failure | Check `dl_auth_check`. Follow the installed authentication mode in [configuration](configuration_en.md). Static Enterprise tokens require external rotation |
| Permission denied or hidden object | Verify the exact account, target, edition, branch and scope. A 403 or 404 alone cannot classify an API method |
| Revision or lock conflict | Read the current entry and reconcile the scoped edit. Release only an owned lock |
| Provider throttle | Respect the returned interval and remaining read budget. Avoid stacked retries |
| Response lost after dispatch | Inspect `dl_operation_get` and `dl_operation_reconcile`. Preserve the original ID. Do not start the same write again |
| State created but verification failed | Reconcile by the received hash. Verify both entry and contents |
| Incomplete background operation | Follow the status method for [SQL](sql.md), [workbooks](workbook-transfer.md) or [Platform](platform.md) |
| Unknown source result | Check the actual selected revision and source. Keep an error distinct from an empty table or numeric zero |

A stale or unverified state cannot prove success. Use [readback rules](safe-apply_en.md) before reporting completion. Report provider execution, content verification, data checks, screenshots and browser acceptance separately.

[Archived edition for v1.7.2](https://github.com/ADIKANT/datalens-dev-mcp/blob/v1.7.2/docs/runtime-incident-hardening-addendum.md)
