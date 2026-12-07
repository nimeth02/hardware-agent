# agents/implementation_agent/script_writer.py — tool: the clock constraint
# (XDC, from the spec) and the non-project synth -> route TCL, written into
# the project through the file-server MCP. Deterministic, no LLM.

from __future__ import annotations

from agents.implementation_agent.state import DEFAULT_CLOCK_MHZ
from agents.utils.mcp_utils import mcp_write_files

TCL_FILE = "scripts/synth_impl.tcl"

# The slow steps, written by Vivado itself after routing: one line per end
# point that misses the clock period, with its slowest path (start pin, end
# pin, logic levels, delay). report_timing_summary prints ONE path only, so
# the analyst could say "too slow" but not where, and the RTL worker rewrote
# the wrong part (run 7f20d7b7, 2026-12-03: 224 failing end points in 4 steps,
# the note named none). implementation_runner.parse_slow_paths reads the file;
# timing_rule.py turns it into the note. A design that meets timing gets the
# header line only. Wrapped in catch: this extra report must never fail a run.
SLOW_PATHS_REPORT = "impl_out/slow_paths.rpt"
SLOW_PATHS_TCL = (
    "if {[catch {\n"
    f"  set fh [open {SLOW_PATHS_REPORT} w]\n"
    "  puts $fh \"# slack_ns | start_pin | end_pin | logic_levels | data_path_delay_ns | requirement_ns\"\n"
    "  foreach p [get_timing_paths -setup -max_paths 2000 -nworst 1 -slack_lesser_than 0] {\n"
    "    puts $fh \"[get_property SLACK $p] | [get_property STARTPOINT_PIN $p] | [get_property ENDPOINT_PIN $p] | "
    "[get_property LOGIC_LEVELS $p] | [get_property DATAPATH_DELAY $p] | [get_property REQUIREMENT $p]\"\n"
    "  }\n"
    "  close $fh\n"
    "} err]} { puts \"slow_paths report skipped: $err\" }\n"
)


def make_xdc(spec: dict | None) -> str:
    """One create_clock from the spec; a comment only when there is no clock."""
    clock = (spec or {}).get("clock") or {}
    if not clock.get("required") or not clock.get("name"):
        return "# no clock in spec -- timing not constrained\n"
    mhz = clock.get("frequency_mhz") or DEFAULT_CLOCK_MHZ
    period = 1000.0 / float(mhz)
    return (
        f"# {mhz} MHz clock ({'from spec' if clock.get('frequency_mhz') else 'default'})\n"
        f"create_clock -period {period:.3f} -name {clock['name']} [get_ports {clock['name']}]\n"
    )


def make_tcl(entity: str, src_files: list[str], xdc_file: str, part: str) -> str:
    # Non-project batch flow. Only write_* / file mkdir are used -- the MCP
    # server rejects any TCL containing file delete/rename or exec rm.
    reads = "".join(f"read_vhdl {{{f}}}\n" for f in src_files)
    return (
        f"{reads}"
        f"read_xdc {{{xdc_file}}}\n"
        f"synth_design -top {entity} -part {part}\n"
        "opt_design\n"
        "place_design\n"
        "route_design\n"
        "file mkdir impl_out\n"
        "report_utilization -file impl_out/utilization.rpt\n"
        "report_timing_summary -file impl_out/timing_summary.rpt\n"
        f"{SLOW_PATHS_TCL}"
        "write_checkpoint -force impl_out/post_route.dcp\n"
    )


def plan_scripts(project: dict, part: str) -> dict:
    """What to write, without writing it: {files: {rel path: content},
    xdc, tcl, constraints, part, generated_xdc}. An XDC already in the
    project is used as-is and never overwritten."""
    xdc_file = project.get("xdc_file")
    generated = xdc_file is None
    files: dict[str, str] = {}
    constraints = None
    if generated:
        xdc_file = f"constraints/{project['top_entity']}.xdc"
        constraints = make_xdc(project.get("spec"))
        files[xdc_file] = constraints
    files[TCL_FILE] = make_tcl(project["top_entity"], project["src_files"], xdc_file, part)
    return {"files": files, "xdc": xdc_file, "tcl": TCL_FILE, "constraints": constraints,
            "part": part, "generated_xdc": generated}


def write_scripts(project: dict, part: str) -> dict:
    plan = plan_scripts(project, part)
    mcp_write_files(project["dir"], plan.pop("files"))
    return plan
