# agents/testbench_agent/testbench_knowledge.py — tool: what the knowledge
# service (services/knowledge_client.py) has for the write the testbench
# agent is about to do: known errors with their cause and fix, files of
# earlier designs that do a similar job (their testbenches among them), and
# reference sections.
#
# The same look-up as the RTL agent's (agents/rtl_agent/rtl_knowledge.py),
# asked before EVERY testbench write, the first one and every fix. The service
# is given the agent's state (dto.knowledge_input_dto: spec, the current
# testbench, the problems found in it, the RTL it tests, the earlier attempts)
# under one line that says what is wanted.
#
# One look-up is one record, the same shape as the RTL agent's, so the run
# event and the UI treat both alike:
#   {"question":   the line that says what is wanted (the first line sent),
#    "sent_chars": size of the whole text sent (that line + the state),
#    "found":      [{"kind": "known_error" | "example" | "reference", "number", "title", "pages", "text"}],
#    "seconds":    how long the service took,
#    "error":      why there is no answer (service down, failed, too slow), else None}
# What is kept of the service's answer, and how it is turned into text, is
# the RTL agent's (found_entries, knowledge_text): one rule for both.

from __future__ import annotations

import json
import time

from agents.rtl_agent.rtl_knowledge import (  # noqa: F401  knowledge_text is re-exported for the agent
    CUT_MARK, KNOWLEDGE_TIMEOUT_SECONDS, compiler_message, found_entries, knowledge_text,
)
from agents.testbench_agent.dto import knowledge_input_dto
from services.knowledge_client import MAX_QUESTION_CHARS, KnowledgeServiceError, ask_knowledge

STATE_HEADING = "STATE OF THE TESTBENCH AGENT (JSON):"
TESTBENCH_VHDL = "2008"     # the testbench is always compiled as VHDL-2008 (testbench_linter._compile)
DUT_LABEL = "DUT:"          # testbench_linter puts this before an error found in the RTL, "testbench:" before its own


def compiler_line(lint_issues: list[dict] | None) -> tuple[str, str] | None:
    """(which file, message) of the first compiler error in the issues: the
    testbench linter compiles the RTL first, then the testbench against it."""
    for issue in lint_issues or []:
        message = compiler_message([issue])
        if message:
            in_rtl = str(issue.get("detail") or "").startswith(DUT_LABEL)
            return ("RTL it tests" if in_rtl else "testbench"), message
    return None


def request_line(state: dict) -> str:
    """What the testbench agent is about to do, in one line. It is the first
    line sent (the service reads it as the question) and what the run event shows."""
    spec = state.get("spec") or {}
    dut = (state.get("rtl") or {}).get("entity_name") or spec.get("entity_name")
    testbench = f"VHDL-{TESTBENCH_VHDL} testbench of entity '{dut}'"
    issues = (state.get("lint") or {}).get("issues") or []
    if state.get("testbench") is not None and issues:
        found = compiler_line(issues)
        if found:
            where, message = found
            if where == "testbench":
                return f"Fix this compiler error in the {testbench}: {message}"
            return f"Fix this compiler error, given by the {where}, in the {testbench}: {message}"
        return f"Fix the {len(issues)} problem(s) the checks found in the {testbench} (\"lint\" in the state below)."
    if state.get("attempt", 1) > 1 and state.get("attempt_history"):
        return (f"Write the {testbench} again: the earlier attempt was not accepted "
                "(\"attempt_history\" in the state below).")
    return (f"Write the {testbench} that replays test_vectors_in.csv and checks the outputs against "
            "test_vectors_out.csv (\"spec\" and \"rtl\" in the state below).")


def knowledge_request(state: dict, limit: int = MAX_QUESTION_CHARS) -> str:
    """The whole text sent: what is wanted, then the state as JSON, cut at the
    service's size limit (dto.knowledge_input_dto puts what matters most first)."""
    text = f"{request_line(state)}\n\n{STATE_HEADING}\n{json.dumps(knowledge_input_dto(state), indent=2, default=str)}"
    return text if len(text) <= limit else text[:limit - len(CUT_MARK)] + CUT_MARK


def knowledge_for(state: dict) -> dict:
    """One look-up record (see the top of this file) for the testbench write
    the agent is about to do. A service that is down, fails or is too slow
    gives a record with `error` and nothing found: the caller goes on without the text."""
    request = knowledge_request(state)
    started = time.perf_counter()
    found, error = [], None
    try:
        found = found_entries(ask_knowledge(request, timeout=KNOWLEDGE_TIMEOUT_SECONDS))
    except (KnowledgeServiceError, ValueError) as e:
        error = str(e)
    return {"question": request.split("\n", 1)[0], "sent_chars": len(request), "found": found,
            "seconds": round(time.perf_counter() - started, 1), "error": error}
