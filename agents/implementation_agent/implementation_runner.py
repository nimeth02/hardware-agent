# agents/implementation_agent/implementation_runner.py — deterministic tools:
# run the synth -> route TCL through the Vivado MCP server (run_vivado_batch)
# and parse the reports it leaves in impl_out/ (read via the file-server
# MCP). No LLM involved.

from __future__ import annotations

import re

from langchain_mcp_adapters.tools import load_mcp_tools

from agents.implementation_agent.state import BATCH_TIMEOUT_S
from agents.utils.mcp_utils import mcp_read_files, run_sync, tool_json
from services.mcp_client import get_mcp_client

REPORTS_DIR = "impl_out"
_NUM = r"(-?\d+(?:\.\d+)?)"


async def _arun_batch(project: dict, scripts: dict) -> dict:
    client = get_mcp_client()
    async with client.session("vivado") as session:
        run_vivado_batch = {t.name: t for t in await load_mcp_tools(session)}["run_vivado_batch"]
        return tool_json(await run_vivado_batch.ainvoke(
            {"tcl_file": scripts["tcl"], "project_dir": project["dir"], "timeout": BATCH_TIMEOUT_S}))


def run_batch(project: dict, scripts: dict) -> dict:
    """run_vivado_batch result: {status, journal, log_excerpt, reports_dir, error_class}."""
    return run_sync(_arun_batch(project, scripts))


# ── report parsing ────────────────────────────────────────────────────────

def parse_timing_summary(text: str) -> dict:
    """WNS/TNS/WHS and failing endpoints from report_timing_summary."""
    out: dict = {"wns_ns": None, "tns_ns": None, "whs_ns": None, "failing_endpoints": None}
    m = re.search(r"Design Timing Summary.*?WNS\(ns\)\s+TNS\(ns\).*?\n\s*-+.*?\n\s*" + r"\s+".join([_NUM] * 4), text, re.S)
    if m:
        out["wns_ns"], out["tns_ns"] = float(m.group(1)), float(m.group(2))
        out["failing_endpoints"] = int(float(m.group(3)))
        # columns: WNS TNS TNS-failing-endpoints TNS-total-endpoints WHS ...
        m2 = re.search(r"WNS\(ns\)\s+TNS\(ns\).*?\n\s*-+.*?\n\s*" + r"\s+".join([_NUM] * 5), text, re.S)
        if m2:
            out["whs_ns"] = float(m2.group(5))
    elif re.search(r"There are no user specified timing constraints", text):
        out["unconstrained"] = True
    return out


def parse_utilization(text: str) -> dict:
    """Used / % from the report_utilization tables (7-series row names)."""
    def row(name: str) -> tuple[float | None, float | None]:
        # Util% is printed as "<0.01" for tiny designs -- accept the "<".
        m = re.search(rf"^\|\s*{name}[^|]*\|\s*{_NUM}\s*\|[^|]*\|\s*{_NUM}\s*\|\s*<?\s*{_NUM}\s*\|", text, re.M)
        return (float(m.group(1)), float(m.group(3))) if m else (None, None)

    lut, lut_pct = row(r"Slice LUTs\*?")
    ff, ff_pct = row(r"Slice Registers")
    bram, bram_pct = row(r"Block RAM Tile")
    dsp, dsp_pct = row(r"DSPs")
    return {
        "lut_used": lut, "lut_pct": lut_pct, "ff_used": ff, "ff_pct": ff_pct,
        "bram_used": bram, "bram_pct": bram_pct, "dsp_used": dsp, "dsp_pct": dsp_pct,
    }


# ── the slow steps (impl_out/slow_paths.rpt, written by script_writer.SLOW_PATHS_TCL) ──

SLOW_PATHS_NAME = "slow_paths.rpt"
MAX_SLOW_STEPS = 8          # most steps listed in the note; the rest are counted
_BIT_RE = re.compile(r"\[\d+\]")
# what Vivado adds to a register's name: copies it made itself, numbered pieces
_VIVADO_ENDING_RE = re.compile(r"(?:_lopt_replica|_replica|_rep)(?:__\d+)?$|__\d+$")


def register_of(pin: str) -> str:
    """The RTL name behind a Vivado pin: 'acc_i_reg[12]/C' -> 'acc_i',
    'cfo_r_reg[15]_lopt_replica/D' -> 'cfo_r', 'FSM_onehot_phase_reg[2]/C'
    -> 'phase', 'u1/sum_reg__0/P[3]' -> 'u1/sum'. A port ('s_axis_tdata[3]')
    keeps its name without the bit number."""
    cell = pin.rsplit("/", 1)[0] if "/" in pin else pin
    path, _, name = cell.rpartition("/")
    name = _BIT_RE.sub("", name)
    for _ in range(3):                                  # a replica of a numbered piece: both endings
        name = _VIVADO_ENDING_RE.sub("", name)
    name = name.removesuffix("_reg").removeprefix("FSM_onehot_").removeprefix("FSM_sequential_")
    return f"{path}/{name}" if path else name


def parse_slow_paths(text: str) -> dict:
    """{"slow_steps": [...], "slow_steps_total": n, "clock_period_ns": p} from
    slow_paths.rpt, {} when no path misses the clock period.

    The file has one line per failing end point (one bit of a register). They
    are grouped into steps: all bits that go from the same register to the
    same register. One step is {"from", "to", "delay_ns", "over_by_ns",
    "logic_levels", "bits"} with the numbers of its slowest bit; the steps
    are sorted slowest first and cut at MAX_SLOW_STEPS."""
    steps: dict[tuple[str, str], dict] = {}
    period, worst = None, 0.0
    for line in text.splitlines():
        parts = [p.strip() for p in line.split("|")]
        if line.lstrip().startswith("#") or len(parts) < 6:
            continue
        try:
            slack, levels, delay, requirement = float(parts[0]), int(float(parts[3])), float(parts[4]), float(parts[5])
        except ValueError:
            continue
        key = (register_of(parts[1]), register_of(parts[2]))
        step = steps.get(key)
        if step is None or slack < -step["over_by_ns"]:
            steps[key] = {"from": key[0], "to": key[1], "delay_ns": round(delay, 3), "over_by_ns": round(-slack, 3),
                          "logic_levels": levels, "bits": (step or {}).get("bits", 0)}
            if period is None or slack < worst:
                worst, period = slack, requirement
        steps[key]["bits"] += 1
    if not steps:
        return {}
    ordered = sorted(steps.values(), key=lambda s: -s["over_by_ns"])
    return {"slow_steps": ordered[:MAX_SLOW_STEPS], "slow_steps_total": len(ordered), "clock_period_ns": period}


def metrics_from_reports(reports: dict[str, str]) -> dict:
    """{report name: text} -> metrics; {} when there are no reports."""
    metrics: dict = {}
    if "timing_summary.rpt" in reports:
        metrics.update(parse_timing_summary(reports["timing_summary.rpt"]))
    if "utilization.rpt" in reports:
        metrics.update(parse_utilization(reports["utilization.rpt"]))
    if SLOW_PATHS_NAME in reports:
        metrics.update(parse_slow_paths(reports[SLOW_PATHS_NAME]))
    if reports:
        metrics["reports"] = sorted(reports)
    return metrics


def collect_metrics(project: dict) -> dict:
    """Read impl_out/*.rpt through the file-server MCP and parse them."""
    return metrics_from_reports(mcp_read_files(project["dir"], REPORTS_DIR, ".rpt"))
