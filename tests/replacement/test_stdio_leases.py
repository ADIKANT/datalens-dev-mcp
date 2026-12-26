import json
import os
import subprocess
import sys
import time
from pathlib import Path
from queue import Queue
from threading import Thread

import pytest

TOOL = {
    "name": "probe",
    "description": "Synthetic state probe",
    "inputSchema": {"type": "object", "properties": {"label": {"type": "string"}}},
}
META = {"io.modelcontextprotocol/protocolVersion": "2026-07-28"}
WORKER = r"""
import json
import os
import sys
import time
from pathlib import Path

def mark(event):
    # Each process owns its file. Concurrent append can overwrite a sibling's event on Windows.
    with Path(f"events-{os.getpid()}").open("a", encoding="utf-8") as log:
        print(f"{os.getpid()} {event}", file=log)

def wait_for(name):
    for _ in range(1000):
        if Path(name).exists():
            return
        time.sleep(0.01)
    raise TimeoutError(name)

mark("start")
count = 0
for line in sys.stdin:
    request = json.loads(line)
    method = request["method"]
    if method == "initialize":
        result = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                  "serverInfo": {"name": "probe", "version": "1"}}
    elif method == "tools/list":
        result = {"tools": [json.loads(sys.argv[1])]}
    elif method == "notifications/cancelled":
        mark("cancel")
        continue
    elif method == "tools/call":
        count += 1
        mark("call")
        args = request["params"]["arguments"]
        if args.get("crash"):
            os._exit(9)
        if args.get("wait"):
            wait_for("answer")
        result = {"pid": os.getpid(), "count": count, "args": args, "meta": request["params"]["_meta"],
                  "cwd": str(Path.cwd()), "profile": os.environ["DATALENS_TEST_PROFILE"]}
    else:
        continue
    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
    if method == "tools/call" and args.get("wait"):
        wait_for("unwind")
        mark("unwound")
mark("exit")
"""


@pytest.fixture
def peer(tmp_path):
    worker = tmp_path / "worker.py"
    worker.write_text(WORKER, encoding="utf-8")
    command = [sys.executable, "-X", "utf8", str(worker), json.dumps(TOOL)]
    launcher = (
        "import sys\n"
        "from datalens_dev_mcp.stdio import _Connection, _decode\n"
        "_Connection(sys.argv[1:]).run(map(_decode, sys.stdin))\n"
    )
    process = subprocess.Popen(
        [sys.executable, "-c", launcher, *command],
        cwd=tmp_path, env={**os.environ, "DATALENS_TEST_PROFILE": "isolated-profile"},
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8",
    )
    output = Queue()

    def read():
        for line in process.stdout:
            output.put(json.loads(line))

    reader = Thread(target=read, daemon=True)
    reader.start()

    def send(request_id, method, *, meta=None, **params):
        frame = {"jsonrpc": "2.0", "method": method, "params": {"_meta": {**META, **(meta or {})}, **params}}
        if request_id is not None:
            frame["id"] = request_id
        print(json.dumps(frame), file=process.stdin, flush=True)

    def receive(request_id):
        response = output.get(timeout=10)
        assert response["id"] == request_id, response
        return response

    try:
        yield send, receive
    finally:
        (tmp_path / "answer").touch()
        (tmp_path / "unwind").touch()
        process.stdin.close()
        try:
            assert process.wait(timeout=10) == 0
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            reader.join(timeout=2)
            process.stdout.close()


def test_catalog_and_lease_lifecycle(peer, tmp_path):
    send, receive = peer
    extension = {"extensions": {"codex/connection-lease": {}}}
    send(1, "server/discover", meta={"io.modelcontextprotocol/clientCapabilities": extension})
    assert receive(1)["result"]["capabilities"] == {"tools": {}, **extension}

    def events():
        return [event for path in tmp_path.glob("events-*")
                for event in path.read_text(encoding="utf-8").splitlines()]

    discovery_pid = events()[0].split()[0]
    assert events() == [f"{discovery_pid} start", f"{discovery_pid} exit"]
    for request_id, lease in [(2, "a"), (4, "b")]:
        send(request_id, "codex/connection/open", leaseId=lease)
        assert receive(request_id)["result"] == {"resultType": "complete"}
        send(request_id + 1, "tools/list")
        assert receive(request_id + 1)["result"]["tools"] == [TOOL]
    assert len(events()) == 2

    def call(request_id, lease, owner, **args):
        send(request_id, "tools/call", meta={
            "codex/connectionLease": lease, "threadId": owner, "client-param": "preserved",
        }, name="probe", arguments=args)

    call(6, "a", "chat-a", label="данные", wait=True)
    call(7, "b", "chat-b")
    second = receive(7)["result"]
    assert second["count"] == 1
    send(8, "codex/connection/release", leaseId="a")
    assert "result" in receive(8)
    call(9, "a", "chat-a")
    assert receive(9)["error"]["code"] == -32602
    call(10, "b", "chat-a")
    assert receive(10)["error"]["code"] == -32602

    send(None, "notifications/cancelled", meta={"codex/connectionLease": "a"}, requestId=6)
    send(None, "notifications/cancelled", meta={"codex/connectionLease": "b"}, requestId=6)
    (tmp_path / "answer").touch()
    first = receive(6)["result"]
    a, b = first["pid"], second["pid"]
    assert a != b and int(discovery_pid) not in (a, b)
    assert first["count"] == 1 and first["args"] == {"label": "данные", "wait": True}
    assert first["meta"] == {"threadId": "chat-a", "client-param": "preserved"}
    assert Path(first["cwd"]).resolve() == tmp_path.resolve() and first["profile"] == "isolated-profile"
    assert f"{a} exit" not in events()
    (tmp_path / "unwind").touch()
    deadline = time.monotonic() + 10
    while f"{a} exit" not in events() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert [event for event in events() if event.startswith(f"{a} ")] == [
        f"{a} start", f"{a} call", f"{a} unwound", f"{a} cancel", f"{a} exit",
    ]

    call(11, "b", "chat-b")
    still_active = receive(11)["result"]
    assert (still_active["pid"], still_active["count"]) == (b, 2)
    call(12, "b", "chat-b", crash=True)
    assert receive(12)["error"]["code"] == -32603
    call(13, "b", "chat-b")
    assert receive(13)["error"]["code"] == -32603
    assert sum(line.endswith(" start") for line in events()) == 3
    assert events().count(f"{b} call") == 3
