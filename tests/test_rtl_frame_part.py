"""The tested FRAME PART of skills/RTL/tables_and_phases.md: a design that
works in phases (receive a frame, work, send) copies it unchanged.
2026-12-02 CFO estimator run 9d43d11a: its own idle phase took the first
sample of every frame without storing it, and the 5th answer never came.
The rules file's own complete example is the reference design here (it
passed xsim in VHDL-93 and VHDL-2008, also with random pauses and stalls).
No Vivado."""

from __future__ import annotations

import pytest

from agents.rtl_agent.lint import rtl_linter
from agents.rtl_agent.lint.rtl_frame_part import RULES_FILE, frame_part_issues

SPEC = {"entity_name": "frame_block",
        "reset": {"name": "rst_n", "type": "synchronous", "active": "low"}}


def _example() -> str:
    """The complete example of the rules file, as the RTL worker sees it."""
    text = RULES_FILE.read_text(encoding="utf-8").split("## Complete small example", 1)[1]
    code = "\n".join(line[4:] for line in text.splitlines() if line.startswith("    ") or not line.strip())
    return code[code.index("library ieee;"):]


EXAMPLE = _example()


def _codes(code: str, spec: dict = SPEC) -> list[str]:
    return [i["code"] for i in frame_part_issues(spec, code)]


def test_the_rules_file_example_is_clean():
    assert frame_part_issues(SPEC, EXAMPLE) == []


def test_comments_spaces_and_letter_case_inside_the_part_do_not_matter():
    code = (EXAMPLE.replace("-- written only by p_frame", "")
                   .replace("take       <= s_axis_tvalid and s_tready_i;", "TAKE <= S_AXIS_TVALID  and s_tready_i;"))
    assert frame_part_issues(SPEC, code) == []


def test_an_extra_idle_phase_is_reported_with_its_line():
    """The CFO run's mistake: an idle phase of its own."""
    code = EXAMPLE.replace("type phase_t is (S_RECV, S_WORK, S_SEND);", "type phase_t is (S_IDLE, S_RECV, S_WORK, S_SEND);")
    issues = frame_part_issues(SPEC, code)
    assert [i["code"] for i in issues] == ["frame_part_changed"]
    line = next(n for n, l in enumerate(code.splitlines(), 1) if "S_IDLE" in l)
    assert issues[0]["detail"].startswith(f"line {line}: `type phase_t is (s_idle, s_recv, s_work, s_send);`")
    assert "type phase_t is (s_recv, s_work, s_send);" in issues[0]["detail"]


def test_a_changed_handshake_line_is_reported():
    code = EXAMPLE.replace("take       <= s_axis_tvalid and s_tready_i;", "take       <= s_axis_tvalid;")
    issues = frame_part_issues(SPEC, code)
    assert [i["code"] for i in issues] == ["frame_part_changed"]
    assert "take <= s_axis_tvalid and s_tready_i;" in issues[0]["detail"]


def test_a_line_added_inside_a_block_is_reported():
    code = EXAMPLE.replace("signal out_ready  : std_logic;", "signal out_ready  : std_logic;\n  signal busy : std_logic;", 1)
    issues = frame_part_issues(SPEC, code)
    assert [i["code"] for i in issues] == ["frame_part_changed"]
    assert "was added" in issues[0]["detail"]


def test_a_cut_block_is_reported():
    code = EXAMPLE.replace("  sent       <= m_tvalid_i and out_ready;\n", "", 1)
    assert code != EXAMPLE
    assert _codes(code) == ["frame_part_changed"]


def test_own_phases_without_the_part_are_reported_with_the_type_line():
    """The layout of the CFO run's RTL: own phase type, own handshake lines."""
    own = """library ieee;
use ieee.std_logic_1164.all;
entity est is
  port (clk, rst_n, s_axis_tvalid : in std_logic; s_axis_tready, m_axis_tvalid : out std_logic);
end entity est;
architecture rtl of est is
  type state_t is (S_IDLE, S_RECV, S_WORK, S_SEND);
  signal state : state_t;
begin
  s_axis_tready <= '1' when state = S_IDLE or state = S_RECV else '0';
  m_axis_tvalid <= '1' when state = S_SEND else '0';
end architecture rtl;
"""
    issues = frame_part_issues(SPEC, own)
    assert [i["code"] for i in issues] == ["frame_part_missing"]
    assert issues[0]["detail"].startswith("line 7: `type state_t`")


def test_one_missing_block_is_reported():
    start = EXAMPLE.index("-- ===== FRAME PART: control")
    end = EXAMPLE.index("-- ===== FRAME PART END =====", start)
    code = EXAMPLE[:start] + EXAMPLE[start:end].replace("FRAME PART: control", "my control") + EXAMPLE[end:]
    issues = frame_part_issues(SPEC, code)
    assert "frame_part_missing" in [i["code"] for i in issues]
    assert any("FRAME PART: control" in i["detail"] for i in issues)


def test_a_streaming_design_is_left_alone():
    streaming = """entity fir is
  port (clk, s_axis_tvalid : in std_logic; m_axis_tvalid : out std_logic);
end entity fir;
architecture rtl of fir is
  type taps_t is array (0 to 3) of integer;
  signal valid_pipe : std_logic_vector(3 downto 0);
begin
  m_axis_tvalid <= valid_pipe(3);
end architecture rtl;
"""
    assert frame_part_issues(SPEC, streaming) == []


def test_missing_tlast_wiring_is_reported():
    code = EXAMPLE.replace("  m_axis_tlast  <= m_tlast_i;\n", "", 1)
    assert code != EXAMPLE
    issues = frame_part_issues(SPEC, code)
    assert [i["code"] for i in issues] == ["frame_part_wiring"]
    assert "`m_axis_tlast <= m_tlast_i;`" in issues[0]["detail"]


def test_restart_button_wiring_follows_the_spec():
    high = {**SPEC, "reset": {"name": "rst", "active": "high"}}
    code = EXAMPLE.replace("reset_i       <= not rst_n;", "reset_i       <= rst;")
    assert frame_part_issues(high, code) == []
    issues = frame_part_issues(high, EXAMPLE)                 # `not rst_n` for an active-high `rst`
    assert [i["code"] for i in issues] == ["frame_part_wiring"]
    assert "`reset_i <= rst;`" in issues[0]["detail"]


def test_without_m_axis_tready_out_ready_is_one():
    no_port = EXAMPLE.replace("    m_axis_tready : in  std_logic;\n", "")
    assert no_port != EXAMPLE
    code = no_port.replace("out_ready     <= m_axis_tready;", "out_ready     <= '1';")
    assert frame_part_issues(SPEC, code) == []
    assert _codes(no_port) == ["frame_part_wiring"]


def test_lint_rtl_runs_the_check(monkeypatch):
    monkeypatch.setattr(rtl_linter, "_compile", lambda *a, **k: (None, []))
    code = EXAMPLE.replace("type phase_t is (S_RECV, S_WORK, S_SEND);", "type phase_t is (S_IDLE, S_RECV, S_WORK, S_SEND);")
    assert "frame_part_changed" in [i["code"] for i in rtl_linter.lint_rtl(SPEC, {"code": code})["issues"]]
    assert "frame_part_changed" not in [i["code"] for i in rtl_linter.lint_rtl(SPEC, {"code": EXAMPLE})["issues"]]


@pytest.mark.parametrize("block", ["declarations", "control"])
def test_the_rules_file_carries_both_blocks(block):
    from agents.rtl_agent.lint.rtl_frame_part import _template_from_rules
    assert len(_template_from_rules()[block]) >= 10
