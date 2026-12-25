"""Compare DataLens contracts offline. Only --prepare writes normalized development files."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from collections import Counter
from pathlib import Path
from typing import Any

from datalens_dev_mcp.api.contracts import compare, digest, normalize
from datalens_dev_mcp.api.policy import policy, tested_status
from datalens_dev_mcp.api.sdk_adapter import SDK_VERSION

ROOT = Path(__file__).resolve().parents[1] / "src" / "datalens_dev_mcp" / "schemas"
SDK_REF = "4945a4b1dc60b667120e56510e4887c2da7b1f8b"
CLOUD = "https://api.datalens.tech/json/"
ENTERPRISE = f"https://github.com/datalens-tech/datalens-sdk/blob/{SDK_REF}/spec/enterprise.json"
EDITION_DIR = {"yacloud": "current", "enterprise": "on-premises"}


def read(path: Path) -> dict[str, Any]:
    return json.loads(path.read_bytes())


def bundled(root: Path, edition: str) -> dict:
    index = read(root / "supported-operations.json")
    rows = {r["method"]: r for r in index["operations"] if r.get("installation") == edition}
    return {"operations": rows, **read(root / f"{edition}-schemas.json")}


def compare_pages(previous: dict, current: dict) -> list[dict]:
    differences = []
    for key in sorted(set(current) | set(previous)):
        if current.get(key) == previous.get(key):
            continue
        category = next((label for pattern, label in (
            ("changelog|release-notes", "release"), ("limits|quota", "limits"),
            ("security|access|permission", "permissions"), ("api-ref", "operation"),
        ) if re.search(pattern, key, re.IGNORECASE)), "documentation")
        action = "added" if key not in previous else "removed" if key not in current else "changed"
        differences.append({"page": key, "kind": action, "review": category})
    return differences


def document_links(folder: Path | None, edition: str) -> tuple[dict, dict, dict]:
    if folder is None:
        return {}, {}, {}
    root = folder / EDITION_DIR[edition]
    inventory = read(root / "api_inventory.json")["operations"]
    links = {}
    for row in inventory:
        endpoint = row.get("path") or row.get("endpoint")
        method = endpoint.rsplit("/", 1)[-1]
        url = row.get("markdown_source_url") or row.get("source_url")
        if url and re.fullmatch(r"https://(?:yandex\.cloud|datalens\.ru)/[^?#\s]+", url.split("#")[0]):
            links[method] = url.split("#")[0]
    # Hash page contents, not anchor validity or installation-specific filesystem paths.
    pages = {}
    with (root / "pages.jsonl").open(encoding="utf-8") as stream:
        for line in stream:
            page = json.loads(line)
            url = page["source_url"].split("#")[0]
            prefix = ("https://yandex.cloud/ru/docs/datalens/" if edition == "yacloud" else
                      "https://datalens.ru/on-premises/docs/ru/")
            if not url.startswith(prefix) or "?" in url:
                raise ValueError("Only public DataLens documentation URLs can be indexed")
            content = page.get("content_md") or page.get("content_text")
            if not content and page.get("html_path"):
                html = (root / page["html_path"]).resolve()
                if root.resolve() not in html.parents:
                    raise ValueError("HTML fallback must be in the documentation archive")
                content = html.read_text(encoding="utf-8")
            if not content:
                raise ValueError("Missing documentation page content")
            pages[url] = digest(content)
    return links, {"page_count": len(pages), "pages_digest": digest(pages), "reference_methods": len(links)}, pages


def prepare(root: Path, edition: str, spec: Path, catalog: dict, timestamp: str, links: dict, docs: dict,
            *, source: str, tested: dict) -> None:
    root.mkdir(parents=True, exist_ok=True)
    index_file = root / "supported-operations.json"
    index = read(index_file) if index_file.exists() else {}
    index.update(schema_version=2, official_sdk={"package": "datalens-sdk", "version": SDK_VERSION,
                                                 "tag": "v" + SDK_VERSION})
    saved = {op["method"]: op for op in index.get("operations", []) if op.get("installation", edition) == edition}
    other = [op for op in index.get("operations", []) if op.get("installation") not in (None, edition)]
    rows = []
    for method, contract in catalog["operations"].items():
        old = saved.get(method, {})
        meta = {k: old[k] for k in ("contract_kind", "revision_contract", "readback_required", "example",
                                    "example_note", "request_contract", "response_contract", "limitation") if k in old}
        meta.setdefault("contract_kind", "operation_metadata")
        owner = policy(contract)
        doc = links.get(method)
        evidence = source
        if edition == "enterprise" and method == "exchangeServiceAccountToken" and source == "sdk":
            evidence = "enterprise_reference"
        row = {**meta, **contract, **owner, "installation": edition, "source": evidence,
               "documentation": doc or (CLOUD if edition == "yacloud" else ENTERPRISE),
               "has_reference_page": bool(doc), "documentation_snapshot": timestamp,
               "requires_installation_check": edition == "enterprise" and not doc,
               "verified": "sdk_" + SDK_VERSION if owner["backend"] == "official_sdk" else "schema"}
        proof = tested.get(method, old.get("tested_digest"))
        if proof and proof == row["schema_digest"]:
            row.update(tested_digest=proof, contract_tested=True, verification_status=tested_status(method))
        rows.append(row)
    metadata = {
        **docs, "retrieved_at": timestamp, "api_version": catalog["api_version"],
        "sha256": hashlib.sha256(spec.read_bytes()).hexdigest(), "source": source,
        "schema_count": len(catalog["schemas"]), "path_count": len(rows),
        "scope_counts": dict(Counter(op["authorization_scope"] or "unmarked" for op in rows)),
        "experimental_count": sum(op["experimental"] for op in rows),
        "implemented_count": sum(op["implemented"] for op in rows),
        "contract_tested_count": sum(op["contract_tested"] for op in rows),
    }
    if edition == "enterprise":
        metadata["release_candidates"] = ["getChartScreenshot", "getDashScreenshot", "getTenantDetails"]
        if source == "sdk":
            metadata["sdk_commit"] = SDK_REF
    else:
        index["upstream_openapi"] = metadata
    index.setdefault("editions", {})[edition] = metadata
    rows = sorted(other + rows, key=lambda r: (r["installation"], r["method"]))
    index.pop("operations", None)
    index["operation_count"] = len(rows)
    index["distinct_method_count"] = len({r["method"] for r in rows})
    # One operation / definition per line keeps pull request diffs reviewable.
    def dump(obj: Any) -> str:
        return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    index_file.write_text(json.dumps(index, ensure_ascii=False, sort_keys=True, indent=2)[:-2] +
                          ',\n  "operations": [\n    ' + ",\n    ".join(dump(row) for row in rows) +
                          "\n  ]\n}\n", encoding="utf-8")
    (root / f"{edition}-schemas.json").write_text(
        '{"api_version":' + dump(catalog["api_version"]) + ',\n"schemas":{\n' +
        ",\n".join(dump(k) + ":" + dump(v) for k, v in sorted(catalog["schemas"].items())) +
        '},\n"text_digests":' + dump(catalog["text_digests"]) + '}\n', encoding="utf-8")


LEGACY_SOURCES = {
    "yacloud": ("https://api.datalens.tech/2/json/",
                "c917dc9a095f5dc8a8efab9925895820abfe0f1542af69c3dddeae54d88ba471"),
    "enterprise": ("https://github.com/datalens-tech/datalens-sdk/blob/v0.9.0/spec/enterprise.json",
                   "b0c4e9b9e09ef72bbc7ddbd56350ca67fef4cff2476dc6f1834aad5536d2158c"),
}


def prepare_legacy(root: Path, edition: str, spec: Path, catalog: dict, timestamp: str, tested: dict) -> dict:
    """Pin older wire formats as a small checked delta. Never overwrite the V3 baseline."""
    source, checksum = LEGACY_SOURCES[edition]
    if hashlib.sha256(spec.read_bytes()).hexdigest() != checksum:
        raise ValueError("Review this legacy specification and update its source before packaging")
    base = bundled(root, edition)
    definitions = catalog["schemas"]
    shared = {k: digest(v) for k, v in definitions.items() if base["schemas"].get(k) == v}
    changed = {k: v for k, v in definitions.items() if k not in shared}
    rows = []
    for name, contract in catalog["operations"].items():
        row = {**contract, "installation": edition, "legacy_format": True, "source": "legacy", "documentation": source,
               "contract_kind": "operation_metadata", "documentation_snapshot": timestamp,
               "requires_installation_check": True}
        if tested.get(name) == contract["schema_digest"]:
            row["tested_digest"] = tested[name]
        rows.append(row)
    metadata = {"api_version": "2", "source": source, "sha256": checksum, "retrieved_at": timestamp,
                "schema_count": len(definitions), "path_count": len(rows),
                "contract_tested_count": sum("tested_digest" in item for item in rows)}
    output = {"metadata": metadata, "operations": rows, "shared": shared, "schemas": changed}
    (root / f"{edition}-v2.json").write_text(json.dumps(output, sort_keys=True, ensure_ascii=False,
                                                      separators=(",", ":")) + "\n", encoding="utf-8")
    return metadata


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--edition", required=True, choices=(*EDITION_DIR, "cloud"))
    parser.add_argument("--docs-root", type=Path, default=os.getenv("DATALENS_DOCS_ROOT"))
    parser.add_argument("--spec", "--swagger", type=Path)
    parser.add_argument("--source", choices=["public", "sdk", "installation", "release"])
    parser.add_argument("--previous", type=Path, default=ROOT)
    parser.add_argument("--snapshot")
    parser.add_argument("--evidence", type=Path)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--check", action="store_true")
    action.add_argument("--prepare", type=Path, metavar="OUTPUT_DIRECTORY")
    args = parser.parse_args()
    edition = "yacloud" if args.edition == "cloud" else args.edition
    source = args.source or ("public" if edition == "yacloud" else "installation")
    spec = args.spec
    if spec is None and edition == "yacloud" and args.docs_root:
        spec = args.docs_root / "current/raw/api/openapi.json"
    if spec is None:
        parser.error("supply --spec or --swagger")
    links, docs, pages = document_links(args.docs_root, edition)
    document = read(spec)
    incoming = normalize(document, include_token_exchange=(edition == "enterprise" and source == "sdk"
                                                          and str(document["info"]["version"]) == "3"))
    if args.prepare:
        if not args.snapshot or not args.docs_root:
            parser.error("--prepare requires --snapshot and --docs-root")
        destination = args.prepare.resolve()
        if source == "installation" and any((root / ".git").exists() for root in (destination, *destination.parents)):
            parser.error("review private installation differences outside Git")
        if incoming["api_version"] == "2":
            print(json.dumps(prepare_legacy(args.prepare, edition, spec, incoming, args.snapshot,
                                            read(args.evidence) if args.evidence else {}), sort_keys=True))
            return 0
        if incoming["api_version"] != "3":
            parser.error("Review the new API version before replacing any packaged catalog")
        prepare(args.prepare, edition, spec, incoming, args.snapshot, links, docs, source=source,
                tested=read(args.evidence) if args.evidence else {})
        (args.prepare / f"{edition}-pages.json").write_text(
            json.dumps(pages, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(read(args.prepare / "supported-operations.json")["editions"][edition], sort_keys=True))
        return 0
    if args.previous.is_dir() and incoming["api_version"] == "2":
        legacy = read(args.previous / f"{edition}-v2.json")
        shared = bundled(args.previous, edition)["schemas"]
        previous = {"api_version": "2", "operations": {op["method"]: op for op in legacy["operations"]},
                    "schemas": {**{key: shared[key] for key in legacy["shared"]}, **legacy["schemas"]}}
        metadata = {}
    elif args.previous.is_dir():
        previous = bundled(args.previous, edition)
        metadata = read(args.previous / "supported-operations.json")["editions"][edition]
    else:
        previous, metadata = normalize(read(args.previous)), {}
    result = compare(previous, incoming)
    if docs and metadata and docs["pages_digest"] != metadata.get("pages_digest"):
        result["documentation_changed"] = True
        index = args.previous / f"{edition}-pages.json"
        if index.is_file():
            result["pages"] = compare_pages(read(index), pages)
    if result["added"]:
        result["effects_to_review"] = {
            name: policy(incoming["operations"][name])["effect"] for name in result["added"]}
    print(json.dumps(result, sort_keys=True, ensure_ascii=False, indent=2))
    return int(args.check and any(result.values()))


if __name__ == "__main__":
    raise SystemExit(main())
