# agents/orchestrator_agent/project_writer.py — assemble a project folder
# (projects/<requirement id>/: spec.json, src/, tb/, the two test-vector
# CSVs, the MATLAB script that made them) from the agents' results, through
# the file-server MCP. This is the layout the simulation and implementation
# agents read.

from __future__ import annotations

import json
from datetime import datetime

from agents.utils.mcp_utils import mcp_read_file, mcp_write_files
from services.config import REPO_ROOT

CSV_KEYS = ("input_csv", "output_csv")
# written by the golden model of a closed-loop design (CLOSED-LOOP TRACE rule):
# its mu / e / v / acc per output beat, shown next to the chip's registers
# when the simulation fails (simulation_agent.inside_values)
LOOP_TRACE_CSV = "loop_trace.csv"
# the golden-model script the test-vector worker wrote in its run folder
# (test_vector_generator_agent.state.SCRIPT_NAME); copied next to the CSVs
# so the owner can see how the expected values were produced (2026-11-10)
MATLAB_SCRIPT = "gen_test_vectors.m"


def write_project(requirement_id: str, spec: dict, rtl: dict, testbench: dict,
                  test_vectors: dict | None = None) -> dict:
    """Returns {"status", "project_dir", "files"}. test_vectors is the whole
    test-vector agent result; its CSVs are copied in when it is COMPLETE."""
    name = requirement_id
    files = {
        f"projects/{name}/spec.json": json.dumps(spec, indent=2),
        f"projects/{name}/src/{rtl['entity_name']}.vhd": rtl["code"],
        f"projects/{name}/tb/{testbench['entity_name']}.vhd": testbench["code"],
    }
    files.update(_previous_versions(name, files))
    vectors = test_vectors or {}
    if vectors.get("status") == "COMPLETE":
        for key in CSV_KEYS:
            csv_name = (vectors.get("result") or {}).get(key)
            content = mcp_read_file(vectors["run_dir"], csv_name) if csv_name else None
            if content is not None:
                files[f"projects/{name}/{csv_name}"] = content
        for extra in (LOOP_TRACE_CSV, MATLAB_SCRIPT):
            content = mcp_read_file(vectors["run_dir"], extra)
            if content is not None:
                files[f"projects/{name}/{extra}"] = content
    mcp_write_files(str(REPO_ROOT), files)
    return {"status": "COMPLETE", "project_dir": str(REPO_ROOT / "projects" / name), "files": list(files)}


def _previous_versions(name: str, files: dict[str, str]) -> dict[str, str]:
    """A fix round rewrites src/<entity>.vhd and tb/<entity>_tb.vhd in place,
    so the version that crashed the simulation was unreadable afterwards
    (run 17:04 on 2026-10-29). Copy a differing old version to
    projects/<name>/history/<src|tb>_<file>_<HHMMSS>.vhd first. history/ is
    outside src/ and tb/, so nothing compiles or uploads it."""
    stamp = datetime.now().strftime("%H%M%S")
    kept: dict[str, str] = {}
    for rel, new in files.items():
        if not rel.endswith(".vhd"):
            continue
        old = mcp_read_file(str(REPO_ROOT), rel)
        if old is not None and old != new:
            kind, fname = rel.split("/")[-2], rel.split("/")[-1]
            kept[f"projects/{name}/history/{kind}_{fname[:-4]}_{stamp}.vhd"] = old
    return kept
