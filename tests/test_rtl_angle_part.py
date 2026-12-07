"""The tested ANGLE PART of skills/RTL/angle_part.md: a design that works in
phases and needs atan2 copies it unchanged.
2026-12-02 CFO estimator runs: every RTL wrote its own angle steps (a wrong
table entry, steps turned the wrong way, no scale-up, so inputs of +-1 / +-2
gave wrong answers). The rules file's own complete example is the reference
design here (it passed xsim in VHDL-93 and VHDL-2008 on 4 random sets of 73
frames, also with random pauses and stalls).
2026-12-03 run 7f20d7b7: the first part did its whole preparation in one clock
tick (19 ns, limit 10 ns) and failed the layout step; the part now takes 39
short ticks and the example scales the angle in four. No Vivado."""

from __future__ import annotations

import re

import pytest

from agents.rtl_agent.lint import rtl_linter
from agents.rtl_agent.lint.rtl_angle_part import RULES_FILE, _template_from_rules, angle_part_issues
from agents.rtl_agent.lint.rtl_frame_part import frame_part_issues

SPEC = {"entity_name": "frame_phase",
        "reset": {"name": "rst_n", "type": "synchronous", "active": "low"},
        "behavior": ["Sum the 8 I and the 8 Q values.", "Compute theta = atan2(sum_q, sum_i)."]}


def _example() -> str:
    """The complete example of the rules file, as the RTL worker sees it."""
    text = RULES_FILE.read_text(encoding="utf-8").split("## Complete small example", 1)[1]
    code = "\n".join(line[4:] for line in text.splitlines() if line.startswith("    ") or not line.strip())
    return code[code.index("library ieee;"):]


EXAMPLE = _example()


def _codes(code: str, spec: dict = SPEC) -> list[str]:
    return [i["code"] for i in angle_part_issues(spec, code)]


def test_the_rules_file_example_is_clean_for_both_parts():
    assert angle_part_issues(SPEC, EXAMPLE) == []
    assert frame_part_issues(SPEC, EXAMPLE) == []


@pytest.mark.parametrize("block", ["declarations", "process"])
def test_the_rules_file_carries_both_blocks(block):
    assert len(_template_from_rules()[block]) >= 15


def test_fewer_angle_steps_are_reported_with_the_line():
    code = EXAMPLE.replace("constant ANG_STEPS   : integer := 30;", "constant ANG_STEPS   : integer := 24;")
    issues = angle_part_issues(SPEC, code)
    assert [i["code"] for i in issues] == ["angle_part_changed"]
    line = next(n for n, l in enumerate(code.splitlines(), 1) if "ANG_STEPS   : integer := 24" in l)
    assert issues[0]["detail"].startswith(f"line {line}: `constant ang_steps : integer := 24;`")
    assert "constant ang_steps : integer := 30;" in issues[0]["detail"]


def test_a_step_turned_the_wrong_way_is_reported():
    """The 15:53 run's mistake: x - y/2^k when y >= 0."""
    code = EXAMPLE.replace("ang_x <= ang_x + shift_right(ang_y, ang_step);",
                           "ang_x <= ang_x - shift_right(ang_y, ang_step);", 1)
    assert code != EXAMPLE
    assert _codes(code) == ["angle_part_changed"]


def test_a_dropped_scale_up_is_reported():
    start = EXAMPLE.index("        for j in 5 downto 0 loop")
    end = EXAMPLE.index("        end loop;", start) + len("        end loop;\n")
    code = EXAMPLE[:start] + EXAMPLE[end:]
    assert _codes(code) == ["angle_part_changed"]


def test_own_angle_steps_in_a_phased_design_are_reported_with_their_line():
    own = """library ieee;
use ieee.std_logic_1164.all;
entity est is
  port (clk, rst_n, s_axis_tvalid : in std_logic; s_axis_tready, m_axis_tvalid : out std_logic);
end entity est;
architecture rtl of est is
  type phase_t is (S_RECV, S_WORK, S_SEND);
  constant ATAN0 : integer := 16384;
begin
end architecture rtl;
"""
    issues = angle_part_issues(SPEC, own)
    assert [i["code"] for i in issues] == ["angle_part_missing"]
    assert issues[0]["detail"].startswith("line 8: `constant ATAN0 : integer := 16384;`")


def test_a_spec_without_atan2_does_not_ask_for_the_part():
    no_angle = {**SPEC, "behavior": ["Sum the 8 I and the 8 Q values."]}
    without_part = EXAMPLE.replace("ANGLE PART", "MY PART")
    assert angle_part_issues(no_angle, without_part) == []


def test_a_streaming_design_is_left_alone():
    streaming = """entity ph is
  port (clk, s_axis_tvalid : in std_logic; m_axis_tvalid : out std_logic);
end entity ph;
architecture rtl of ph is
  signal valid_pipe : std_logic_vector(3 downto 0);
  constant ATAN0 : integer := 16384;
begin
  m_axis_tvalid <= valid_pipe(3);
end architecture rtl;
"""
    assert angle_part_issues(SPEC, streaming) == []


def test_missing_start_wiring_is_reported():
    code = EXAMPLE.replace("ang_start <= '1' when phase = S_WORK and work_cnt = 0 else '0';", "", 1)
    issues = angle_part_issues(SPEC, code)
    assert [i["code"] for i in issues] == ["angle_part_wiring"]
    assert "`ang_start <= ...;`" in issues[0]["detail"]


def test_an_angle_never_read_is_reported():
    code = EXAMPLE.replace("sc_prod <= ang_out * to_signed(PHASE_K, PHASE_K_W);",
                           "sc_prod <= to_signed(0, ANG_OUT_W) * to_signed(PHASE_K, PHASE_K_W);")
    assert code != EXAMPLE
    issues = angle_part_issues(SPEC, code)
    assert [i["code"] for i in issues] == ["angle_part_wiring"]
    assert "a read of ang_out" in issues[0]["detail"]


def test_lint_rtl_runs_the_check(monkeypatch):
    monkeypatch.setattr(rtl_linter, "_compile", lambda *a, **k: (None, []))
    code = EXAMPLE.replace("constant ANG_STEPS   : integer := 30;", "constant ANG_STEPS   : integer := 24;")
    assert "angle_part_changed" in [i["code"] for i in rtl_linter.lint_rtl(SPEC, {"code": code})["issues"]]
    assert "angle_part_changed" not in [i["code"] for i in rtl_linter.lint_rtl(SPEC, {"code": EXAMPLE})["issues"]]


# --- 2026-12-03: every clock tick of the part must be short (run 7f20d7b7 failed timing) ---

OLD_ONE_TICK_PREPARATION = """      elsif ang_start = '1' then
        vx := resize(ang_in_x, ANG_W);
        vy := resize(ang_in_y, ANG_W);
"""


def _constant(code: str, name: str) -> int:
    return int(re.search(rf"constant {name}\s*:\s*integer\s*:=\s*(\d+)\s*;", code).group(1))


def _block_text(name: str) -> str:
    """One block of the rules file as the checker compares it: lower case, single spaces, no comments."""
    return "\n".join(_template_from_rules()[name])


def test_the_part_prepares_in_separate_ticks():
    """Take, turn, six scale-up ticks and a hand-over, then one tick per angle step."""
    process = _block_text("process")
    for step in ("ang_prep = 1 then", "for j in 5 downto 0 loop", "ang_prep = ang_prep_n-1 then", "ang_step < ang_steps then"):
        assert step in process, step
    assert "vx" not in process and "vy" not in process       # the one-tick preparation worked on variables
    assert "constant ang_ticks : integer := ang_prep_n + ang_steps;" in _block_text("declarations")


def test_the_older_one_tick_part_is_reported():
    """An RTL copied from a file of 2026-12-02 (the first CFO knowledge example) still has the 19 ns tick."""
    start = EXAMPLE.index("      elsif ang_start = '1' then")
    end = EXAMPLE.index("      elsif ang_prep = 1 then")
    code = EXAMPLE[:start] + OLD_ONE_TICK_PREPARATION + EXAMPLE[end:]
    assert _codes(code) == ["angle_part_changed"]


def test_the_sign_is_read_from_the_top_bit():
    """`ang_y >= 0` became a 44-bit comparison chain in the layout (2.3 ns of every angle step)."""
    process = _block_text("process")
    assert "if ang_y(ang_w-1) = '0' then" in process
    assert "ang_y >= 0" not in process and "ang_px < 0" not in process


def test_the_example_scales_in_four_ticks_and_fits_the_testbench_wait():
    """One job per tick, and WORK_TICKS + N_OUT stays under the testbench's 64-tick wait for s_axis_tready."""
    for tick in ("work_cnt = ANG_TICKS then", "work_cnt = ANG_TICKS + 1 then", "work_cnt = ANG_TICKS + 2 then",
                 "work_cnt = ANG_TICKS + 3 then"):
        assert EXAMPLE.count(tick) == 1, tick
    assert "constant WORK_TICKS : integer := ANG_TICKS + 4;" in EXAMPLE
    busy = _constant(EXAMPLE, "ANG_PREP_N") + _constant(EXAMPLE, "ANG_STEPS") + 4 + _constant(EXAMPLE, "N_OUT")
    assert busy == 44 and busy < 64


def test_missing_part_message_names_the_four_scaling_ticks():
    own = """entity e is end entity e;
architecture rtl of e is
  type phase_t is (S_RECV, S_WORK, S_SEND);
begin
end architecture rtl;
"""
    issues = angle_part_issues(SPEC, own)
    assert [i["code"] for i in issues] == ["angle_part_missing"]
    assert "WORK_TICKS = ANG_TICKS + 4" in issues[0]["detail"]
