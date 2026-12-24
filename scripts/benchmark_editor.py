"""Measure a fixed synthetic Editor task through the local public handlers, without network calls."""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import tempfile
from pathlib import Path
from statistics import median
from time import perf_counter

# One shared time step, a trend, a period card, grouped details and source status.
EXAMPLES = (
    ("period_series", "combo-time-series", "trend"),
    ("selector", "time-step-selector", "step"),
    ("kpi_sparkline", "kpi-mtd", "month"),
    ("editor_table", "detail-table", "details"),
    ("source_status", "source-status", "sources"),
)


def measure(root: Path, repeats: int) -> dict:
    from datalens_dev_mcp import __version__
    from datalens_dev_mcp.server import call_tool

    def content(response):
        result = response["structuredContent"]
        if response.get("isError") or not result.get("ok"):
            raise RuntimeError(result.get("code") or result.get("status") or "Editor task failed")
        return result

    project = {"project_root": str(root)}
    discovery = [call_tool("dl_authoring_defaults", project)]
    bindings = {}
    for family, template, ref in EXAMPLES:
        discovery.append(call_tool("dl_authoring_defaults", {**project, "family": family}))
        example = content(discovery[-1])["recipe_contract"]["templates"][template]
        bindings[ref] = {**example["bindings"], "client_ref": ref}
    bindings["step"]["consumers"] = ["trend"]
    size = sum(len(json.dumps(item, ensure_ascii=False, separators=(",", ":")).encode()) for item in discovery)
    samples = []
    for i in range(repeats + 1):
        refs = []
        start = perf_counter()
        for family, template, ref in EXAMPLES:
            # Different bindings and output paths on every run. Reuse only the shipped layout.
            data = dict(bindings[ref])
            if ref != "step":
                data["hint"] = f"Sample period {i}"
            reply = content(call_tool("dl_compile_recipe", {
                **project, "recipe_id": family, "bindings": data, "output_dir": str(root / str(i) / ref),
            }))
            details = reply["summary"]
            if details["template"] != template or details["network_calls"] or details["datalens_writes"]:
                raise RuntimeError(f"Unexpected compile result for {template}")
            refs.append(reply["draft_reference"])
        compiled = perf_counter()
        report = content(call_tool("dl_editor_validate", {"drafts": refs}))
        finished = perf_counter()
        if len(report["items"]) != len(EXAMPLES) or report["provider_writes"]:
            raise RuntimeError("Unexpected validation result")
        samples.append({"compile": compiled - start, "validate": finished - compiled, "total": finished - start})

    def times(aggregate):
        return {key: round(1000 * aggregate(row[key] for row in samples[1:]), 2) for key in samples[0]}

    return {
        "version": __version__, "python": platform.python_version(), "platform": sys.platform,
        "charts": len(EXAMPLES), "discovery_json_bytes": size, "warm_repeats": repeats,
        "first_ms": {k: round(1000 * v, 2) for k, v in samples[0].items()},
        "warm_median_ms": times(median), "warm_min_ms": times(min), "warm_max_ms": times(max),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=7, help="Measured batches after the first run")
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    for key in list(os.environ):
        if key.startswith("DATALENS_") or key in {"CODEX_PLUGIN_ROOT", "YC_IAM_TOKEN"}:
            del os.environ[key]
    with tempfile.TemporaryDirectory(prefix="editor-benchmark-") as tmp:
        root = Path(tmp)
        os.environ["XDG_CONFIG_HOME"] = str(root / "config")
        os.environ["XDG_STATE_HOME"] = str(root / "state")
        print(json.dumps(measure(root, args.repeats), indent=2))


if __name__ == "__main__":
    main()
