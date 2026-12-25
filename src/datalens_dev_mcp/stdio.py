"""Negotiate Codex leases before importing the DataLens server."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from itertools import chain
from queue import SimpleQueue
from threading import Event, Lock, Thread

VERSION = "2026-07-28"
PREFIX = "io.modelcontextprotocol/"
EXTENSION = "codex/connection-lease"
LEASE_KEY = "codex/connectionLease"
CACHE = {"ttlMs": 30_000, "cacheScope": "private"}
EMPTY_LISTS = {
    "resources/list": "resources",
    "resources/templates/list": "resourceTemplates",
    "prompts/list": "prompts",
}


def _frame(**fields):
    return {"jsonrpc": "2.0", **fields}


def _line(frame):
    return json.dumps(frame, ensure_ascii=False, separators=(",", ":")) + "\n"


def _initialize():
    return (
        _frame(id=0, method="initialize", params={
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "datalens-stdio", "version": "1"},
        }),
        _frame(method="notifications/initialized"),
    )


def _worker_env():
    env = os.environ.copy()
    env.pop("CODEX_MCP_PROTOCOL_VERSION", None)
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _catalog(command):
    # The DataLens worker accepts pipelined requests and has a static, unpaginated tools list.
    completed = subprocess.run(
        command, env=_worker_env(), check=True, stdout=subprocess.PIPE,
        input="".join(map(_line, (*_initialize(), _frame(id=1, method="tools/list")))),
        encoding="utf-8", timeout=15,
    )
    replies = {frame["id"]: frame["result"] for frame in map(json.loads, completed.stdout.splitlines())}
    discovery, listing = replies[0], replies[1]
    if (discovery["capabilities"].keys() != {"tools"} or discovery["capabilities"]["tools"].get("listChanged")
            or "nextCursor" in listing or not isinstance(listing["tools"], list)):
        raise ValueError("Expected a static tool catalog")
    return discovery, listing["tools"]


class _Worker:
    def __init__(self, connection, lease_id, owner):
        self.connection = connection
        self.lease_id = lease_id
        self.owner = owner
        self.inbox = SimpleQueue()
        self.pending = set()
        self.released = False
        self.stopped = False
        self.output_ended = Event()
        self.process = subprocess.Popen(
            connection.command, env=_worker_env(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8",
        )
        self.thread = Thread(target=self._run, name="datalens-lease")

    def close(self):
        self.released = True
        if not self.pending:
            self.inbox.put(None)

    def _read(self):
        try:
            first = json.loads(self.process.stdout.readline())
            if first.get("id") != 0 or "result" not in first:
                return
            for line in self.process.stdout:
                frame = json.loads(line)
                if not isinstance(frame, dict):
                    return
                self.connection.receive(self, frame)
        except (OSError, ValueError, AttributeError):
            pass
        finally:
            self.output_ended.set()
            self.inbox.put(None)

    def _run(self):
        reader = Thread(target=self._read, name="datalens-lease-output")
        reader.start()
        try:
            for frame in chain(_initialize(), iter(self.inbox.get, None)):
                if self.output_ended.is_set():
                    break
                self.process.stdin.write(_line(frame))
                self.process.stdin.flush()
        except (OSError, ValueError):
            pass
        finally:
            try:
                self.process.stdin.close()
            except OSError:
                pass
            # The server waits for its domain executor on EOF. A budget response
            # may already have been sent while a provider call is still unwinding.
            self.process.wait()
            reader.join()
            self.process.stdout.close()
            self.connection.worker_stopped(self)


class _Connection:
    def __init__(self, command):
        self.command = command
        self.lock = Lock()
        self.discovery = None
        self.tools = None
        self.shared = False
        self.leases = {}
        self.workers = set()
        self.requests = {}
        self.output_open = True

    def reply(self, request_id, result=None, *, error=None):
        if not self.output_open:
            return
        body = {"error": error} if error is not None else {"result": {**(result or {}), "resultType": "complete"}}
        try:
            sys.stdout.write(_line(_frame(id=request_id, **body)))
            sys.stdout.flush()
        except BrokenPipeError:
            self.output_open = False

    def fail(self, request_id, code, message, **fields):
        self.reply(request_id, error={"code": code, "message": message, **fields})

    def receive(self, worker, frame):
        with self.lock:
            request_id = frame.get("id")
            if (type(request_id) not in (str, int) or self.requests.get(request_id) is not worker
                    or "method" in frame or not ({"result", "error"} & frame.keys())):
                return
            del self.requests[request_id]
            worker.pending.remove(request_id)
            self.reply(request_id, frame.get("result"), error=frame.get("error"))
            if worker.released and not worker.pending:
                worker.inbox.put(None)

    def worker_stopped(self, worker):
        with self.lock:
            worker.stopped = True
            for request_id in worker.pending:
                del self.requests[request_id]
                self.fail(request_id, -32603, "DataLens worker stopped. Check the operation status before retrying.")
            worker.pending.clear()
            self.workers.remove(worker)

    def discover(self, request_id, meta):
        if self.discovery is None:
            try:
                self.discovery, self.tools = _catalog(self.command)
            except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError):
                self.fail(request_id, -32603, "Unable to load the DataLens tool catalog.")
                return
            client = meta.get(PREFIX + "clientCapabilities")
            extensions = client.get("extensions") if isinstance(client, dict) else None
            self.shared = isinstance(extensions, dict) and EXTENSION in extensions
            if not self.shared:
                self.leases[None] = None
        capabilities = {"tools": {}}
        if self.shared:
            capabilities["extensions"] = {EXTENSION: {}}
        result = {
            **CACHE, "supportedVersions": [VERSION], "capabilities": capabilities,
            "_meta": {PREFIX + "serverInfo": self.discovery["serverInfo"]},
        }
        if "instructions" in self.discovery:
            result["instructions"] = self.discovery["instructions"]
        self.reply(request_id, result)

    def call(self, request_id, params, meta):
        lease_id = meta.get(LEASE_KEY) if self.shared else None
        if (self.shared and not isinstance(lease_id, str)) or lease_id not in self.leases:
            self.fail(request_id, -32602, "No matching DataLens connection lease.")
            return
        if not isinstance(params.get("name"), str) or not isinstance(params.get("arguments", {}), dict):
            self.fail(request_id, -32602, "Invalid tool call.")
            return
        owner = meta.get("threadId")
        worker = self.leases[lease_id]
        if worker is None:
            try:
                worker = _Worker(self, lease_id, owner)
            except OSError:
                self.fail(request_id, -32603, "Unable to start the DataLens worker.")
                return
            self.leases[lease_id] = worker
            self.workers.add(worker)
            worker.thread.start()
        if owner != worker.owner:
            self.fail(request_id, -32602, "No matching DataLens connection lease.")
            return
        if worker.stopped:
            self.fail(request_id, -32603, "DataLens worker stopped. Open a new connection.")
            return
        local_meta = {key: value for key, value in meta.items() if not key.startswith(PREFIX) and key != LEASE_KEY}
        self.requests[request_id] = worker
        worker.pending.add(request_id)
        worker.inbox.put(_frame(id=request_id, method="tools/call", params={**params, "_meta": local_meta}))

    def handle(self, frame):
        if not isinstance(frame, dict):
            return
        method, request_id = frame.get("method"), frame.get("id")
        params = frame.get("params", {})
        meta = params.get("_meta", {}) if isinstance(params, dict) else None
        if method == "notifications/cancelled" and isinstance(meta, dict):
            target = params.get("requestId")
            worker = self.requests.get(target) if type(target) in (str, int) else None
            lease_id = meta.get(LEASE_KEY)
            owner = meta.get("threadId")
            if (worker is not None and (lease_id is None or lease_id == worker.lease_id)
                    and (owner is None or owner == worker.owner)):
                # With no lease metadata, cancellation is scoped by the transport request ID.
                worker.inbox.put(frame)
            return
        if type(request_id) not in (str, int):
            return
        if request_id in self.requests:
            self.fail(None, -32600, "Request ID is already active.")
            return
        if meta is None or not isinstance(meta, dict):
            self.fail(request_id, -32602, "Invalid parameters.")
            return
        version = meta.get(PREFIX + "protocolVersion")
        if version != VERSION and not (method == "server/discover" and version is None):
            self.fail(request_id, -32022, "Unsupported protocol version.",
                      data={"requested": version, "supported": [VERSION]})
        elif method == "ping":
            self.reply(request_id)
        elif method == "server/discover":
            self.discover(request_id, meta)
        elif self.discovery is None:
            self.fail(request_id, -32600, "Discover the DataLens server before making requests.")
        elif method == "tools/list":
            self.reply(request_id, {**CACHE, "tools": self.tools})
        elif isinstance(method, str) and method in EMPTY_LISTS:
            self.reply(request_id, {EMPTY_LISTS[method]: []})
        elif method == "codex/connection/open" or method == "codex/connection/release":
            lease_id = params.get("leaseId")
            if not self.shared:
                self.fail(request_id, -32601, "Connection leases were not negotiated.")
            elif not isinstance(lease_id, str) or not lease_id:
                self.fail(request_id, -32602, "Missing connection lease ID.")
            else:
                if method == "codex/connection/open":
                    self.leases.setdefault(lease_id, None)
                else:
                    worker = self.leases.pop(lease_id, None)
                    if worker is not None:
                        worker.close()
                self.reply(request_id)
        elif method == "tools/call":
            self.call(request_id, params, meta)
        else:
            self.fail(request_id, -32601, "Method not found.")

    def run(self, frames):
        try:
            for frame in frames:
                with self.lock:
                    self.handle(frame)
                    if not self.output_open:
                        break
        finally:
            with self.lock:
                workers = list(self.workers)
                for worker in workers:
                    worker.close()
            for worker in workers:
                worker.thread.join()


def _decode(line):
    try:
        return json.loads(line)
    except ValueError:
        return None


def serve():
    first = sys.stdin.readline()
    if not first:
        return
    frame = _decode(first)
    if isinstance(frame, dict) and frame.get("method") == "server/discover":
        command = [sys.executable, "-P", "-m", "datalens_dev_mcp.server"]
        _Connection(command).run(chain((frame,), map(_decode, sys.stdin)))
    else:
        from datalens_dev_mcp.server import serve_stdio

        serve_stdio(chain((first,), sys.stdin))
