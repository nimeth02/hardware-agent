# agents/rtl_agent/lint/rtl_angle_part.py — a design that works in phases and
# needs atan2 (an angle) must use the tested ANGLE PART of
# skills/RTL/angle_part.md unchanged.
#
# 2026-12-02, CFO estimator runs 9d43d11a and 7a1630e2: every RTL wrote its own
# angle steps (CORDIC). One had a wrong table entry and turned the wrong way;
# none scaled the two sums up first, so on test vectors with inputs of +-1 and
# +-2 (sums of 15 to 28) the steps had no digits left and every answer was off
# (got 5 / 185 / -144, expected 0 / 160 / -160). The tested part scales both
# numbers up, then takes 30 steps; it passed xsim on 4 random sets of 73 frames
# (tiny and largest inputs, 0, +-pi, +-pi/2) in VHDL-93 and VHDL-2008.
#
# 2026-12-03, run 7f20d7b7: that first part took, turned and scaled the two
# numbers in ONE clock tick (19 ns of logic, limit 10 ns), so the layout step
# failed (WNS -9.118 ns) on an RTL whose simulation had passed, and the RTL
# worker could not fix it because the block is "copy unchanged". The part in
# the rules file now spreads the same maths over 39 short ticks (place and
# route at 10 ns on the xc7z020: no failing path). An RTL that still carries
# the older block is reported as angle_part_changed.
#
# The two blocks are read from the rules file itself, like the frame part.
#
# Reported:
#   angle_part_missing  the spec asks for atan2 in a design that works in
#                       phases, but the RTL has no angle part (or one block)
#   angle_part_changed  a line of a copied block differs from the rules file
#   angle_part_wiring   ANG_IN_W, ang_in_x, ang_in_y or ang_start is never set,
#                       or ang_out is never read

from __future__ import annotations

import json
import re
from functools import lru_cache

from agents.rtl_agent.lint.rtl_frame_part import (_ENUM_TYPE_RE, _blocks as _frame_blocks, _norm,
                                                  block_differences, marked_blocks)
from agents.rtl_agent.lint.rtl_widths import strip_comments
from services.config import REPO_ROOT

RULES_FILE = REPO_ROOT / "skills" / "RTL" / "angle_part.md"
RULES_NAME = "angle_part.md"
PART = "ANGLE PART"
BLOCKS = ("declarations", "process")

_ASKS_ANGLE_RE = re.compile(r"\batan2\b|\barctan|\batan\s*\(", re.IGNORECASE)
_OWN_ANGLE_RE = re.compile(r"atan|cordic", re.IGNORECASE)


@lru_cache(maxsize=1)
def _template_from_rules() -> dict[str, list[str]]:
    blocks = marked_blocks(RULES_FILE.read_text(encoding="utf-8"), PART, BLOCKS)
    return {name: [line for _, line in rows] for name, rows in blocks.items()}


def _asks_for_angle(spec: dict) -> bool:
    return _ASKS_ANGLE_RE.search(json.dumps(spec, ensure_ascii=False)) is not None


def _works_in_phases(code: str) -> bool:
    return bool(_frame_blocks(code)) or _ENUM_TYPE_RE.search(strip_comments(code)) is not None


def _wiring_issues(code: str, copied: dict[str, list[tuple[int, str]]]) -> list[dict]:
    inside = {n for rows in copied.values() for n, _ in rows}
    outside = [_norm(line) for n, line in enumerate(code.splitlines(), start=1) if n not in inside]
    missing: list[str] = []
    if not any(re.match(r"constant ang_in_w\s*:", ln) for ln in outside):
        missing.append("`constant ANG_IN_W : integer := <width of your two numbers>;` above block 1")
    for name, what in (("ang_in_x", "x of atan2(y, x)"), ("ang_in_y", "y of atan2(y, x)"),
                       ("ang_start", "'1' on the tick both numbers are final")):
        if not any(re.match(rf"{name}\s*<=", ln) for ln in outside):
            missing.append(f"`{name} <= ...;` ({what})")
    if not any(re.search(r"\bang_out\b", ln) for ln in outside):
        missing.append("a read of ang_out in p_math (on work_cnt = ANG_TICKS)")
    if not missing:
        return []
    return [{"code": "angle_part_wiring",
             "detail": f"the angle part is copied but not wired: missing {'; '.join(missing)}. See "
                       f"\"1. Where each piece goes\" in {RULES_NAME}."}]


def angle_part_issues(spec: dict, code: str, template: dict[str, list[str]] | None = None) -> list[dict]:
    """Findings for a phased design that needs atan2 and does not carry the
    tested angle part unchanged. [] for every other design."""
    template = template or _template_from_rules()
    if not all(template.get(b) for b in BLOCKS):
        return []                                       # rules file without the part: nothing to compare
    copied = marked_blocks(code, PART, BLOCKS)
    if not copied:
        if not _asks_for_angle(spec) or not _works_in_phases(code):
            return []
        plain = strip_comments(code).splitlines()
        own = next((n for n, line in enumerate(plain, start=1) if _OWN_ANGLE_RE.search(line)), None)
        where = f"line {own}: `{plain[own - 1].strip()}` is an angle step of your own. " if own else ""
        return [{"code": "angle_part_missing",
                 "detail": f"{where}The spec asks for atan2 (an angle) and this design works in phases. Such "
                           f"a design uses the tested ANGLE PART of {RULES_NAME}: copy its two blocks unchanged "
                           f"(marker lines included), delete your own angle steps, angle table and quadrant "
                           f"fix, set ANG_IN_W, ang_in_x, ang_in_y and ang_start, and read ang_out on "
                           f"`work_cnt = ANG_TICKS`, then scale it in four ticks, one job per tick "
                           f"(WORK_TICKS = ANG_TICKS + 4), as the example in {RULES_NAME} does."}]
    issues = block_differences(copied, template, PART, RULES_NAME, BLOCKS,
                               ("angle_part_missing", "angle_part_changed"),
                               "change your own lines (ANG_IN_W, the inputs, ang_start, the scaling in p_math), "
                               "never the angle part.")
    issues += _wiring_issues(code, copied)
    return issues
