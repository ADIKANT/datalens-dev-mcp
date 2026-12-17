from __future__ import annotations

import argparse
import json
import sys
from io import TextIOWrapper

from datalens_dev_mcp import __version__
from datalens_dev_mcp.api.discovery import InstallationCapabilities
from datalens_dev_mcp.config import DataLensConfig
from datalens_dev_mcp.server import serve_stdio


def _check_compatibility(methods: list[str]) -> int:
    """Check Swagger only. Do not create an authenticated runtime or emit provider data."""
    try:
        caps = InstallationCapabilities(DataLensConfig.from_env())
    except (OSError, ValueError):
        print(json.dumps({"version": __version__, "error": "invalid_configuration"}))
        return 2
    reviewed = caps.packaged.catalog()["operations"]
    if any(name not in reviewed for name in methods):
        print(json.dumps({"version": __version__, "error": "unknown_catalog_method"}))
        return 2
    caps.refresh(force=True)
    rows = []
    for method in dict.fromkeys(methods):
        row = {"method": method, "availability": caps.state(method)}
        row.update(caps.comparison(method))
        rows.append(row)
    print(json.dumps({"version": __version__, **caps.compatibility_summary(), "operations": rows}, indent=2))
    return 0 if all(row["availability"] == "available" for row in rows) else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="datalens-dev-mcp")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subcommands = parser.add_subparsers(dest="command")
    subcommands.add_parser("stdio", help="Run the MCP stdio server.")
    check = subcommands.add_parser("check-compatibility", help="Compare Swagger without authentication or RPC calls.")
    check.add_argument("methods", nargs="*", default=["getWorkbooksList"], help="Reviewed methods to check.")
    args = parser.parse_args(argv)
    if args.command == "check-compatibility":
        return _check_compatibility(args.methods)
    if args.command in (None, "stdio"):
        # MCP JSON-RPC uses UTF-8 even when redirected Windows pipes inherit a legacy code page.
        for stream in (sys.stdin, sys.stdout):
            if isinstance(stream, TextIOWrapper):
                stream.reconfigure(encoding="utf-8")
        serve_stdio()
        return 0
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
