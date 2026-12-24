"""Measure local admission and verified receipt storage using synthetic Editor objects."""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from datalens_dev_mcp import __version__
from datalens_dev_mcp.objects.write import ObjectMutationService
from datalens_dev_mcp.operation_store import OperationStore


class LocalEditor:
    def __init__(self):
        self.documents = {}
        self.reads = 0

    def create(self, draft, destination):
        key = destination["workbook_id"] + "-" + draft["name"]
        assert key not in self.documents
        self.documents[key] = {**draft["snapshot"], "entryId": key, "revId": "saved"}
        return {"object_id": key, "object": self.documents[key]}

    def object_get(self, object_type, object_id, *, branch):
        self.reads += 1
        assert object_type == "editor_chart" and branch == "saved"
        return {
            "ok": True,
            "object": self.documents[object_id],
            "identity": {"object_type": object_type, "object_id": object_id, "branch": branch, "revision_id": "saved"},
        }


def run(root, count, batch_size, size):
    provider = LocalEditor()
    durations = []
    text_reads = 0
    real = Path.read_text

    def counted(path, *args, **kwargs):
        nonlocal text_reads
        if path.suffix == ".json" and path.parent == root:
            text_reads += 1
        return real(path, *args, **kwargs)

    with patch.object(Path, "read_text", counted):
        for index in range(0, count, batch_size):
            start = time.perf_counter()
            service = ObjectMutationService(
                reader=provider, backend=provider, store=OperationStore(root), provider_scope="synthetic"
            )
            drafts = [
                {
                    "object_type": "editor_chart",
                    "client_ref": f"entry-{n}",
                    "name": f"item-{n}",
                    "snapshot": {"name": f"item-{n}", "data": {"prepare": "/*" + "x" * size + "*/"}},
                }
                for n in range(index, min(index + batch_size, count))
            ]
            result = service.create_objects(drafts, {"workbook_id": f"book-{index % 7}"}, operation_id=f"batch-{index}")
            assert result["ok"] and all(item["write_verified"] for item in result["results"])
            durations.append(time.perf_counter() - start)
        assert provider.reads == len(provider.documents) == count
    replay = service.create_objects(drafts, {"workbook_id": f"book-{index % 7}"}, operation_id=f"batch-{index}")
    assert replay["ok"] and provider.reads == len(provider.documents) == count
    return {
        "version": __version__,
        "python": sys.version.split()[0],
        "objects": count,
        "batch_size": batch_size,
        "verified": provider.reads,
        "payload_padding": size,
        "reads_of_receipt_text": text_reads,
        "receipt_files": sum(1 for _ in root.glob("*.json")),
        "seconds": round(sum(durations), 3),
        "first_quarter_ms": round(statistics.median(durations[: max(1, len(durations) // 4)]) * 1000, 3),
        "last_quarter_ms": round(statistics.median(durations[-max(1, len(durations) // 4) :]) * 1000, 3),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--objects", type=int, default=300)
    parser.add_argument("--batch", type=int, default=1)
    parser.add_argument("--padding", type=int, default=2048)
    args = parser.parse_args()
    if args.objects < 1 or args.batch < 1 or args.padding < 0:
        parser.error("Expected positive sizes and nonnegative padding")
    with tempfile.TemporaryDirectory() as directory:
        print(json.dumps(run(Path(directory), args.objects, args.batch, args.padding)))
