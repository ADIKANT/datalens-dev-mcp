# Maintaining Cloud and Enterprise contracts

The [coverage summary](datalens/api_contract_coverage.md) describes the checked-in baseline. The running plugin loads normalized contracts only. The public repository contains URL and digest indexes, source metadata and required types. Keep raw downloads, local HTML, installation exports, captured responses, tenant data and test receipts outside Git.

## Collect sources

1. Download [Cloud OpenAPI](https://api.datalens.tech/json/) and the [pinned v3 document](https://api.datalens.tech/3/json/). Also compare [Cloud release notes](https://yandex.cloud/ru/docs/datalens/release-notes/) and [API versioning](https://yandex.cloud/ru/docs/datalens/operations/api-versioning). Verify API version, content and SHA256 separately from the SDK version.
2. For Enterprise use the authorized installation's versioned Swagger or an export from that installation. For a public baseline compare the matching published release and [Enterprise SDK specification](https://github.com/datalens-tech/datalens-sdk/blob/4945a4b1dc60b667120e56510e4887c2da7b1f8b/spec/enterprise.json). Check the [product changelog](https://datalens.ru/on-premises/docs/ru/changelog.html) and [service account instructions](https://datalens.ru/on-premises/docs/ru/operations/api-start.html). Track missing release candidates separately. Never treat Cloud shapes alone as installation support.
3. Set `DATALENS_DOCS_ROOT` or `--docs-root` to a local documentation root. Its independent `current` and `on-premises` subdirectories supply the page and API inventories. The Cloud default spec is `current/raw/api/openapi.json`. Hash page content independently of fragment links and use preserved HTML when necessary. Check changed quota, permission, deprecation and source text even when wire schemas match.

## Compare without writing

Use Python 3.11+ in an editable development environment. In these examples the shell variables refer to protected local files and directories.

```bash
python scripts/sync_contracts.py --edition yacloud --spec "$CLOUD_SPEC" --check
python scripts/sync_contracts.py --edition enterprise --spec "$SDK_ENTERPRISE" --source sdk --check
python scripts/sync_contracts.py --edition enterprise --swagger "$INSTALLATION_EXPORT" --check
```

Use `--previous` with a previous normalized schemas directory or a previous raw specification. With no argument the packaged catalog is the baseline. `--check` exits nonzero on differences. Omit it for an informational report. No mutation occurs in either mode. Select a v2 input to compare the separate legacy baseline. Page changes require the documentation root.

Review additions, removals, probable renames, methods, paths, experimental or deprecated status, version headers, security, scope, type, nullability, defaults, required fields, bounds, enum, unions and nested references. A shared type change affects its transitive users. Distinguish editorial changes, compatible extensions, adapter changes, potential breakage and new effects. The diff identifies descriptions to review. A human must interpret changes of meaning, permissions or cost.

## Prepare, qualify and publish

Work in a feature branch. Set `SCHEMAS=src/datalens_dev_mcp/schemas` and supply the verified ISO date in `SNAPSHOT`. For a new contract first generate without evidence. A local installation export may only be prepared into a private directory outside Git. For a new SDK source review and update its pinned revision in the importer with the proven download.

```bash
python scripts/sync_contracts.py --edition yacloud --spec "$CLOUD_SPEC" \
  --snapshot "$SNAPSHOT" --prepare "$SCHEMAS"
python scripts/sync_contracts.py --edition enterprise --spec "$SDK_ENTERPRISE" --source sdk \
  --snapshot "$SNAPSHOT" --prepare "$SCHEMAS"
```

Define the effect, completion and exact typed owner in `api/policy.py`. Update request and response validation, the owning SDK adapter or narrow HTTP path, capability gates, object preservation, diagnostics and scoped recovery. Compare the latest stable SDK against the pinned one. Add positive and negative tests through the public domain tool. No route is enabled merely by downloading a Swagger document. Never accept a caller-selected RPC name, arbitrary header map or unrestricted request body.

The release suite runs `python -m pytest tests/replacement -q --verify-domain-coverage`. For implemented operations the gate observes actual calls from each assigned public tool to a synthetic provider. Both directions must pass validation for that edition and API version. Background reads from another owner do not count. A separately enumerated, provider-disabled method with no owner needs a verified discovery record and refusal tests without dispatch. Keep this evidence distinct from successful execution.

Compare distinct local references in `oneOf` and `anyOf` by identity. Inserting a new alternative should leave existing variants accessible. Confirm the discriminator mapping and retain explicit exclusions. Review any replacement, duplicate, removed reference, header change or changed constraint before extending support.

Run the synthetic wire matrix in a fresh, empty evidence directory. It writes only method names and verified contract digests when every edition and version matches the expected methods and schema digests. A partial run leaves prior files untouched. Never treat previous files as evidence for a later run.

```bash
export DATALENS_CONTRACT_EVIDENCE_DIR="$PRIVATE_DIR/evidence"
mkdir -p "$DATALENS_CONTRACT_EVIDENCE_DIR"
python -m pytest tests/replacement/test_wire_catalog.py -q
```

Repeat the preparation commands with `--evidence "$DATALENS_CONTRACT_EVIDENCE_DIR/yacloud.json"` and the corresponding `enterprise.json`. Generate reviewed legacy deltas **after** v3 with the matching v2 specification and `yacloud-v2.json` or `enterprise-v2.json` evidence. Confirm the four public baselines again with `--check`. Review the generated coverage metadata and documentation, including the bundled skills. Run [release acceptance](testing/stable-releases.md). Record installation, rights, provider, readback and interactive evidence separately.

## Release history of the Cloud baseline

| Snapshot in 2026 | Operations | Schemas | Review focus |
|---|---:|---:|---|
| October 1 | 138 | 587 | Previous plugin baseline |
| October 11 | 143 | 602 | Chart data, favorites, bindings and Spark Applications |
| November 5 | 167 | 665 | Screenshots, states, subscriptions, transfers, catalogs, Trino |
| November 25 | 173 | 675 | Airflow, DataLens Skills, Spark update, retired Cloud audit route |
| December 4 | 174 | 676 | Raw SQL execution |
| December 12 | 179 | 677 | Asynchronous SQL, revisions, Wizard, license types, Trino deletion |
| December 14 | 179 | 677 | Screenshot and entry state IDs require 13 lowercase letters or digits. Wizard line settings support point markers. |
| December 24 | 220 | 722 | Data Catalog lineage and markup, Cloud file imports, skill publication, segmented controls, HTML dataset links and filtered Wizard categories. Lakehouse Jobs remain disabled for MCP. |
| December 31 | 220 | 722 | One new release page and 19 revised pages bring the Cloud index to 903. Reviewed title alignment, line markers, bar spacing, link destinations and Editor table headings. The v3 API export is unchanged. |

Compared with December 14, the December 24 export added 41 methods and changed 13 existing contracts. For 28 additions test dispatch and readback where applicable. For the other 13 verify schema-only discovery and refusal without a transport call. The 159 standalone API descriptions omit 61 OpenAPI methods. Check the v2 contract separately. The [Enterprise SDK comparison](https://github.com/datalens-tech/datalens-sdk/blob/6b3e488f2caecc8805d37d05a6f3b54c12cd08e4/spec/enterprise.json) can identify candidate operations. Confirm them against the deployment before use.

## Reproduce the Public API v2 Wizard defaults

The current runtime uses SDK 3.4.0. The v2 OpenAPI leaves parts of Wizard data open. The [historical converter](https://github.com/datalens-tech/datalens-sdk/tree/v0.9.0) provides an offline reference for synthetic inputs. In a disposable development checkout with the test and development dependencies installed, isolate the reference wheel from the runtime and rebuild only the normalized defaults and request fingerprints.

```bash
set -e
LEGACY_DIR="$(mktemp -d)"
python -m pip download --no-deps --only-binary=:all: -d "$LEGACY_DIR" datalens-sdk==0.9.0
python - "$LEGACY_DIR" <<'PY'
from hashlib import sha256
from pathlib import Path
from sys import argv
wheel, = Path(argv[1]).glob("*.whl")
if sha256(wheel.read_bytes()).hexdigest() != "3f4549a0f58e2781440ab362010079721ae0b73020d9707c3da806524ec87936":
    raise SystemExit("Verify the historical wheel before importing it")
PY
python -m pip install --no-deps --target "$LEGACY_DIR" "$LEGACY_DIR"/*.whl
PYTHONPATH="$LEGACY_DIR:src" python scripts/build_legacy_contracts.py
git diff --exit-code -- src/datalens_dev_mcp/schemas/wizard-v2-templates.json
python -m pytest tests/replacement/test_legacy_wizard.py tests/replacement/test_legacy_authoring.py -q
```

Verify the fingerprints with the current SDK in the final step. Never install the reference SDK as a runtime dependency. The public-tool gate covers 348 v3 and 183 v2 edition contracts. A response tolerated only by an explicit read adapter does not count as a strict schema pass.
