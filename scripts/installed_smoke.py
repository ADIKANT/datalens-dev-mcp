"""Offline installed-wheel check; deliberately does not claim live acceptance."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

PROBE = r"""
import importlib.metadata
import json
import os
import shutil
import tempfile
from pathlib import Path
import datalens_dev_mcp
from datalens_dev_mcp.provenance import build_provenance
from datalens_dev_mcp.runtime_identity import runtime_identity
from datalens_dev_mcp.server import dl_server_info, list_tools
from datalens_dev_mcp.api.sdk_adapter import SdkAdapter
SdkAdapter()  # Admit the installed SDK against the adapter's actual pin; no HTTP.
location = Path(datalens_dev_mcp.__file__).resolve()
assert "site-packages" in location.parts, str(location)
tools = list_tools()
names = [tool["name"] for tool in tools]
assert names and len(names) == len(set(names)), names
assert not any(name.startswith("dl_task_") or "execute" in name or "prompt" in name for name in names)
assert "dl_rpc_expert" not in names
assert importlib.metadata.version("datalens-dev-mcp") == datalens_dev_mcp.__version__
info = dl_server_info()
assert info['runtime']['import_kind'] == 'site-packages'
assert info['active_version_matches_installed'] is True
assert info['active_sdk_matches_installed'] is True
assert info['capability_revision']
assert len(info['build']['package_content_sha256']) == 64
assert info['build']['commit_status'] == 'clean'
assert info['skills_match_build'] is True
assert info['skills_version'] == info['version']
assert info['build']['source_commit']
assert info['build']['sdk_pin'] == info['runtime']['sdk_version']
source = Path(os.environ["DATALENS_PLUGIN_ROOT"])
expected = build_provenance(source)
active = runtime_identity()
for field in ("skills_sha256", "package_content_sha256", "assets_sha256", "schema_sha256"):
    assert info["build"][field] == active["build"][field] == expected[field], field
assert active["observed_skills_sha256"] == expected["skills_sha256"]
with tempfile.TemporaryDirectory() as scratch:
    replica = Path(scratch)
    (replica / ".codex-plugin").mkdir()
    shutil.copyfile(source / ".codex-plugin/plugin.json", replica / ".codex-plugin/plugin.json")
    shutil.copytree(source / "skills", replica / "skills")
    os.environ["DATALENS_PLUGIN_ROOT"] = str(replica)
    assert dl_server_info()["skills_match_build"] is True
    path = next((replica / "skills").glob("*/SKILL.md"))
    data = path.read_bytes()
    path.write_bytes(bytes([data[0] ^ 1]) + data[1:])
    assert dl_server_info()["skills_match_build"] is False
    path.write_bytes(data)
    assert dl_server_info()["skills_match_build"] is True
print(json.dumps({"version": datalens_dev_mcp.__version__, "tools": names, 'active': info}))
"""


def main() -> None:
    env = {key: value for key, value in os.environ.items()
           if not key.startswith("DATALENS_") and key not in {"PYTHONPATH", "CODEX_PLUGIN_ROOT", "YC_IAM_TOKEN"}}
    env["DATALENS_PLUGIN_ROOT"] = str(Path(__file__).resolve().parents[1])
    with tempfile.TemporaryDirectory(prefix="datalens-installed-") as directory:
        env["XDG_CONFIG_HOME"] = str(Path(directory) / "config")
        env["XDG_STATE_HOME"] = str(Path(directory) / "state")
        probe = subprocess.run([sys.executable, "-I", "-c", PROBE], cwd=directory, env=env,
                               check=True, capture_output=True, text=True, timeout=20)
        installed = json.loads(probe.stdout)
        root = Path(__file__).resolve().parents[1]
        manifest = json.loads((root / ".codex-plugin/plugin.json").read_text())
        assert manifest["version"] == installed["version"]
        assert manifest["name"] == "datalens-dev-mcp"
        skill_root = root / manifest["skills"]
        assert list(skill_root.glob("*/SKILL.md")), "plugin has no skills"
        from datalens_dev_mcp.provenance import content_digest
        assert content_digest(skill_root) == installed["active"]["build"]["skills_sha256"]
        server_map = json.loads((root / manifest["mcpServers"]).read_text())
        assert server_map == {"mcpServers": {"datalens": {"command": "datalens-dev-mcp", "args": ["stdio"]}}}
        requests = [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "installed-smoke", "version": "1"},
                },
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {"name": "dl_server_info", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
             "params": {"name": "dl_dataset_preview", "arguments": {"dataset_id": "synthetic",
                                                                       "columns": [{"guid": "bad-shape"}]}}},
        ]
        result = subprocess.run(
            [sys.executable, "-I", "-m", "datalens_dev_mcp.cli", "stdio"],
            input="".join(json.dumps(request) + "\n" for request in requests),
            text=True,
            capture_output=True,
            cwd=directory,
            env=env,
            timeout=20,
            check=True,
        )
        replies = [json.loads(line) for line in result.stdout.splitlines()]
        assert [reply["id"] for reply in replies] == [1, 2, 3, 4], replies
        assert {tool["name"] for tool in replies[1]["result"]["tools"]} == set(installed["tools"])
        info = replies[2]['result']['structuredContent']
        assert info['runtime']['import_kind'] == 'site-packages'
        assert info['skills_match_build'] is True
        assert info['active_version_matches_installed'] is True
        assert info['version'] == replies[0]['result']['serverInfo']['version'] == installed['version']
        assert info['runtime']['sdk_version'] == installed['active']['runtime']['sdk_version']
        assert info['build']['package_content_sha256'] == installed['active']['build']['package_content_sha256']
        invalid = replies[3]['result']
        assert invalid['isError'] and invalid['structuredContent']['status'] == 'input_error'
        assert invalid['structuredContent']['argument_path'] == 'columns.0'
        assert invalid['structuredContent']['expected'] == 'type="string"'

        server = server_map["mcpServers"]["datalens"]
        executable = Path(sys.executable).parent / (server["command"] + (".exe" if os.name == "nt" else ""))
        version_meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28"}
        extension = {"codex/connection-lease": {}}
        discover_meta = {**version_meta, "io.modelcontextprotocol/clientCapabilities": {"extensions": extension}}
        call_meta = {**version_meta, "codex/connectionLease": "smoke", "threadId": "installed-smoke"}
        modern = [
            ("server/discover", {"_meta": discover_meta}),
            ("tools/list", {"_meta": version_meta}),
            ("codex/connection/open", {"_meta": version_meta, "leaseId": "smoke"}),
            ("tools/call", {**requests[3]["params"], "_meta": call_meta}),
            ("codex/connection/release", {"_meta": version_meta, "leaseId": "smoke"}),
        ]
        result = subprocess.run(
            [str(executable), *server["args"]],
            input="".join(json.dumps({"jsonrpc": "2.0", "id": index, "method": method, "params": params}) + "\n"
                          for index, (method, params) in enumerate(modern)),
            text=True, capture_output=True, cwd=directory, env=env, timeout=25, check=True,
        )
        modern_replies = {reply["id"]: reply["result"] for reply in map(json.loads, result.stdout.splitlines())}
        assert modern_replies[0]["capabilities"]["extensions"] == extension
        assert modern_replies[1]["tools"] == replies[1]["result"]["tools"]
        assert modern_replies[2]["resultType"] == modern_replies[4]["resultType"] == "complete"
        modern_info = modern_replies[3]["structuredContent"]
        assert modern_info["runtime"]["import_kind"] == "site-packages"
        assert modern_info["skills_match_build"] is True
        assert modern_info["build"]["package_content_sha256"] == info["build"]["package_content_sha256"]
        print(json.dumps({'version': info['version'], 'sdk': info['runtime']['sdk_version'],
                          'import_kind': info['runtime']['import_kind'], 'tools': len(installed['tools']),
                          'package_content_sha256': info['build']['package_content_sha256'],
                          'skills_sha256': info['observed_skills_sha256'],
                          'invalid_input': 'rejected_before_provider'}))

        assert list(Path(directory).iterdir()) == [], "stdio wrote to the caller directory"
    print("Installed package import, legacy stdio and Codex lease smoke passed (offline only)")


if __name__ == "__main__":
    main()
