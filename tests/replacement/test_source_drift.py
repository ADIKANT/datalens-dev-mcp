"""Only normalized public identifiers, digests and change classifications may leave the importer."""
import json
from copy import deepcopy
from pathlib import Path

from datalens_dev_mcp.api.contracts import compare, normalize


def test_names_only_diff_tracks_restrictions_and_alternative_shapes():
    source = {"info": {"version": "3"}, "paths": {"/rpc/getExample": {"post": {
        "tags": ["Example"], "summary": "Synthetic", "parameters": [],
        "requestBody": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Query"}}}},
        "responses": {"200": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Rows"}}}}},
    }}}, "components": {"schemas": {
        "Query": {"type": "object", "properties": {"field": {"$ref": "#/components/schemas/Input"}}},
        "Input": {"type": "string", "default": "old", "maxLength": 100},
        "Rows": {"type": "array", "items": {"anyOf": [{"type": "integer"}]}},
    }}}
    changed = deepcopy(source)
    fields = changed["components"]["schemas"]
    fields["Input"].update(maxLength=50, default="do-not-print", deprecated=True)
    fields["Query"]["required"] = ["field"]
    fields["Rows"]["items"]["anyOf"].append({"type": "null"})
    delta = compare(normalize(source), normalize(changed))
    summary = {item["path"]: item for item in delta["changed"]["getExample"]}
    assert summary["schemas/Input/maxLength"]["change"] == "constraint"
    assert summary["schemas/Input/default"]["severity"] == "adaptation"
    assert summary["schemas/Query/required"]["change"] == "required_fields"
    assert summary["schemas/Rows/items/anyOf/1"]["change"] == "union_variant"
    assert "do-not-print" not in json.dumps(delta)


def test_edition_document_index_preserves_pages_with_broken_anchors_and_ignores_local_paths(tmp_path):
    from scripts.sync_contracts import compare_pages, document_links

    directory = tmp_path / "on-premises"
    directory.mkdir()
    base = "https://datalens.ru/on-premises/docs/ru/"
    endpoint = {"path": "/rpc/getExample", "source_url": base + "api-ref/getExample.html#missing"}
    (directory / "api_inventory.json").write_text(json.dumps({"operations": [endpoint]}))
    pages = [{"source_url": base + "changelog.html", "content_md": "Only a digest may leave the archive"},
             {"source_url": base + "concepts/limits.html", "content_text": "quota"},
             {"source_url": endpoint["source_url"], "content_text": "source", "local_path": "private"}]
    (directory / "pages.jsonl").write_text("\n".join(map(json.dumps, pages)))
    links, meta, fingerprints = document_links(tmp_path, "enterprise")
    assert links["getExample"].endswith("getExample.html")
    assert meta["page_count"] == len(fingerprints) == 3
    assert all("#" not in path for path in fingerprints)
    old = {k: "previous" for k in fingerprints}
    report = compare_pages(old, fingerprints)
    assert "private" not in str(report) and "Only a digest" not in str(report)
    assert {row["review"] for row in report} == {"release", "limits", "operation"}


def test_public_changes_are_recalculated_from_known_operations():
    from datalens_dev_mcp.api.schemas import OperationRegistry

    root = Path(__file__).resolve().parents[2] / "src/datalens_dev_mcp/schemas"
    for edition in ("yacloud", "enterprise"):
        registry = OperationRegistry.load(edition)
        content = json.loads((root / f"{edition}-pages.json").read_bytes())
        assert len(content) == registry.metadata["page_count"]
        assert all(len(item) == 64 for item in content.values())
        assert all(key.startswith("https://") and "?" not in key for key in content)
        assert all(row["tool"] or not row["implemented"] for row in registry.list())
