# agents/testbench_agent/testbench_generator.py — LLM tool: spec + RTL
# (+ loaded skills, + lint feedback when fixing, + what the knowledge service
# found) -> testbench dict.

from __future__ import annotations

import json

from langchain_core.messages import HumanMessage, SystemMessage

from agents.utils.json_utils import extract_json
from agents.testbench_agent.orchestrator_feedback import feedback_inputs, feedback_rules, has_feedback, revise_rules
from agents.testbench_agent.lint.closed_loop_compare import closed_loop_hint
from agents.testbench_agent.state import AGENT_NAME
from agents.testbench_agent.lint.testbench_linter import streaming_shape
from observability.callback import ObservabilityCallbackHandler
from prompts.library import get_prompt
from services.llm_client import get_llm


def streaming_hint(spec: dict) -> str:
    """The up-front "this is a streaming design" block for the system
    prompt, filled in with this spec's payload columns and handshake wires,
    or "" for a design without a stream handshake. Uses the linter's own
    test (streaming_shape), so the writer is told before its first draft
    exactly what the checker will demand afterwards."""
    shape = streaming_shape(spec)
    if shape is None:
        return ""
    arrays = ", ".join(f"exp_{p.lower().removeprefix('m_axis_')} for {p}" for p in shape["payload"])
    m_tready = "testbench/streaming_with_m_tready" if shape["has_m_axis_tready"] else "testbench/streaming_no_m_tready"
    wires = [get_prompt(m_tready)]
    if not shape["has_s_axis_tready"]:
        wires.append(get_prompt("testbench/streaming_no_s_tready"))
    return get_prompt("testbench/streaming_hint", PAYLOAD=arrays, WIRES="\n".join(wires))


def parse_testbench_response(spec: dict, rtl: dict, raw: str) -> dict:
    """Testbench JSON from the LLM's text; the raw text as code if unparsable."""
    try:
        testbench = extract_json(raw)
    except (json.JSONDecodeError, ValueError):
        testbench = None
    if not isinstance(testbench, dict):
        return {
            "entity_name": f"{spec.get('entity_name')}_tb",
            "code": str(raw),
            "notes": ["Testbench agent did not return valid JSON; showing raw output as code."],
        }
    return testbench


class TestbenchGenerator:
    """Writes the testbench on the first pass; rewrites it against the
    linter's findings on later passes. The LLM is created lazily so tests
    can inject a fake."""

    def __init__(self, llm=None):
        self._llm = llm

    @property
    def llm(self):
        if self._llm is None:
            self._llm = get_llm()
        return self._llm

    def generate_raw(self, spec: dict, rtl: dict, skills: dict[str, str] | None = None,
                     previous_testbench: dict | None = None, lint_issues: list[dict] | None = None,
                     attempt: int = 1, attempt_history: list[dict] | None = None,
                     starting_testbench: dict | None = None, knowledge: str | None = None) -> str:
        # previous_testbench / lint_issues: this run's own testbench that the
        # linter rejected (fix loop). starting_testbench: the testbench the
        # orchestrator's earlier call delivered, to be revised on a retry.
        # knowledge: text the knowledge service found for this write
        # (testbench_knowledge.py); added to every request it is given for.
        system = get_prompt("testbench/system")
        if skills:
            system += get_prompt("testbench/skills") + "\n\n".join(f"### {n}\n{c}" for n, c in skills.items())
        rtl_view = {"entity_name": rtl.get("entity_name"), "code": rtl.get("code")}
        payload = {"spec": spec, "rtl": rtl_view}
        feedback = has_feedback(attempt, attempt_history)          # the orchestrator called us again and says how it went
        fixing = previous_testbench is not None and bool(lint_issues)   # the linter rejected our last testbench in this run
        revising = feedback and not fixing and bool((starting_testbench or {}).get("code"))   # first write of a retry
        if feedback:
            system += feedback_rules(attempt)
            payload.update(feedback_inputs(attempt_history, starting_testbench if revising else None))
        if revising:
            system += revise_rules()
        if fixing:
            system += get_prompt("testbench/fix")
            payload.update(previous_code=previous_testbench.get("code"), lint_issues=lint_issues)
        if knowledge:                       # what the knowledge service found; before the two hints below, which
            system += get_prompt("testbench/knowledge") + knowledge   # are rules for this very spec and must stay last
        system += streaming_hint(spec)      # last, so it is the freshest instruction before the request
        system += closed_loop_hint(spec)    # "" unless the spec is a closed loop (closed_loop_compare.py)
        handler = ObservabilityCallbackHandler(source=AGENT_NAME)
        response = self.llm.invoke(
            [SystemMessage(content=system), HumanMessage(content=json.dumps(payload, indent=2))],
            config={"callbacks": [handler]},
        )
        return response.content

    def generate(self, spec: dict, rtl: dict, skills: dict[str, str] | None = None,
                 previous_testbench: dict | None = None, lint_issues: list[dict] | None = None,
                 attempt: int = 1, attempt_history: list[dict] | None = None,
                 starting_testbench: dict | None = None, knowledge: str | None = None) -> dict:
        return parse_testbench_response(
            spec, rtl, self.generate_raw(spec, rtl, skills, previous_testbench, lint_issues, attempt, attempt_history,
                                         starting_testbench, knowledge))
