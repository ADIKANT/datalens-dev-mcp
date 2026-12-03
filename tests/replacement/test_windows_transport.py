from __future__ import annotations

import json
import os
import subprocess
import sys

from datalens_dev_mcp.operation_store import OperationStore


def test_operation_lease_excludes_another_process_and_survives_receipt_replace(tmp_path):
    store = OperationStore(tmp_path)
    script = """
import sys
from datalens_dev_mcp.operation_store import OperationStore
with OperationStore(sys.argv[1]).mutation_lease('sample') as acquired:
    print(int(acquired))
"""

    def competing_lease():
        return subprocess.check_output([sys.executable, "-c", script, str(tmp_path)], text=True).strip()

    with store.mutation_lease("sample") as acquired:
        assert acquired
        assert competing_lease() == "0"
        record = {"operation_id": "sample", "status": "pending", "effect": "create"}
        store.put(record)
        record["status"] = "completed"
        store.put(record)
        assert store.get("sample")["store_version"] == 2
    assert competing_lease() == "1"


def test_stdio_uses_utf8_with_a_legacy_host_encoding():
    message = {"jsonrpc": "2.0", "id": "пример → ✓", "method": "ping"}
    result = subprocess.run(
        [sys.executable, "-m", "datalens_dev_mcp.cli", "stdio"],
        input=(json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8"),
        capture_output=True,
        timeout=15,
        env={**os.environ, "PYTHONIOENCODING": "cp1251"},
        check=True,
    )
    assert json.loads(result.stdout.decode("utf-8"))["id"] == message["id"]
