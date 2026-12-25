# Installation, entities and interfaces

Selectively adapted from upstream DataLens documentation; routing changed for this plugin. Copyright 2026 YANDEX LLC, Apache-2.0. Exact sources and modifications: [upstream provenance](upstream-provenance.md).

## Establish only missing context

Use the exact dashboard subproject's current configuration and installed tool capability information. Reuse known API endpoint, installation and organization without asking again. A harmless auth probe tests access, not object inventory. Keep tokens out of output; inspect only non-secret configuration fields.

| Installation | Context to establish |
| --- | --- |
| Yandex Cloud | Configured API endpoint, IAM provider and organization ID; identity is scoped to that organization. |
| Enterprise / self-hosted | Deployment's configured API endpoint and authentication; UI hostname does not determine the API host. |
| Internal installation | Its documented API/auth and supported capabilities; do not transplant cloud IDs or defaults. |

If the API endpoint or target organization remains unresolved after scoped configuration reads, ask for that missing value. Never fall back to cloud merely because another installation is unavailable. An upstream example does not certify this installation's endpoint, API version or capability.

## Choose the active contract

Use the exact project and selected profile. `dl_server_info` identifies the installation (`yacloud` or `enterprise`), Public API version, schema source and server build. A product release number does not select an API version. Reuse a current check for the same profile and schema revision. If the installation, account or API version changes, resolve the target and its dependencies again. Never carry over IDs, drafts, receipts, links or access decisions.

After an upgrade compare the active `version` with `installed_distribution_version`. If `active_version_matches_installed=false`, reconnect this MCP session and check `dl_server_info` and `tools/list` again. A schema refresh cannot restart a process. Check `skills_version` and `skills_match_build` independently. A null result leaves the skills unverified. A repository version alone cannot identify the running server.

For a method that affects the next choice, call `dl_capabilities(method=...)`. If the active schema needs checking, use `refresh=true` once for that profile. It refreshes the schema for all methods. For a catalog comparison specify `installation` and `api_version` without refresh. This is a local lookup. It never selects a different profile.

Read `method_check` even if a filter or page yielded no operations. `dl_method_schema` returns the same check with the provider contract. Use `tools/list` for the named MCP tool's actual arguments. A provider field such as `revId` is not an MCP argument.

| Evidence | Decision |
| --- | --- |
| `active=false`, or `unverified` | Treat fields as reference information. Inspect the selected schema if support matters. Do not assume a grant or switch installations. |
| `active=true` and `availability=available` | Check the returned tool, actual object, parent and rights. An export verifies the supplied contract only. A method match cannot prove access, execution or rendering. |
| `not_in_catalog` or `unreviewed` | Check the provider method name. Report a missing adapter if there is no reviewed route. Do not send a raw request. |
| `not_available_in_installation` or `provider_mcp_disabled` | Stop this route. Report the unavailable operation. A related read does not imply a write. The credential provider handles its own exchange. |
| `schema_mismatch` or `unsupported_version` | Inspect the affected method, compatibility path and version. Preserve the active profile and independent work. |

### Same question on different installations

For a request to check a published chart against a Dataset, first read both objects and their published pointers. For the data queries, check only the needed methods. These independent MCP calls read the catalog.

```json
[
  {"name":"dl_capabilities","arguments":{"method":"getChartData","include_features":true}},
  {"name":"dl_capabilities","arguments":{"method":"getDatasetData","include_features":true}}
]
```

Read each method's `revision_selectors`. Send exactly one supported selector when the selected revision matters. Use `branch="published"` for the current published branch or `revision_id` for one observed revision. Never retry an unsupported selector by silently dropping it. A separate default query can answer a question about the provider default only. `workbook_id` supplies context when supported. It never pins a revision.

| Choice | Cloud | Enterprise |
| --- | --- | --- |
| Data evidence | The Cloud v3 query contracts can support both selectors. Compare field GUIDs, filters and the extract horizon. Check the actual methods. | On 26.10 a metadata read can select a revision while the query offers no selector. Keep the readback and the unpinned measurement separate. |
| Workbook and source | Confirm the organization and the object's actual workbook, collection or folder. Preserve the current sharing model and row policies. | Confirm the workbook from provider reads and check shared bindings and delegation independently. The adapter supplies supported parent fields. Preserve policies and the inner Dataset revision. |
| Metric and layout | Inspect the specific Wizard visualization and dashboard fields. Verify the comparison basis, selector targets, titles and layout after a change. | Use the same acceptance criteria. If a comparison or selector setting is missing, preserve explicit intent and report the gap. Do not invent defaults or change technology silently. |
| Source or rendering failure | Separate API authentication and object rights from source access. Check the configured account and organization. | Check the selected profile and explicit grants. A source connection failure can involve DNS or reachability before SQL starts. Leave infrastructure inspection to the authorized operator. |

A returned `metadata_revision` describes the field definitions. `revision_selection=provider_default` leaves the query revision unproven. Timing alone confirms no values or rendering. Use the [data evidence checks](direct-reads.md#installation-and-data-evidence) and [interaction checks](../../datalens-dashboard/references/decision-quality.md#checks-by-change) for the requested result.

## Check a pre-dispatch compatibility failure

When `dl_auth_check` returns `stage=compatibility` and `dispatch_state=not_dispatched`, the `getWorkbooksList` probe never reached the API. Keep the selected account, CA and version. Run `dl_capabilities(method="getWorkbooksList", refresh=true)` once and inspect the relevant methods in the same runtime. A verified Swagger document can contain incompatible operations. Use `compatibility.reason` and `compatibility.path` to identify the first difference, or report an absent route separately. A missing MCP scope annotation retains the reviewed Enterprise scope. It grants no rights.

For a private Enterprise v3 installation use `datalens-dev-mcp check-compatibility --enterprise-url https://analytics.example.com getWorkbooksList getWorkbook` with the actual API base and the required methods. Add `--openapi-file swagger.json` before the methods for an offline export. Both forms skip profile and credential loading. With a configured connection, omit both flags to check its selected version and CA. Keep logs, credentials and raw exports local. After a compatible result, probe access and read the exact target before preparing changes.

For Enterprise v3 extensions such as `updateSharedEntryAccessBindings` and `runRawSqlQuery`, a recognized name permits a compatibility check only. Before checking the selected schema, `method_check` can report `unverified` with no tool or schema row. Compare each required method independently. A missing route and a changed authorization scope require different diagnoses.

For a workbook-only Enterprise contract supply the workbook and a name. Inspect the installation controls and connector types before authoring. If `runRawSqlQuery` or `getChartData` is missing, report which checks remain. Editor SQL has separate permissions. An existing dataset query can verify its own data only. Never switch editions, create a substitute object or change installation flags to test availability.

## Authentication recovery

Check the exact method in `dl_capabilities` before relying on a write. `provider_mcp_disabled` blocks dispatch even when a read of the same object succeeds. Report the method and restriction. Keep the existing technology and do not try another account or a raw request to bypass the block.

Confirm the edition first. When `exchangeServiceAccountToken` reports `provider_mcp_disabled` and `credential_provider_only=true`, use `dl_auth_check` to test the configured profile. Direct exchange is unavailable. An `enterprise_auth` error concerns sign-in. A `provider_response` error on `getWorkbooksList` concerns the access probe. An existing authorized Public API token in `DATALENS_TOKEN` can authenticate Enterprise without a separate key. Keep browser cookies out of MCP. Where supported, a configured Enterprise service account renews access through the installation's token exchange. Use `dl_auth_refresh` for an explicit renewal. Static tokens require replacement in the protected profile. Check system time, key rotation, account status and licensing where relevant. Enterprise never calls YC. See [one active installation](../../datalens-maintenance/references/boundaries.md#one-active-installation) for Swagger, CA and profile selection.

### Cloud only

`DATALENS_YC_PROFILE` pins the existing authorized CLI profile; optional
`DATALENS_YC_IMPERSONATE_SERVICE_ACCOUNT_ID` pins its impersonation context.
The helper passes arguments without activating a global profile or falling back
when an explicit profile fails. `profile_attribution=ambient_unknown` means the
account is not pinned: when a specific account is required, establish its existing
profile before refresh. A profile mismatch or host denial stops this route; never
switch credentials or tools to bypass it. `setting_sources` reports token,
organization, profile and impersonation sources separately without secret values.

`dl_auth_check` makes a minimal API read. Distinguish a helper that cannot start, explicit interactive-login evidence, a timeout of unknown cause, an API 401 (`authentication_failed`) and a scope 403 (`permission_denied`). None establishes that a workbook is missing. Helper errors expose only an allowlisted code, exit status and diagnostic ID; never print captured stdout/stderr or tokens.

For a token renewal request or credential recovery within an authorized DataLens task, use `dl_auth_refresh` with its default `allow_browser=true`. It runs the existing `yc` profile's supported token command and allows **the system external browser** to complete the configured provider/SSO sign-in, waiting up to 120 seconds. An existing browser session may authenticate automatically; ask the user only for actual password/MFA or another unresolved boundary. Announce the browser sign-in and continue when the session already authorizes it; do not add another plan/login permission question. Do not change account/profile, extract browser cookies, copy callback URLs into an embedded browser, or print captured helper output. Set `allow_browser=false` only for an explicit browser restriction or a noninteractive-only request; that mode retains the 15-second bound.

Automatic refresh on bootstrap/401 stays noninteractive. A failed attempt is retained in the current runtime, so the next object read does not start the same refresh again. A `credential_refresh_timeout` at `stage=credential_helper` does not establish a network failure or forbidden login: use the explicit browser-enabled recovery once when authorized. The `browser_credential_helper` stage means browser sign-in was allowed, not proof that a window opened or authentication succeeded. On its timeout, inspect pending user login/MFA and bounded helper/network evidence; do not keep retrying an unchanged failure. For `interactive_login_required` that persists after recovery, follow the installed CLI's supported same-profile setup. For a helper launch or unclassified failure, establish the local cause without exposing secrets.

Success updates both API and SDK clients in the running process and verifies API access; it requires no reinstall or token transfer. Resume the original safe read. A successful browser login alone is not an API probe. A dashboard Browser read-only rule does not prohibit this supported authentication command. Real host approvals remain separate: explain the configured SSO purpose and current authorization, respect an actual denial, and never change host policy or switch surfaces to bypass it. Do not retry an unknown write during auth recovery: follow [repeat-effect recovery](../../datalens-dashboard/references/authorized-scope.md#unknown-outcomes-and-repeat-effects).

## Objects and containers

A connection supplies source access; a dataset models fields, joins, parameters and row access; a chart visualizes data; a dashboard arranges charts and selectors. Wizard usually binds a dataset; QL queries a connection; Editor uses JavaScript and its declared sources. Preserve an existing chart's technology and use QL only when requested.

Collections/workbooks organize entries separately from their data dependencies. Legacy folder/path organization may coexist or be absent. Establish the actual container from current reads, keeping organization, workbook, entry ID, object type, branch and revisions together. A workbook name alone is not target identity.

## Choose the requested interface

Ordinary DataLens work uses this plugin's typed `dl_*` tools, current project defaults and recipes. Read addressed schemas/references only as needed. Unknown operations require a precise unsupported outcome or a separately reviewed typed extension; a generic gateway or ad hoc script cannot bypass mutation receipts/readback.

An explicit independent Python SDK scripting request is separate: inspect its selected interpreter, package version and environment, then consult that installed version's docs. Do not bootstrap, install or upgrade dependencies in a dashboard project for a metadata read. For SDK 3.0.0, `agent_skill_paths()` exists and returns skill directories; verify that callable in the actual installed package before using it on another version. Read only the relevant returned reference as technical documentation. Package preflight/bootstrap scripts may write files or install dependencies; reading documentation is not authorization to run them.

The version-bound API/builders reference is SDK tag `v3.0.0`, not the wrapper's stale 0.x description. Check active SDK/API compatibility during migration or a relevant diagnosis, not on every tool call. This guidance imports neither the upstream blanket script route nor its Browser and business-metric exclusions: this plugin retains BI-semantic checks and read-only rendered verification requested by the task.

## Selecting an older Public API

Use `dl_server_info` and `dl_capabilities(refresh=true)` on the selected installation. Only run v2 when the versioned Swagger or matching export verifies that method. Keep the numeric API, product version, SDK version and visual profile version separate. Review the method's `adapter_note` before editing. Read and write generations must match.

- DashboardV1 requires scheme 8 and the original 36-column layout. Use native IDs for targeted changes. Preserve unrelated fields and require the observed saved revision.
- Wizard uses a reviewed version-15 document. New charts require real field GUIDs. Retain existing layers, parameter bindings and filters. Updates support description and selected display settings. Report unavailable settings without silently converting technology.
- A metadata-only HTML page cannot authorize a content replacement. Verify the saved revision before publishing and report limitations of readback.
- `unverified_source_type` on a dataset means a source is outside the reviewed union. Its metadata can be inspected. Exclude this object from replacement and restore until the source contract is verified. Future menu options alone do not prove support for a connector.
