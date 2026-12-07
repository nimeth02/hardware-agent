"""What the testbench agent sends the knowledge service before every write
(its state), the same as the RTL agent does. What is kept of the answer is
the RTL agent's own code (tests/test_rtl_knowledge.py). No network:
ask_knowledge is replaced."""

from __future__ import annotations

import json

from agents.testbench_agent import testbench_knowledge
from agents.testbench_agent.state import initial_state
from agents.testbench_agent.testbench_knowledge import (
    CUT_MARK, STATE_HEADING, compiler_line, knowledge_for, knowledge_request, request_line,
)
from services.knowledge_client import MAX_QUESTION_CHARS, KnowledgeServiceError

SPEC = {"entity_name": "counter4", "behavior": ["count up every clock; rst clears"]}
RTL = {"entity_name": "counter4", "code": "entity counter4 is\nend entity;", "notes": []}
TB = {"entity_name": "counter4_tb", "code": "entity counter4_tb is\nend entity;", "notes": []}
TB_ERROR = {"code": "compile_error",
            "detail": "testbench: ERROR: [VRFC 10-2989] 'v_count' is not declared [counter4_tb.vhd:40]"
                      "  >> line 40: v_count := 0;"}
DUT_ERROR = {"code": "compile_error", "detail": "DUT: ERROR: [VRFC 10-4982] syntax error near 'end' [counter4.vhd:14]"}
CHECK_ISSUE = {"code": "streaming_row_compare", "detail": "outputs compared with the current row"}   # the project's own check


def state_with(**changes) -> dict:
    return {**initial_state(SPEC, RTL), **changes}


def sent_state(request: str) -> dict:
    """The state inside the text sent (the JSON under the heading)."""
    return json.loads(request.split(STATE_HEADING + "\n", 1)[1])


# ── the first line: what is wanted ───────────────────────────────────────

def test_the_compiler_line_names_the_file_it_is_in():
    assert compiler_line([CHECK_ISSUE, TB_ERROR, DUT_ERROR]) == (
        "testbench", "ERROR: [VRFC 10-2989] 'v_count' is not declared [counter4_tb.vhd:40]")
    assert compiler_line([DUT_ERROR]) == ("RTL it tests", "ERROR: [VRFC 10-4982] syntax error near 'end' [counter4.vhd:14]")
    assert compiler_line([CHECK_ISSUE]) is None and compiler_line(None) is None


def test_the_first_line_says_what_the_testbench_agent_is_about_to_do():
    first_write = request_line(state_with())
    assert first_write.startswith("Write the VHDL-2008 testbench of entity 'counter4' that replays test_vectors_in.csv")
    compiler_fix = request_line(state_with(testbench=TB, lint={"compiler": "xvhdl", "issues": [TB_ERROR]}))
    assert compiler_fix == ("Fix this compiler error in the VHDL-2008 testbench of entity 'counter4': "
                            "ERROR: [VRFC 10-2989] 'v_count' is not declared [counter4_tb.vhd:40]")
    rtl_error = request_line(state_with(testbench=TB, lint={"compiler": "xvhdl", "issues": [DUT_ERROR]}))
    assert rtl_error.startswith("Fix this compiler error, given by the RTL it tests, in the VHDL-2008 testbench")
    check_fix = request_line(state_with(testbench=TB, lint={"compiler": "xvhdl", "issues": [CHECK_ISSUE]}))
    assert check_fix.startswith("Fix the 1 problem(s) the checks found in the VHDL-2008 testbench of entity 'counter4'")
    retry = request_line(state_with(attempt=2, attempt_history=[{"attempt": 1, "status": "COMPLETE",
                                                                 "downstream": [{"stage": "simulate"}]}]))
    assert retry.startswith("Write the VHDL-2008 testbench of entity 'counter4' again")


# ── the text sent: that line, then the state ─────────────────────────────

def test_the_testbench_state_is_sent_under_the_first_line():
    state = state_with(testbench=TB, lint={"compiler": "xvhdl", "issues": [TB_ERROR]}, iteration=3,
                       attempt=2, attempt_history=[{"attempt": 1, "status": "COMPLETE"}], previous_testbench=TB,
                       skills={"vhdl_2008_testbench_rules.md": "- label the DUT instance dut " * 500})
    request = knowledge_request(state)
    assert request.split("\n", 1)[0] == request_line(state)
    sent = sent_state(request)
    assert sent["spec"] == SPEC and sent["testbench"] == TB and sent["rtl"] == RTL and sent["previous_testbench"] == TB
    assert sent["lint"]["issues"] == [TB_ERROR]
    assert sent["attempt"] == 2 and sent["attempt_history"] == [{"attempt": 1, "status": "COMPLETE"}]
    assert sent["iteration"] == 3
    assert sent["skill_names"] == ["vhdl_2008_testbench_rules.md"]            # the rule files go by name
    assert "label the DUT instance" not in request                            # never their text


def test_the_first_testbench_write_sends_the_state_too():
    sent = sent_state(knowledge_request(state_with()))
    assert sent["spec"] == SPEC and sent["rtl"] == RTL and sent["testbench"] is None and sent["lint"] is None


def test_a_testbench_state_longer_than_the_service_takes_is_cut_at_the_end():
    long_tb = {**TB, "code": "x" * 5000}
    request = knowledge_request(state_with(testbench=TB, lint={"issues": [TB_ERROR]}, previous_testbench=long_tb),
                                limit=1500)
    assert len(request) == 1500 and request.endswith(CUT_MARK)
    assert '"spec"' in request and "VRFC 10-2989" in request                  # what matters most comes first
    assert len(knowledge_request(state_with(previous_testbench={**TB, "code": "x" * 2 * MAX_QUESTION_CHARS}))) \
        == MAX_QUESTION_CHARS                                                # by default: the service's own limit


# ── one look-up ──────────────────────────────────────────────────────────

def test_the_testbench_state_is_what_gets_asked(monkeypatch):
    seen = {}

    def fake_ask(question, timeout=None):
        seen.update(question=question, timeout=timeout)
        return {"errors_read": [{"number": "2.3", "title": "not declared", "text": "Cause and fix."}],
                "sections_read": [], "examples_read": [], "sufficient": True, "missing": ""}

    monkeypatch.setattr(testbench_knowledge, "ask_knowledge", fake_ask)
    state = state_with(testbench=TB, lint={"compiler": "xvhdl", "issues": [TB_ERROR]})
    record = knowledge_for(state)
    assert seen == {"question": knowledge_request(state), "timeout": testbench_knowledge.KNOWLEDGE_TIMEOUT_SECONDS}
    assert record["question"] == request_line(state) and record["sent_chars"] == len(seen["question"])
    assert record["error"] is None and record["seconds"] >= 0
    assert record["found"] == [{"kind": "known_error", "number": "2.3", "title": "not declared", "pages": None,
                                "text": "Cause and fix."}]


def test_a_service_that_is_down_gives_a_testbench_record_with_the_reason(monkeypatch):
    def down(question, timeout=None):
        raise KnowledgeServiceError("The knowledge service is not running at http://127.0.0.1:8001.")

    monkeypatch.setattr(testbench_knowledge, "ask_knowledge", down)
    state = state_with(testbench=TB, lint={"compiler": "xvhdl", "issues": [TB_ERROR]})
    record = knowledge_for(state)
    assert record["found"] == [] and "not running" in record["error"]
    assert record["question"] == request_line(state)
