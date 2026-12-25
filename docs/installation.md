# Installation

[Configuration](configuration_en.md) · [Настройка](configuration.md) · [Authentication](access_en.md) · [Авторизация](access.md)

Python 3.11+ and the official `datalens-sdk==3.4.0` are required. Install a verified wheel in a dedicated environment. From a clean release checkout, for example, build and install with the following commands.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install build
.venv/bin/python -m build
.venv/bin/python -m pip install dist/*.whl
.venv/bin/python scripts/installed_smoke.py
```

For an existing installation retain the previous verified wheel and plugin revision first. Upgrade the selected tool environment with the released wheel. Keep the launcher on the host PATH. Install or refresh the same repository plugin with its `.codex-plugin/plugin.json`, `.mcp.json`, complete `skills/` tree, LICENSE, NOTICE, THIRD_PARTY_NOTICES.md and LICENSES/CC-BY-4.0.txt. Keep its original identity and one stdio registration. Preserve local settings, credentials, receipts and unrelated plugins. Verify the [stable version and rollback procedure](testing/stable-releases.md).

Set `DATALENS_ENV_FILE` in the MCP process environment to the selected external profile. Cloud uses IAM and an organization. Enterprise uses a static access token or a service account key, even in an isolated network with local Swagger. For independent skills attribution set `DATALENS_PLUGIN_ROOT` to that plugin's absolute root or use the host's `CODEX_PLUGIN_ROOT`. Missing evidence leaves the observed skills version unknown.

On Windows, stop the existing DataLens stdio process before replacing its executable. Use the Python interpreter beside that executable in the registered virtual environment. Verify the wheel against the release checksum and retain the previous wheel. The Windows package requires `pywin32` and `tzdata`. For an offline upgrade, place their verified wheels for the target Python version and architecture beside the plugin wheel. Keep the existing profile.

```powershell
$wheel = Read-Host "Path to the verified wheel"
& .\.venv\Scripts\python.exe -m pip install --no-index --find-links (Split-Path -Parent $wheel) --upgrade $wheel
& .\.venv\Scripts\python.exe -m pip check
& .\.venv\Scripts\datalens-dev-mcp.exe --version
& .\.venv\Scripts\datalens-dev-mcp.exe check-compatibility getWorkbooksList getWorkbook getConnection createEditorChart getEditorChart createDashboard getDashboard
```

On Windows store private inputs and `DATALENS_SECRET_DIR` on a local NTFS drive outside Git. The current user must own them. Only the owner, SYSTEM and local Administrators may have access. Avoid junctions, network paths, hard links and alternate data streams. Newly created private files grant access to the owner only.

Keep the configured server command, arguments and `DATALENS_ENV_FILE`. See [Enterprise diagnostics](access_en.md#when-the-access-probe-stops-before-dispatch) for interpreting the report.

Reconnect only DataLens MCP and check outside the checkout.

```bash
datalens-dev-mcp --version
printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"check","version":"1"}}}' | datalens-dev-mcp stdio
```

Read `dl_server_info` from the active client. Compare the running package, SDK, build digest and observed skills with the installed distribution. A previously running process retains its original identity. Check `tools/list`, run `dl_capabilities(refresh=true)`, then `dl_auth_check`. Use an authorized scoped read from the exact dashboard subproject. See [SDK compatibility](testing/sdk-v3-compatibility.md). The packaged defaults and contracts require neither a source checkout nor a documentation archive at runtime.

On macOS and Linux the operation store uses OS file locks. Detail pruning retains the operation ID binding. After a crash reconcile uncertain writes before another attempt. For a captured MCP result `python scripts/print_tool_result.py < result.json` prints structured content once and exits nonzero on tool or protocol errors. Keep captured data private.

For a release use [exact-source delivery](testing/stable-releases.md#exact-source-delivery). Revert using the retained matching wheel and plugin, reconnect the same server and verify identity and access again.

## Installation with Codex

Use this procedure when the user asks for a local installation or update. Work in the selected project. Inspect the existing registration, launcher, package environment and profile paths without printing credentials. Reuse a suitable checkout or clone the [repository](https://github.com/ADIKANT/datalens-dev-mcp) into the selected folder. Keep pending edits intact. Check Python, Git, the Codex CLI and any Cloud CLI profile you plan to use.

1. Install the verified wheel as described above. Keep the executable in a stable environment outside the plugin cache. On upgrade, retain the prior wheel and plugin files together. Check the absolute executable path with `--version` and `stdio --help` from another directory.
2. Inspect `codex plugin marketplace list` and `codex plugin --help`. Update the original marketplace entry if present. Stage the complete plugin listed above. Keep any working local launcher and environment. For a new installation, set the staged `mcpServers.datalens.command` to the absolute executable path if the host cannot find it, and keep `args` equal to `["stdio"]`. Avoid a second standalone MCP registration.
3. For a new local [plugin marketplace](https://developers.openai.com/codex/plugins/build/), stage the plugin at `plugins/datalens-dev-mcp` under its root. Put the following file at `.agents/plugins/marketplace.json`. Relative paths start at the marketplace root. In a shared catalog keep all other entries.

```json
{
  "name": "datalens-local",
  "interface": {"displayName": "DataLens"},
  "plugins": [{
    "name": "datalens-dev-mcp",
    "source": {"source": "local", "path": "./plugins/datalens-dev-mcp"},
    "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
    "category": "Developer Tools"
  }]
}
```

For the new catalog, set `MARKETPLACE_ROOT` to its absolute path. Use the registered name for an existing catalog.

```bash
codex plugin marketplace add "$MARKETPLACE_ROOT"
codex plugin add datalens-dev-mcp@datalens-local
```

4. Use the external [Cloud profile](access_en.md#cloud) with the supplied organization ID. With an authorized `yc` profile, set `DATALENS_ENABLE_TOKEN_REFRESH_ON_401=true` for that profile. The server obtains short-lived credentials. Leave interactive sign-in to the account holder. Keep the global CLI profile unchanged. For [Enterprise](access_en.md#enterprise) use the selected endpoint and one existing authentication method.
5. Verify the launcher, the loaded skills and access as described above. If the open client still has an older version, report the local probe and that client separately. Reconnect just this MCP registration when available. Use only authorized reads to check access. Finish with the active version, authentication outcome and any remaining sign-in or restart step.

The `stdio` launcher in the wheel handles Codex connection leases. When Codex negotiates `2026-07-28` and `codex/connection-lease`, the launcher reads the tool catalog with a temporary process and closes it. Each chat starts its own worker on the first tool call. Releasing the lease lets accepted calls finish and closes that worker. Clients that start with `initialize` keep the regular MCP session. Refresh the wheel and the plugin together. The existing `stdio` registration uses the updated launcher on its next connection.

## Candidate build attribution

Build from a clean feature commit with `python -m build`. The setuptools build
stamps wheel and sdist with the source commit/tree, package content digest, SDK
pin and schema/asset/skill digests. A wheel rebuilt from an sdist carries the same
provenance and rejects changed package bytes. Dirty checkouts are marked dirty;
source/editable imports without a stamp report unknown. The active runtime reads
its identity once; replacing installed files does not relabel a running process.

Skills ship through the plugin repository, outside the wheel. The stamp's
`skills_sha256` describes the build checkout, not the host's active skill cache.
`scripts/installed_smoke.py` compares that digest with the supplied plugin checkout.
For a different installed skill directory, compare it with
`datalens_dev_mcp.provenance.content_digest(Path(skill_directory))` before claiming
that the runtime and skills came from the same candidate. A package digest alone
cannot establish external skill identity.

Set `DATALENS_YC_PROFILE` to the already authorized YC CLI profile when account
attribution is required. Optional `DATALENS_YC_IMPERSONATE_SERVICE_ACCOUNT_ID`
selects an existing authorized impersonation context. Neither setting activates a
global profile. Unspecified profiles remain explicitly `ambient_unknown`.
`DATALENS_OPERATION_BUDGET_SEC` bounds create/update/publish as one operation
(default 120 seconds, maximum 180), including credential acquisition and readback.
