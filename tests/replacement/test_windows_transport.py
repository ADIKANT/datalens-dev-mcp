from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from datalens_dev_mcp.api.errors import DataLensSafetyError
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
        return subprocess.check_output([sys.executable, "-c", script, str(tmp_path)], text=True, timeout=15).strip()

    with store.mutation_lease("sample") as acquired:
        assert acquired
        assert competing_lease() == "0"
        record = {"operation_id": "sample", "status": "pending", "effect": "create"}
        store.put(record)
        record["status"] = "completed"
        store.put(record)
        assert store.get("sample")["store_version"] == 2
    assert competing_lease() == "1"


def test_cleanup_lease_releases_after_interruption(tmp_path):
    store = OperationStore(tmp_path)
    with pytest.raises(RuntimeError, match="synthetic interruption"), store.cleanup_lock("target"):
        with pytest.raises(DataLensSafetyError), OperationStore(tmp_path).cleanup_lock("target"):
            pytest.fail("Concurrent cleanup entered the same scope")
        with OperationStore(tmp_path).cleanup_lock("other"):
            raise RuntimeError("synthetic interruption")
    with OperationStore(tmp_path).cleanup_lock("target"):
        assert store.get("unused") is None


@pytest.mark.parametrize("ascii_input", [True, False])
def test_stdio_uses_utf8_with_a_legacy_host_encoding(ascii_input):
    message = {"jsonrpc": "2.0", "id": "Итог → ✓", "method": "ping"}
    result = subprocess.run(
        [sys.executable, "-m", "datalens_dev_mcp.cli", "stdio"],
        input=(json.dumps(message, ensure_ascii=ascii_input) + "\n").encode("utf-8"),
        capture_output=True,
        timeout=15,
        env={**os.environ, "PYTHONIOENCODING": "cp1251"},
        check=True,
    )
    assert json.loads(result.stdout.decode("utf-8"))["id"] == message["id"]
