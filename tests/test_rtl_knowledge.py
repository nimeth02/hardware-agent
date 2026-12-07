"""What the RTL agent sends the knowledge service before every write (its
state), and what it keeps of the answer. No network: ask_knowledge is replaced."""

from __future__ import annotations

import json

import pytest

from agents.rtl_agent import rtl_knowledge
from agents.rtl_agent.rtl_knowledge import (
    CUT_MARK, STATE_HEADING, compiler_message, found_entries, knowledge_for, knowledge_request, knowledge_text,
    request_line,
)
from agents.rtl_agent.state import initial_state
from services.knowledge_client import MAX_QUESTION_CHARS, KnowledgeServiceError

SPEC = {"entity_name": "counter4", "behavior": ["count up every clock; rst clears"]}
RTL = {"entity_name": "counter4", "code": "entity counter4 is\nend entity;", "notes": []}
SYNTAX_ERROR = [{"code": "compile_error", "detail": "ERROR: [VRFC 10-4982] syntax error near 'end' [design.vhd:14]"}]
WIDTH_ISSUE = [{"code": "multiplier_width", "detail": "prod_v is 22 bits"}]       # the project's own check


def state_with(**changes) -> dict:
    return {**initial_state(SPEC), **changes}


def sent_state(request: str) -> dict:
    """The state inside the text sent (the JSON under the heading)."""
    return json.loads(request.split(STATE_HEADING + "\n", 1)[1])


# ── the first line: what is wanted ───────────────────────────────────────

def test_the_compiler_line_is_taken_as_printed():
    issues = [
        *WIDTH_ISSUE,
        {"code": "compile_error",
         "detail": "ERROR: [VRFC 10-4982] syntax error near 'end' [design.vhd:14]  >> line 14: end if;"},
        {"code": "compile_error", "detail": "ERROR: [VRFC 10-91] q is not declared [design.vhd:20]"},
    ]
    assert compiler_message(issues) == "ERROR: [VRFC 10-4982] syntax error near 'end' [design.vhd:14]"


def test_label_and_linter_hint_are_left_out_of_the_compiler_line():
    issue = {"code": "elaboration_error",
             "detail": "xelab (the build step after xvhdl): ERROR: [VRFC 10-664] expression has 12 elements ; "
                       "expected 11 [design.vhd:42]  >> line 42: constant C : signed(10 downto 0) := x\"800\";"
                       "  [a 12-bit value is given to a 11-bit name on this line: a width mistake]"}
    assert compiler_message([issue]) == "ERROR: [VRFC 10-664] expression has 12 elements ; expected 11 [design.vhd:42]"


@pytest.mark.parametrize("issues", [
    None, [],
    [{"code": "name_mismatch", "detail": "Entity is 'wrong'"}],                           # no compiler issue
    [{"code": "compile_error", "detail": "3 follow-on error(s) hidden: they come from the error(s) above"}],
])
def test_issues_without_a_compiler_message_give_no_compiler_line(issues):
    assert compiler_message(issues) is None


def test_the_first_line_says_what_the_agent_is_about_to_do():
    first_write = request_line(state_with())
    assert first_write.startswith("Write the synthesizable VHDL-93 RTL of entity 'counter4'")
    compiler_fix = request_line(state_with(rtl=RTL, lint={"compiler": "xvhdl", "issues": SYNTAX_ERROR}))
    assert compiler_fix == ("Fix this compiler error in the VHDL-93 RTL of entity 'counter4': "
                            "ERROR: [VRFC 10-4982] syntax error near 'end' [design.vhd:14]")
    check_fix = request_line(state_with(rtl=RTL, lint={"compiler": "xvhdl", "issues": WIDTH_ISSUE}))
    assert check_fix.startswith("Fix the 1 problem(s) the checks found in the VHDL-93 RTL of entity 'counter4'")
    retry = request_line(state_with(attempt=2, attempt_history=[{"attempt": 1, "status": "NEEDS_REVIEW"}]))
    assert retry.startswith("Write the VHDL-93 RTL of entity 'counter4' again")


# ── the text sent: that line, then the state ─────────────────────────────

def test_the_state_is_sent_under_the_first_line():
    state = state_with(rtl=RTL, lint={"compiler": "xvhdl", "issues": SYNTAX_ERROR}, iteration=3,
                       attempt=2, attempt_history=[{"attempt": 1, "status": "NEEDS_REVIEW"}], previous_rtl=RTL,
                       skills={"vhdl_93_design_rules.md": "- use numeric_std " * 500})
    request = knowledge_request(state)
    assert request.split("\n", 1)[0] == request_line(state)
    sent = sent_state(request)
    assert sent["spec"] == SPEC and sent["rtl"] == RTL and sent["previous_rtl"] == RTL
    assert sent["lint"]["issues"] == SYNTAX_ERROR
    assert sent["attempt"] == 2 and sent["attempt_history"] == [{"attempt": 1, "status": "NEEDS_REVIEW"}]
    assert sent["iteration"] == 3
    assert sent["skill_names"] == ["vhdl_93_design_rules.md"]                 # the rule files go by name
    assert "use numeric_std" not in request                                   # never their text


def test_the_first_write_sends_the_state_too():
    sent = sent_state(knowledge_request(state_with()))
    assert sent["spec"] == SPEC and sent["rtl"] is None and sent["lint"] is None


def test_a_state_longer_than_the_service_takes_is_cut_at_the_end():
    long_rtl = {**RTL, "code": "x" * 5000}
    request = knowledge_request(state_with(rtl=RTL, lint={"issues": SYNTAX_ERROR}, previous_rtl=long_rtl), limit=1500)
    assert len(request) == 1500 and request.endswith(CUT_MARK)
    assert '"spec"' in request and "VRFC 10-4982" in request                  # what matters most comes first
    assert len(knowledge_request(state_with(previous_rtl={**RTL, "code": "x" * 2 * MAX_QUESTION_CHARS}))) \
        == MAX_QUESTION_CHARS                                                # by default: the service's own limit


# ── what is kept of the answer ───────────────────────────────────────────

def test_known_errors_come_first_then_examples_then_reference_sections():
    result = {
        "sections_read": [{"number": "10.2", "title": "Wait statement", "pages": [120, 121], "text": "A wait statement ..."}],
        "errors_read": [{"number": "1.7", "title": "[VRFC 10-4982] syntax error", "text": "Cause. A missing semicolon."}],
        "examples_read": [{"example": "demapper", "file": "src/llr_demap16.vhd", "text": "entity llr_demap16 is"}],
    }
    found = found_entries(result)
    assert found == [
        {"kind": "known_error", "number": "1.7", "title": "[VRFC 10-4982] syntax error", "pages": None,
         "text": "Cause. A missing semicolon."},
        {"kind": "example", "number": None, "title": "demapper | src/llr_demap16.vhd", "pages": None,
         "text": "entity llr_demap16 is"},
        {"kind": "reference", "number": "10.2", "title": "Wait statement", "pages": [120, 121],
         "text": "A wait statement ..."},
    ]
    assert knowledge_text(found) == (
        "--- KNOWN ERROR: 1.7 [VRFC 10-4982] syntax error\nCause. A missing semicolon.\n\n"
        "--- EXAMPLE DESIGN: demapper | src/llr_demap16.vhd\nentity llr_demap16 is\n\n"
        "--- REFERENCE: 10.2 Wait statement\nA wait statement ..."
    )


def test_nothing_found_gives_no_text():
    assert found_entries({"sections_read": [], "errors_read": [], "examples_read": []}) == []
    assert knowledge_text([]) == "" and knowledge_text(None) == ""


def test_each_kind_stops_at_its_own_limit():
    result = {"errors_read": [{"number": "1.1", "title": "short", "text": "e" * 300}],
              "examples_read": [{"example": "demapper", "file": "src/a.vhd", "text": "x" * 5000},
                                {"example": "demapper", "file": "tb/never_reached.vhd", "text": "y" * 100}],
              "sections_read": [{"number": "1", "title": "long", "text": "s" * 5000},
                                {"number": "2", "title": "never reached", "text": "t" * 100}]}
    found = found_entries(result, limit=2000)
    assert [e["title"] for e in found] == ["short", "demapper | src/a.vhd", "long"]
    example, section = found[1], found[2]
    assert example["text"].endswith("[... cut]") and section["text"].endswith("[... cut]")
    # a long example leaves the reference its full share, and the other way round
    assert len(example["text"]) > 1900 and len(section["text"]) > 1900
    assert all(len(e["text"]) <= 2000 + len("\n[... cut]") for e in found)
    only_errors = {"errors_read": [{"number": "1.1", "title": "short", "text": "e" * 300},
                                   {"number": "1.2", "title": "tail", "text": "f" * 5000}]}
    assert [e["title"] for e in found_entries(only_errors, limit=600)] == ["short"]   # too little room left: left out whole


def test_the_largest_example_design_arrives_whole():
    # 12:58 run on 2026-11-25: equalizer.vhd was cut at 5,054 chars, before the multiplying step, and the
    # RTL got the products wrong. The largest example (timing recovery) is a 4,883 spec + 12,752 RTL.
    result = {"examples_read": [{"example": "timing recovery", "file": "spec.json", "text": "s" * 4883},
                                {"example": "timing recovery", "file": "src/timing_recovery.vhd", "text": "r" * 12752}]}
    found = found_entries(result)
    assert [len(e["text"]) for e in found] == [4883, 12752]                    # nothing cut
    # 2026-12-03: the CFO example was rewritten with one job per clock tick (run 7f20d7b7 failed timing with
    # the first one) and became the largest: 6,855 spec + 15,835 RTL. At the old 20,000 limit the last
    # 2,800 characters of its RTL, the scaling ticks, were cut off.
    result = {"examples_read": [{"example": "preamble cfo estimator", "file": "spec.json", "text": "s" * 6855},
                                {"example": "preamble cfo estimator", "file": "src/preamble_cfo_estimator.vhd",
                                 "text": "r" * 15835}]}
    assert [len(e["text"]) for e in found_entries(result)] == [6855, 15835]    # nothing cut


# ── one look-up ──────────────────────────────────────────────────────────

def test_the_state_is_what_gets_asked(monkeypatch):
    seen = {}

    def fake_ask(question, timeout=None):
        seen.update(question=question, timeout=timeout)
        return {"errors_read": [{"number": "1.7", "title": "syntax error", "text": "Cause and fix."}],
                "sections_read": [], "examples_read": [], "sufficient": True, "missing": ""}

    monkeypatch.setattr(rtl_knowledge, "ask_knowledge", fake_ask)
    state = state_with(rtl=RTL, lint={"compiler": "xvhdl", "issues": SYNTAX_ERROR})
    record = knowledge_for(state)
    assert seen == {"question": knowledge_request(state), "timeout": rtl_knowledge.KNOWLEDGE_TIMEOUT_SECONDS}
    assert record["question"] == request_line(state) and record["sent_chars"] == len(seen["question"])
    assert record["error"] is None and record["seconds"] >= 0
    assert record["found"] == [{"kind": "known_error", "number": "1.7", "title": "syntax error", "pages": None,
                                "text": "Cause and fix."}]


def test_the_first_write_asks_too(monkeypatch):
    asked = []

    def fake_ask(question, timeout=None):
        asked.append(question)
        return {"errors_read": [], "sections_read": [],
                "examples_read": [{"example": "counter", "file": "src/counter.vhd", "text": "entity counter is"}]}

    monkeypatch.setattr(rtl_knowledge, "ask_knowledge", fake_ask)
    record = knowledge_for(state_with())                                      # no RTL yet, nothing linted
    assert len(asked) == 1 and asked[0].startswith("Write the synthesizable VHDL-93 RTL of entity 'counter4'")
    assert [e["kind"] for e in record["found"]] == ["example"]


def test_a_service_that_is_down_gives_a_record_with_the_reason(monkeypatch):
    def down(question, timeout=None):
        raise KnowledgeServiceError("The knowledge service is not running at http://127.0.0.1:8001.")

    monkeypatch.setattr(rtl_knowledge, "ask_knowledge", down)
    state = state_with(rtl=RTL, lint={"compiler": "xvhdl", "issues": SYNTAX_ERROR})
    record = knowledge_for(state)
    assert record["found"] == [] and "not running" in record["error"]
    assert record["question"] == request_line(state)
