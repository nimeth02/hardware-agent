# agents/test_vector_agent/test_vector_knowledge.py — tool: what the knowledge
# service (services/knowledge_client.py) has for the MATLAB golden model the
# test vector agent is about to write: the MATLAB files of earlier designs
# that do a similar job (models that passed their simulation), known errors
# with their cause and fix, and reference sections.
#
# The same look-up as the RTL agent's (agents/rtl_agent/rtl_knowledge.py) and
# the testbench agent's, asked before EVERY generate_vectors, the first one
# and every fix. The service is given the agent's state
# (dto.knowledge_input_dto: spec, the problems the vector checks found, the
# summary of the last model, the earlier attempts) under one line that says
# what is wanted. That line names the MATLAB model and the test vectors, so
# the service returns the test-vector part of its examples (gen_test_vectors.m).
#
# Why it exists: timing_recovery, 2026-11-10 .. 11-30. The model was written
# from nothing on every run and 7 of 24 were wrong (5 never settled, 2 all
# zero), with the same instructions word for word on the good and the bad runs.
#
# One look-up is one record, the same shape as the RTL agent's, so the run
# event and the UI treat all three alike:
#   {"question":   the line that says what is wanted (the first line sent),
#    "sent_chars": size of the whole text sent (that line + the state),
#    "found":      [{"kind": "known_error" | "example" | "reference", "number", "title", "pages", "text"}],
#    "seconds":    how long the service took,
#    "error":      why there is no answer (service down, failed, too slow), else None}
# What is kept of the service's answer, and how it is turned into text, is
# the RTL agent's (found_entries, knowledge_text): one rule for all.

from __future__ import annotations

import json
import time

from agents.rtl_agent.rtl_knowledge import (  # noqa: F401  knowledge_text is re-exported for the agent
    CUT_MARK, KNOWLEDGE_TIMEOUT_SECONDS, found_entries, knowledge_text,
)
from agents.test_vector_agent.dto import knowledge_input_dto
from services.knowledge_client import MAX_QUESTION_CHARS, KnowledgeServiceError, ask_knowledge

STATE_HEADING = "STATE OF THE TEST VECTOR AGENT (JSON):"


def request_line(state: dict) -> str:
    """What the test vector agent is about to do, in one line. It is the first
    line sent (the service reads it as the question) and what the run event shows."""
    entity = (state.get("spec") or {}).get("entity_name")
    model = f"MATLAB golden model (gen_test_vectors.m) that makes the test vectors of entity '{entity}'"
    issues = (state.get("validation") or {}).get("issues") or []
    if state.get("result") is not None and issues:
        return (f"Fix the {len(issues)} problem(s) the checks found in the test vectors written by the {model} "
                "(\"validation\" in the state below).")
    if state.get("attempt", 1) > 1 and state.get("attempt_history"):
        return (f"Write the {model} again: the earlier test vectors were not accepted "
                "(\"attempt_history\" in the state below).")
    return (f"Write the {model}: test_vectors_in.csv and test_vectors_out.csv from the specification "
            "(\"spec\" in the state below).")


def knowledge_request(state: dict, limit: int = MAX_QUESTION_CHARS) -> str:
    """The whole text sent: what is wanted, then the state as JSON, cut at the
    service's size limit (dto.knowledge_input_dto puts what matters most first)."""
    text = f"{request_line(state)}\n\n{STATE_HEADING}\n{json.dumps(knowledge_input_dto(state), indent=2, default=str)}"
    return text if len(text) <= limit else text[:limit - len(CUT_MARK)] + CUT_MARK


def knowledge_for(state: dict) -> dict:
    """One look-up record (see the top of this file) for the model the agent
    is about to write. A service that is down, fails or is too slow gives a
    record with `error` and nothing found: the caller goes on without the text."""
    request = knowledge_request(state)
    started = time.perf_counter()
    found, error = [], None
    try:
        found = found_entries(ask_knowledge(request, timeout=KNOWLEDGE_TIMEOUT_SECONDS))
    except (KnowledgeServiceError, ValueError) as e:
        error = str(e)
    return {"question": request.split("\n", 1)[0], "sent_chars": len(request), "found": found,
            "seconds": round(time.perf_counter() - started, 1), "error": error}
