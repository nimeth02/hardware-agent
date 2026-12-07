# agents/implementation_agent/timing_rule.py — the slow steps of a design that
# missed its clock period, written as a note for the RTL worker. Made by code
# from Vivado's own numbers (implementation_runner.parse_slow_paths), not by
# the analyst LLM.
#
# Run 7f20d7b7 (2026-12-03 13:23, CFO estimator): the layout step reported
# WNS -9.118 ns. The analyst saw only that number and wrote "likely involving
# the correlation, accumulation, or atan2/CFO calculation logic". The slowest
# step was acc_i -> ang_x (18.953 ns, 24 logic levels); the RTL worker
# rewrote the correlation sums instead, which were only 1.8 ns over, and broke
# them. The note below names every slow step by its two registers.
#
# The text travels as "fixed_rule" in the analysis, so blame.downstream_note
# hands it to the RTL worker word for word.

from __future__ import annotations

import math

USABLE_PART_OF_A_TICK = 0.75      # logic that fills more than this of the period leaves no room for wiring delay
ONLY_JUST = 0.15                  # a step over by less than this part of the period is a near miss, not a design fault


def ticks_needed(delay_ns: float, period_ns: float) -> int:
    """How many clock ticks a step of `delay_ns` has to be spread over."""
    return max(2, math.ceil(delay_ns / (USABLE_PART_OF_A_TICK * period_ns)))


def step_line(n: int, step: dict, period_ns: float) -> str:
    """One line of the note. The slowest step (n = 1) always says how far to
    spread it. A later step that misses the period only just (less than
    ONLY_JUST of it) is named but not ordered to be split: run 7f20d7b7 had
    `phase` -> `ang_y` over by 0.009 ns next to a step over by 9.118 ns, and
    such a step usually clears once the big ones are split."""
    bits = step.get("bits") or 0
    head = (f"  {n}. from register `{step['from']}` to register `{step['to']}`: {step['delay_ns']:.3f} ns in one clock "
            f"tick ({step['logic_levels']} logic levels), {step['over_by_ns']:.3f} ns too long, {bits} bit"
            f"{'' if bits == 1 else 's'} fail.")
    if n > 1 and step["over_by_ns"] < ONLY_JUST * period_ns:
        return head + " Only just too long: split the steps above first; split this one too only if it is still listed after that."
    return head + f" Spread it over at least {ticks_needed(step['delay_ns'], period_ns)} ticks."


def slow_step_lines(metrics: dict | None) -> list[str]:
    """One plain line per slow step for the analysis' "failures" (the run report
    shows them to the person): [] when timing is met or no step is named."""
    m = metrics or {}
    wns, period = m.get("wns_ns"), m.get("clock_period_ns")
    if wns is None or wns >= 0 or not period:
        return []
    return [f"Slow step: {s['from']} -> {s['to']}: {s['delay_ns']:.3f} ns in one clock tick (limit {period:.3f} ns), "
            f"{s['over_by_ns']:.3f} ns too long" for s in m.get("slow_steps") or []]


def timing_rule(metrics: dict | None) -> str | None:
    """The note, or None when timing is met or the report names no slow step."""
    m = metrics or {}
    steps, wns, period = m.get("slow_steps") or [], m.get("wns_ns"), m.get("clock_period_ns")
    if not steps or wns is None or wns >= 0 or not period:
        return None
    total = m.get("slow_steps_total") or len(steps)
    more = f" (the {len(steps)} slowest of {total} are listed)" if total > len(steps) else ""
    lines = [step_line(n, step, period) for n, step in enumerate(steps, start=1)]
    return "\n".join([
        f"TIMING, read from Vivado's own report by code (not a guess). The clock period is {period:.3f} ns: everything "
        f"between two registers must finish inside one period. {total} step{'' if total == 1 else 's'} take longer{more}:",
        *lines,
        "Names are the RTL's own signal names (Vivado's `_reg` and bit numbers removed). A name ending in 0 or __0 "
        "(`sc_prod0`) is a piece of the multiplier that feeds the register of that name; `phase`, `work_cnt`, `in_cnt` "
        "as a START mean the condition that selects the step, so shorten what that step computes.",
        "How to fix it: for each line, find the statement(s) that compute the END register from the START register. Too "
        "many operations are chained there in one clock tick: a multiply, a wide add or subtract, a comparison of wide "
        "numbers, a shift by a variable amount, a read of a stored value. Give each operation its own tick: store its "
        "result in a register of its own (with a reset value) and use that register on the next tick. Then move every "
        "later step that waits for the value (work_cnt comparisons, WORK_TICKS, valid flags) by the ticks you added.",
        "Change NOTHING else: every register not named above is fast enough, and rewriting it only adds mistakes. If "
        "both registers of a line belong to a block the rule files mark \"copy unchanged\", leave that block alone and "
        "say so in \"notes\".",
    ])
