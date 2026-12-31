# Resource checks

## Environments and catalogs

For a Cloud quota increase, verify the [quota request role](https://yandex.cloud/ru/docs/datalens/datalens-platform/concepts/limits) on the affected cloud or organization. The documented minimum is `quota-manager.requestOperator`. Check the effective scope separately from access to a workbook. A quota request changes neither a connection's concurrency setting nor the cost of each query.

For a Trino or Spark cluster and its REST catalog, verify the same Yandex Cloud cloud ID and environment ID. Airflow can start a Spark task through the API across environments. Verify permissions, network reachability and destination separately. Check [resource limits](https://yandex.cloud/ru/docs/datalens/datalens-platform/concepts/limits), region, [pricing](https://yandex.cloud/ru/docs/datalens/pricing) and quotas before committing to costs. Keep storage, compute, network and BI seats separate.

Check IAM, subnet, security groups, billing account, resource quotas and storage. A zero storage limit removes the cap. Look for visible Trino, Spark, Airflow, data transfer, REST catalog and bucket dependencies before disruption. A permission-filtered inventory may hide dependencies. Confirm active queries and schedules separately. Do not use a destructive action to infer whether resources exist.

Use `dl_catalog` with `search` to locate metadata, then `list` to check REST catalogs in one environment. Match the catalog, storage class, bucket alias, size and maintenance settings. Confirm a suitable Spark cluster in the same environment if maintenance requires one. Inspect lineage, descriptions, tags, namespace membership and table structure in the catalog UI. Use a separately authorized SQL operation for supported namespace management. Never invent an RPC for a UI feature.

## Storage

Check the provider command for the requested link in `dl_capabilities`. Stop before preparing a transfer if `createBucketUploadUrl` or `createBucketDownloadUrl` is disabled for that direction. Storage listing permission does not establish link availability.

Inspect the relative object path and parent environment. Check prefix boundaries. For a local upload provide an owner-only file and SHA-256. For external upload provide size in bytes and base64 MD5. Confirm an existing version by ETag and require explicit overwrite authority. Issue only the requested temporary link. It stays in this process unless explicitly exported into a protected file. Protect and remove that file when done.

Transferring bytes is a separate action. Use `link_operation_id` and explicit transfer authority. Local transfers require the original process. Verify size, checksum and remote metadata. Do not retry an ambiguous PUT. Inspect the current version first. Never claim that exporting a URL proves a transfer.

## Data transfers

Use `one_time` for a single copy, `regular` for a scheduled copy, `cdc` only for a confirmed incremental replication contract. Check [supported sources and limits](https://yandex.cloud/ru/docs/datalens/datalens-platform/concepts/data-transfer/). Confirm the database connection, exact tables, source keys, data types, filters, target Iceberg namespace in the intended REST catalog and effect on existing rows. Verify use of PostgreSQL, MySQL, Greenplum or ClickHouse against the active mode and provider. Review explicit all-table scope separately.

For regular copies confirm a five-field UTC schedule, correct local conversion, initial cursor, monotonicity, non-null values and late records. For CDC require a single explicit PostgreSQL table, no wildcard, replication rights, WAL and slot limits. Confirm the historical load separately. API availability alone does not establish replication support. Check operation and replication logs, completion, destination freshness, counts and keys. Deactivation does not clear the schedule.

## Compute

The [Spark jobs interface](https://yandex.cloud/ru/docs/datalens/datalens-platform/operations/clusters/spark-jobs) and a callable MCP operation have different availability. Cloud marks the Lakehouse Job and Job Instance endpoints `x-mcp-disabled`. They can be inspected as contracts only. No run, cancellation, log retrieval, file access or deletion is available through these methods. Do not substitute a different workload or invoke internal routes. For authorized Spark applications check the exact supported `dl_spark` actions independently.

Use DataLens entry IDs to identify clusters. Check presets, resource counts, version, quota, network, cost and dependent work. Never start a second change while the first is pending, starting, stopping, updating or deleting. Check both service state and health.

- For Trino verify worker scaling, catalog access, retry and logging settings and active queries. Review catalog detachment separately.
- For Spark verify driver and executor pools, dependencies, arguments, destination, external reads or writes, credentials and code ownership. Inspect `application_id` in Cloud or `job_id` for confirmed Enterprise Jobs. Review `submit_jar`, `submit_python`, `connect` or `cancel` individually. Follow log pages and verify terminal status. An accepted start is distinct from successful program execution.
- For Airflow check tenant singleton limits, storage, capacity, scheduled DAGs, packages and Git synchronization. Pass only a local credential handle bound to the exact repository and `dl_server_info.provider_scope`. Never request credentials in chat. Use the Airflow UI for DAG management and run history. The cluster contract covers get, create, update and delete.

For workspace storage and Cloud or Enterprise limits consult [edition-specific checks](../../datalens-maintenance/references/edition-checks.md#platform-and-limits).
