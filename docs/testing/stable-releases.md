# Stable releases

Follow the [behavior checks](behavior-checks.md) for focused, affected and offline acceptance. Document the evidence and any remaining gaps before a release.

`pyproject.toml` owns the package version. Choose a free `MAJOR.MINOR.PATCH`
above all prior releases (including local versions under Python version ordering).
A release preparation command copies that version to the static runtime and plugin
manifest; neither installation nor MCP startup changes source or receipts:

```sh
python scripts/release_version.py --sync --previous PREVIOUS_VERSION --check-git
```

Fetch all tags before validation. The initial legacy version is always a lower
bound, even before the first stable tag exists. CI uses `--allow-tagged-head`
to inspect an unchanged released commit; this mode cannot be used with `--sync`. `--existing-tag` accepts explicit inventory
entries for disconnected checks. Without `--sync`, validation is read-only.
`--tag vX.Y.Z --check-git` additionally validates an existing release tag against
HEAD; it never permits reusing a tag pointing to another commit. Create release
tags only on the reviewed merged commit. CI checks version mirrors and the fetched
tag inventory, archive contents/metadata and an isolated installed stdio process.

The first stable release after `1.1.0+codex.20260910071145` is `1.1.1`.
That historical release retained SDK `0.9.0`; current dependency versions are owned by `pyproject.toml`.
The content digest, capability revision and process instance identify the build
independently of the release version. Unknown source provenance stays null.

For an existing selected installation, retain the previous verified wheel before
installing the new wheel and refreshing the same plugin source through the host's
supported reinstall command. Use the stable manifest version; do not run a
cachebuster that appends a timestamp. Preserve the existing launcher, credentials,
configuration, receipts and other plugins. Reconnect only the DataLens MCP and
read `dl_server_info` before calling a new wheel active. If scoped reconnect is
unavailable, report the remaining user action. Roll back only this package/plugin
to its retained artifact; neither direction clears receipts or repeats effects.

Evidence levels remain distinct: offline tests, installed stdio, native host,
provider read, authorized write and browser rendering. A version change alone
proves none of the latter levels.

## Dashboard patches and Dataset receipts

Include both regressions in each server release. The full offline suite and
the Windows job run both test files. For a focused run use the [synthetic cases and expected results](behavior-checks.md#правка-дашборда-и-повторная-сверка-датасета).

- [ ] **Dashboard patch level** (`84fe4c2`). Reject wrong and mixed levels in
  preview and update before any write. On separate copies, save the same Reset
  change with `patch.entry.data` and `dashboard_patch`. Compare the final group,
  warnings and published pointer. Applying the equivalent edit again must cause
  no second write. Check a flat document and the v2 tab restriction too.
- [ ] **Dataset receipt after upgrade** (`645dc4a` to `0662735`). Reconcile the
  original operation when only the order of direct reference IDs changed.
  Check the same Dataset ID, workbook and result revision, overall `completed`,
  item `reconciled_applied`, `write_verified=true`, empty `readback_diff` and
  `write_replayed=false`. Reconcile again and check that no mutation ran.
  Loss, duplicates, substitutions, formula edits or revision drift must keep
  the hold. Report whether the upgrade also ran across two stdio processes.

## Exact-source delivery

Complete feature-branch commit/push, PR checks and required review before merging main. Wait for fetch/merge commands to finish with exit code 0; a returned process/session handle is not completion. Verify the intended merge SHA belongs to fetched `origin/main`, then build from a clean checkout of that exact SHA. Do not build or install while a dependent Git command is running. Record source SHA → archive SHA256 → installed package/content digest and plugin assets. Preserve a delivered merge SHA if main later advances with unrelated work; do not restart delivery indefinitely. Unknown native `source_commit` remains null.

Refresh the selected existing runtime and plugin from that source; do not add a second MCP registration. Verify site-packages import outside the checkout with no `PYTHONPATH=src`, installed stdio/closed schemas and authorized read probes. After completing all local setup, request one full host restart if required, retain a private RESUME and wait for the user's return before native acceptance.

Use the [R1–R3 acceptance card](live_test_plan.md) for relevant release changes. Existing CI/offline checks remain required; neither their pass counts nor installed smoke substitute for native/provider/rendered evidence.


## Historical SDK qualification for 1.2.30

Release 1.2.30 used `datalens-sdk==3.2.0`, the latest non-prerelease official release checked on
2026-10-08. GitHub and PyPI wheel/sdist SHA256 match. This supersedes the 1.2.29
pin decision; that release's diagnostics and historical receipts remain valid.
See [the contract matrix](sdk-v3-compatibility.md) for exact migration boundaries.

The historical dashboard payload is retained with its original SDK version and
hash. Prepare an equivalent payload on the new SDK without dispatch and report
its own version/hash. Neither compatibility nor a dependency upgrade establishes
the cause or outcome of an earlier unknown provider response. Do not replay it.

Static, fixture, installed-stdio and native/live/UI evidence remain separate.

## Contract acceptance from SDK 3.3.1

For each release follow the [offline comparison and qualification instructions](../contract-updates.md) before freezing. Check both current specifications, active optional legacy inputs, documentation inventories, API histories and the published SDK. Record normalized diffs, rights and side effects. Update domain adapters, models, generators, validators, skills and regressions. Track installation-dependent candidates separately. An unhandled difference or stale evidence for a changed route needs review before publication.

After targeted checks run the full suite and archive gates once on the frozen source.

```bash
python -m pytest tests/replacement -q --verify-domain-coverage
python -m ruff check src/datalens_dev_mcp tests/replacement
python -m build
python -m twine check dist/*
python scripts/check_public_release.py dist/*.whl dist/*.tar.gz
git diff --check
```

Use an isolated wheel environment and `scripts/installed_smoke.py` outside the source import path. Compare the plugin stamp and actual selected skill files. Do not infer deployment rights from a public schema, synthetic provider checks or a read-only Cloud probe. Qualify Enterprise with documented and synthetic contracts when a target installation is unavailable. Always mark missing native or live evidence.

Install the same Linux-built wheel on Windows and run the smoke check against a fresh checkout with `core.autocrlf=true`. The tracked attributes keep the measured source and skill files in LF. Build, archive and runtime checks sort relative path components case-sensitively, encode the slash-separated path in UTF-8, then hash the separator byte and the original file bytes. A one-byte edit or a conversion to CRLF must fail the comparison. If `skills_match_build` is false, check the selected plugin root and reinstall matching files from a clean checkout. Preserve local edits separately. Never accept a second digest or normalize files during verification.
