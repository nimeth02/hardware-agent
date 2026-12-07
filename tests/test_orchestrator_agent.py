"""Orchestrator tests — no LLM, no MCP, no Vivado: a scripted tool-calling
chat model plays the LLM and the agents (imported into tools.py) are
monkeypatched fakes; the tool loop and final-answer handling are real."""

from __future__ import annotations

import itertools
import json
from pathlib import Path

import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage

import agents.orchestrator_agent.orchestrator_agent as orch_agent
import agents.orchestrator_agent.tools as orch

SPEC = {"entity_name": "counter4", "clock": {"required": True, "name": "clk", "frequency_mhz": 100}}
RTL = {"entity_name": "counter4", "code": "entity counter4 is end;"}
TB = {"entity_name": "counter4_tb", "code": "entity counter4_tb is end;"}
VECTORS = {"status": "COMPLETE", "run_dir": "C:/runs/tv",
           "result": {"input_csv": "test_vectors_in.csv", "output_csv": "test_vectors_out.csv"}}


class ScriptedToolModel(FakeMessagesListChatModel):
    """Returns the scripted AI messages in order; accepts bind_tools."""

    def bind_tools(self, tools, **kwargs):
        return self


_ids = itertools.count(1)


def call(name, **args):
    """One scripted tool call; ids must be unique across the chat or the loop misroutes."""
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"call_{name}_{next(_ids)}"}])


def analyze():
    return call("analyze_spec")                      # no arguments: the requirement comes from the state


def final(status, summary="done", next_steps=None):
    return AIMessage(content=json.dumps({"status": status, "summary": summary, "next_steps": next_steps}))


@pytest.fixture
def fakes(monkeypatch):
    calls = []
    written = {}
    monkeypatch.setattr(orch, "run_spec_analysis", lambda text: calls.append(("spec", text)) or
                        {"session_id": "s1", "status": "COMPLETE", "pending_question": None, "spec": SPEC})
    monkeypatch.setattr(orch, "run_rtl_generation", lambda spec, requirement_id, attempt, previous, last_rtl:
                        calls.append(("rtl", spec, requirement_id, attempt, previous)) or {"status": "COMPLETE", "rtl": RTL})
    monkeypatch.setattr(orch, "run_testbench_generation", lambda spec, rtl, requirement_id, attempt, history, previous:
                        calls.append(("tb", spec, rtl, requirement_id, attempt, history, previous)) or {"status": "COMPLETE", "testbench": TB})
    monkeypatch.setattr(orch, "run_test_vector_generation", lambda spec, run_dir, requirement_id, attempt, history:
                        calls.append(("vectors", spec, run_dir, requirement_id, attempt, history)) or VECTORS)
    monkeypatch.setattr(orch.project_writer, "mcp_read_file",                  # CSVs exist; no earlier RTL/testbench on disk,
                        lambda d, f: None if f.endswith(".vhd") or f == "loop_trace.csv"   # no loop trace (not a closed loop)
                        else f"{f}:cycle,...\n0,...\n")
    monkeypatch.setattr(orch.project_writer, "mcp_write_files", lambda root, files: written.update(files))
    monkeypatch.setattr(orch, "run_simulation", lambda project, sim_time: calls.append(f"sim:{project}:{sim_time}") or
                        {"status": "COMPLETE", "verdict": "pass", "analysis": {"verdict": "pass"}})
    monkeypatch.setattr(orch, "run_implementation", lambda project, part: calls.append(f"impl:{part}") or
                        {"status": "COMPLETE", "verdict": "pass", "metrics": {"wns_ns": 8.6}})
    return calls, written


def run_with(script, requirement="4-bit counter", model_cls=ScriptedToolModel):
    model = model_cls(responses=script)
    original = orch_agent.get_llm
    orch_agent.get_llm = lambda: model
    try:
        return orch_agent.run_orchestration(requirement)
    finally:
        orch_agent.get_llm = original


def test_llm_drives_the_whole_flow_passing_results_between_the_tools(fakes):
    calls, written = fakes
    out = run_with([
        analyze(), call("generate_rtl"), call("generate_testbench"), call("generate_test_vectors"),
        call("write_project"), call("simulate", sim_time="20us"), call("implement", part="xc7a35tcpg236-1"),
        final("COMPLETE", "counter implemented"),
    ])
    assert out["status"] == "COMPLETE" and out["error"] is None
    assert "WNS 8.6 ns" in out["summary"]                                   # the code writes the summary from the real numbers
    name = out["requirement_id"]
    project = str(orch.project_writer.REPO_ROOT / "projects" / name)        # the tools hand spec/rtl/... to each other
    assert calls == [("spec", "4-bit counter"), ("rtl", SPEC, name, 1, []), ("tb", SPEC, RTL, name, 1, [], None),
                     ("vectors", SPEC, None, name, 1, []),                   # RTL, testbench and test vector agents are
                     f"sim:{project}:20us", "impl:xc7a35tcpg236-1"]           # told: run id, 1st call, no history, no earlier testbench
    assert sorted(written) == [f"projects/{name}/gen_test_vectors.m", f"projects/{name}/spec.json",
                               f"projects/{name}/src/counter4.vhd",
                               f"projects/{name}/tb/counter4_tb.vhd", f"projects/{name}/test_vectors_in.csv",
                               f"projects/{name}/test_vectors_out.csv"]
    assert json.loads(written[f"projects/{name}/spec.json"]) == SPEC
    assert written[f"projects/{name}/test_vectors_out.csv"].startswith("test_vectors_out.csv:")
    assert out["results"]["spec"] == SPEC and out["results"]["rtl"] == RTL   # the report carries what was produced
    assert out["results"]["project_dir"] == project and out["results"]["implementation"]["verdict"] == "pass"


def state_with(**fields):
    """A tool's view of the run's state, for calling a tool on its own."""
    from langchain.tools import ToolRuntime
    return ToolRuntime(state={"stages": {}, "test_vectors": None, **fields}, tool_call_id="t1",
                       config={}, context=None, store=None, stream_writer=None, tools=[])


def test_write_project_returns_the_folder_named_after_the_requirement_id(fakes):
    tools = {t.name: t for t in orch.make_tools()}
    cmd = tools["write_project"].invoke({"runtime": state_with(requirement_id="20261016_101500_4_bit_counter",
                                                                spec=SPEC, rtl=RTL, testbench=TB)})
    answer = json.loads(cmd.update["messages"][0].content)                  # what the LLM reads
    assert answer["status"] == "COMPLETE" and Path(cmd.update["project_dir"]).name == "20261016_101500_4_bit_counter"
    assert not any(f.endswith(".csv") for f in answer["files"])             # no vectors given -> no CSVs
    assert cmd.update["stages"] == {"write_project": {"status": "COMPLETE", "attempts": 1, "error": None, "attempt_history": [
        {"attempt": 1, "status": "COMPLETE", "error": None, "issues": None, "likely_cause": None}]}}


def test_a_helpers_warnings_are_kept_in_the_runs_own_list_once(fakes, monkeypatch):
    """Run 964f9ce2 (2026-11-25): Vivado could not be loaded and the RTL helper
    ended COMPLETE without compiling. Its "NOT compiled" warning has to reach
    the run's `warnings`, which the run report prints as "Warning: ..."."""
    note = "RTL NOT compiled: Vivado could not be run on this server"
    monkeypatch.setattr(orch, "run_rtl_generation", lambda *a: {"status": "COMPLETE", "rtl": RTL, "warnings": [note, note]})
    tools = {t.name: t for t in orch.make_tools()}
    first = tools["generate_rtl"].invoke({"runtime": state_with(requirement_id="r1", spec=SPEC)})
    assert first.update["warnings"] == [note] and first.update["rtl"] == RTL
    assert note in first.update["messages"][0].content                          # the manager reads it too
    again = tools["generate_rtl"].invoke({"runtime": state_with(requirement_id="r1", spec=SPEC, warnings=[note])})
    assert "warnings" not in again.update                                       # already listed: not written twice
    monkeypatch.setattr(orch, "run_rtl_generation", lambda *a: {"status": "COMPLETE", "rtl": RTL})
    clean = tools["generate_rtl"].invoke({"runtime": state_with(requirement_id="r1", spec=SPEC)})
    assert "warnings" not in clean.update                                       # nothing to report: the list is left alone


def test_write_project_keeps_the_overwritten_rtl_and_testbench_under_history(fakes, monkeypatch):
    """Run 17:04 on 2026-10-29: the testbench that crashed the simulation was
    overwritten by the fix round and could not be read afterwards."""
    on_disk = {f"projects/r1/src/{RTL['entity_name']}.vhd": "old rtl", f"projects/r1/tb/{TB['entity_name']}.vhd": TB["code"]}
    written: dict[str, str] = {}
    monkeypatch.setattr(orch.project_writer, "mcp_read_file", lambda root, rel: on_disk.get(rel))
    monkeypatch.setattr(orch.project_writer, "mcp_write_files", lambda root, files: written.update(files))
    orch.project_writer.write_project("r1", SPEC, RTL, TB)
    history = {k: v for k, v in written.items() if "/history/" in k}
    assert list(history.values()) == ["old rtl"]                        # RTL changed: kept; testbench same: not kept
    assert list(history)[0].startswith(f"projects/r1/history/src_{RTL['entity_name']}_")
    assert written[f"projects/r1/src/{RTL['entity_name']}.vhd"] == RTL["code"]


def test_write_project_copies_the_matlab_script_next_to_the_vectors(fakes, monkeypatch):
    """2026-11-10: the owner wants the MATLAB script that produced the CSVs
    inside the project folder, not only in runs/test_vectors/<run>/."""
    in_run = {"test_vectors_in.csv": "in", "test_vectors_out.csv": "out", "gen_test_vectors.m": "x = 1;"}
    written: dict[str, str] = {}
    monkeypatch.setattr(orch.project_writer, "mcp_read_file", lambda root, rel: in_run.get(rel))
    monkeypatch.setattr(orch.project_writer, "mcp_write_files", lambda root, files: written.update(files))
    orch.project_writer.write_project("r1", SPEC, RTL, TB, {"status": "COMPLETE", "run_dir": "runs/x",
                                      "result": {"input_csv": "test_vectors_in.csv", "output_csv": "test_vectors_out.csv"}})
    assert written["projects/r1/gen_test_vectors.m"] == "x = 1;"
    assert "projects/r1/loop_trace.csv" not in written                  # no trace in the run folder: nothing invented


def test_each_helper_marks_its_status_attempts_and_error_in_the_state(fakes, monkeypatch):
    told = []
    issues = [{"code": "E1", "detail": "missing reset"}]
    monkeypatch.setattr(orch, "run_rtl_generation", lambda spec, requirement_id, attempt, previous, last_rtl:
                        told.append((attempt, previous)) or
                        {"status": "NEEDS_REVIEW", "rtl": RTL, "lint": {"issues": issues}, "error": "lint issues remain"})
    out = run_with([analyze(), call("generate_rtl"), call("generate_rtl"), final("NEEDS_REVIEW", "rtl has issues")])
    first = {"attempt": 1, "status": "NEEDS_REVIEW", "error": "lint issues remain", "issues": issues, "likely_cause": None}
    second = {**first, "attempt": 2}
    assert out["stages"]["analyze_spec"] == {"status": "COMPLETE", "attempts": 1, "error": None, "attempt_history": [
        {"attempt": 1, "status": "COMPLETE", "error": None, "issues": None, "likely_cause": None}]}
    assert out["stages"]["generate_rtl"] == {"status": "NEEDS_REVIEW", "attempts": 2, "error": "lint issues remain",
                                             "attempt_history": [first, second]}
    assert told == [(1, []), (2, [first])]                                  # 2nd call: the RTL agent is handed the 1st attempt
    assert out["results"]["spec"] == SPEC and out["results"]["rtl"] == RTL
    tools = {t.name: t for t in orch.make_tools()}
    assert set(tools["simulate"].args) == {"sim_time"}                      # the AI passes settings only,
    assert tools["analyze_spec"].args == {} and tools["generate_rtl"].args == {}   # never the requirement, spec or code


def test_a_failed_simulation_blames_the_rtl_and_the_rtl_agent_is_told_on_its_next_call(fakes, monkeypatch):
    analysis = {"verdict": "fail", "likely_cause": "rtl", "failures": ["cycle 3: count expected 0011 got 0010"],
                "summary": "count skips a value after reset", "suggested_fix": "increment on every rising edge"}
    monkeypatch.setattr(orch, "run_simulation", lambda project, sim_time:
                        {"status": "NEEDS_REVIEW", "verdict": "fail", "analysis": analysis, "error": "simulation fail"})
    told = []
    monkeypatch.setattr(orch, "run_rtl_generation", lambda spec, requirement_id, attempt, history, last_rtl:
                        told.append((attempt, history, last_rtl)) or {"status": "COMPLETE", "rtl": RTL})
    out = run_with([analyze(), call("generate_rtl"), call("generate_testbench"), call("write_project"),
                    call("simulate"), call("generate_rtl"), final("NEEDS_REVIEW", "stop")])
    rtl_first = {"attempt": 1, "status": "COMPLETE", "error": None, "issues": None, "likely_cause": None,
                 "downstream": [{"stage": "simulate", "verdict": "fail", "failures": analysis["failures"],
                                 "summary": analysis["summary"], "suggested_fix": analysis["suggested_fix"]}]}
    assert out["stages"]["generate_rtl"]["attempt_history"][0] == rtl_first    # the blame lands on RTL attempt 1
    assert out["stages"]["generate_rtl"]["status"] == "COMPLETE"               # its own status is untouched
    assert out["stages"]["simulate"]["attempt_history"] == [{"attempt": 1, "status": "NEEDS_REVIEW", "error": "simulation fail",
                                                             "issues": analysis["failures"], "likely_cause": "rtl"}]
    assert "downstream" not in out["stages"]["generate_testbench"]["attempt_history"][0]   # not blamed
    assert told == [(1, [], None), (2, [rtl_first], RTL)]                      # 2nd RTL call is handed the blame + its old RTL


def test_a_failed_simulation_blames_the_testbench_and_the_testbench_agent_is_told_on_its_next_call(fakes, monkeypatch):
    analysis = {"verdict": "fail", "likely_cause": "testbench", "failures": ["cannot open test_vectors_out.csv"],
                "summary": "the testbench opens the wrong file name", "suggested_fix": "open test_vectors_out.csv"}
    monkeypatch.setattr(orch, "run_simulation", lambda project, sim_time:
                        {"status": "NEEDS_REVIEW", "verdict": "fail", "analysis": analysis, "error": "simulation fail"})
    told = []
    monkeypatch.setattr(orch, "run_testbench_generation", lambda spec, rtl, requirement_id, attempt, history, previous:
                        told.append((attempt, history, previous)) or {"status": "COMPLETE", "testbench": TB})
    out = run_with([analyze(), call("generate_rtl"), call("generate_testbench"), call("write_project"),
                    call("simulate"), call("generate_testbench"), final("NEEDS_REVIEW", "stop")])
    tb_first = out["stages"]["generate_testbench"]["attempt_history"][0]
    assert tb_first["downstream"] == [{"stage": "simulate", "verdict": "fail", "failures": analysis["failures"],
                                       "summary": analysis["summary"], "suggested_fix": analysis["suggested_fix"]}]
    assert "downstream" not in out["stages"]["generate_rtl"]["attempt_history"][0]        # the RTL is not blamed
    # 2nd testbench call is handed the blame AND the testbench it delivered, to revise instead of rewrite
    assert told == [(1, [], None), (2, [tb_first], TB)]


def test_requirement_id_is_name_then_time_then_date():
    from datetime import datetime
    from agents.orchestrator_agent.requirement_id import new_requirement_id
    at = datetime(2026, 10, 16, 11, 35)
    assert new_requirement_id("Design a 4-bit UP counter: clk 100 MHz!", at) == "design_a_4_bit_up_counter_clk_T-11.35_D-16.10.2026"
    assert new_requirement_id("   ", at) == "requirement_T-11.35_D-16.10.2026"
    assert not set(':/\\') & set(new_requirement_id("a/b:c", at))        # always a valid folder name


def test_a_crashed_agent_fails_the_run(fakes, monkeypatch):
    def boom(spec, requirement_id, attempt, previous, last_rtl):
        raise RuntimeError("ollama down")
    monkeypatch.setattr(orch, "run_rtl_generation", boom)
    out = run_with([analyze(), call("generate_rtl"), final("FAILED", "rtl failed")])
    assert out["status"] == "FAILED"
    assert out["error"] is None or "ollama down" in out["error"]      # relayed to the LLM, or ended the run


def test_once_implement_passes_the_manager_is_not_asked_again_and_the_run_is_complete(fakes):
    calls, _ = fakes
    asked = []

    class Spy(ScriptedToolModel):
        def _generate(self, messages, *args, **kwargs):
            asked.append(len(messages))
            return super()._generate(messages, *args, **kwargs)

    out = run_with([analyze(), call("generate_rtl"), call("generate_testbench"), call("generate_test_vectors"),
                    call("write_project"), call("simulate"), call("implement"),
                    analyze(), call("generate_rtl"), final("NEEDS_REVIEW", "redo")],   # never reached
                   model_cls=Spy)
    assert out["status"] == "COMPLETE" and out["error"] is None
    assert "finish rule" in out["stop_reason"]
    assert len(asked) == 7                                                     # 7 tool calls, no 8th LLM call
    assert sum(1 for c in calls if isinstance(c, tuple) and c[0] == "spec") == 1
    assert sum(1 for c in calls if isinstance(c, tuple) and c[0] == "rtl") == 1
    assert out["results"]["rtl"] == RTL                                       # the good RTL is untouched


def test_runaway_loop_hits_the_runtime_step_limit(fakes):
    out = run_with([analyze() for _ in range(40)])
    assert out["status"] == "FAILED" and "orchestration failed" in out["error"]


def test_invalid_final_answer_is_reported(fakes):
    out = run_with([AIMessage(content="all good!")])
    assert out["status"] == "FAILED" and "orchestration failed" in out["error"]


def test_an_empty_manager_reply_is_asked_again(fakes):
    """Run 23810985: the manager sent back no text and no helper call, and the run
    crashed with "Expecting value". Now the same question is asked again."""
    calls, _ = fakes
    out = run_with([analyze(), AIMessage(content=""), AIMessage(content="  "),     # 2 empty replies, then a real one
                    call("generate_rtl"), final("NEEDS_REVIEW", "stopped after the RTL")])
    assert out["status"] == "NEEDS_REVIEW" and out["error"] is None
    assert [c[0] for c in calls] == ["spec", "rtl"]                               # the run went on to the RTL
    assert out["results"]["spec"] == SPEC and out["results"]["rtl"] == RTL


def test_a_third_empty_manager_reply_still_ends_the_run(fakes):
    out = run_with([analyze()] + [AIMessage(content="")] * 3 + [final("COMPLETE")])
    assert out["status"] == "FAILED" and "Expecting value" in out["error"]        # at most 2 extra asks


def test_only_a_reply_with_no_text_and_no_helper_call_is_empty():
    from langchain.agents.middleware import ModelResponse
    from agents.orchestrator_agent.empty_reply import is_empty_reply
    assert is_empty_reply(ModelResponse(result=[AIMessage(content="")]))
    assert is_empty_reply(ModelResponse(result=[AIMessage(content=[{"type": "text", "text": " \n"}])]))
    assert not is_empty_reply(ModelResponse(result=[call("generate_rtl")]))       # a helper call has no text
    assert not is_empty_reply(ModelResponse(result=[final("COMPLETE")]))


def test_a_spec_question_is_reported_to_the_human_not_answered(fakes, monkeypatch):
    monkeypatch.setattr(orch, "run_spec_analysis", lambda text:
                        {"session_id": "s1", "status": "WAITING_FOR_USER", "pending_question": "bus width?", "spec": None})
    out = run_with([analyze(), final("NEEDS_REVIEW", "spec unclear", "bus width?")])
    assert out["status"] == "NEEDS_REVIEW" and out["next_steps"] == "bus width?"
    assert out["results"]["spec"] is None                                   # nothing usable was produced


def test_manager_decides_from_the_chat_so_far(fakes):
    seen = []

    class Spy(ScriptedToolModel):
        def _generate(self, messages, *args, **kwargs):
            seen.append(messages)
            return super()._generate(messages, *args, **kwargs)

    run_with([analyze(), call("generate_rtl"), call("generate_testbench"), final("FAILED", "stop")], model_cls=Spy)
    assert [len(m) for m in seen] == [2, 4, 6, 8]                           # rules + requirement, then +1 AI call +1 answer per tool
    assert [m.type for m in seen[-1]] == ["system", "human", "ai", "tool", "ai", "tool", "ai", "tool"]
    assert [m.name for m in seen[-1] if m.type == "tool"] == ["analyze_spec", "generate_rtl", "generate_testbench"]
    assert "counter4" in seen[-1][3].content                                # a helper's answer reaches the AI


def test_manager_is_shown_a_status_board_with_attempt_counts_on_every_call(fakes):
    seen = []

    class Spy(ScriptedToolModel):
        def _generate(self, messages, *args, **kwargs):
            seen.append(messages)
            return super()._generate(messages, *args, **kwargs)

    out = run_with([analyze(), call("generate_rtl"), call("generate_testbench"), call("write_project"),
                    call("write_project"), final("NEEDS_REVIEW", "stop")], model_cls=Spy)
    boards = [m[0].content.split("WHERE WE ARE")[-1] for m in seen]          # the board is at the end of the rules
    assert "nothing has run yet" in boards[0] and "tool calls used: 0 of 25" in boards[0]
    assert "analyze_spec: COMPLETE, 1 attempt" in boards[1] and "not run yet: generate_rtl" in boards[1]
    last = boards[-1]
    assert "write_project: COMPLETE, 2 attempts" in last                        # it can see it already did this twice
    assert "tool calls used: 5 of 25" in last and "not run yet: generate_test_vectors, simulate, implement" in last
    assert "ready for the next tools: spec, rtl, testbench, project_dir" in last
    assert "entity counter4 is end" not in seen[-1][0].content               # the code itself is never on the board
    assert out["status"] == "NEEDS_REVIEW"


def test_requirement_is_recorded_in_the_state_and_shown_to_the_llm_from_there(fakes):
    calls, _ = fakes
    seen = []

    class Spy(ScriptedToolModel):
        def _generate(self, messages, *args, **kwargs):
            seen.append(messages)
            return super()._generate(messages, *args, **kwargs)

    out = run_with([analyze(), final("FAILED", "stop")], requirement="  Design a 4-bit UP counter  ", model_cls=Spy)
    first = seen[0][1]
    assert first.type == "human" and first.content != "  Design a 4-bit UP counter  "       # not the raw text
    assert first.content.startswith(f"REQUIREMENT (run {out['requirement_id']})")
    assert "Design a 4-bit UP counter" in first.content
    assert calls == [("spec", "  Design a 4-bit UP counter  ")]           # the spec tool read the state, not the LLM


def test_every_step_is_logged_with_inputs_outputs_and_state_before_and_after(fakes, monkeypatch):
    import agents.orchestrator_agent.tracing as tracing
    logged = []
    monkeypatch.setattr(tracing, "emit_event", lambda kind, status, data: logged.append((kind.value, data)))
    out = run_with([analyze(), call("generate_rtl"), final("FAILED", "stop")], requirement="4-bit counter")
    assert [(k, d["stage"]) for k, d in logged] == [
        ("state", "start"),
        ("agent_input", "analyze_spec"), ("agent_output", "analyze_spec"), ("state", "analyze_spec"),
        ("agent_input", "generate_rtl"), ("agent_output", "generate_rtl"), ("state", "generate_rtl"),
    ]
    start, _, rtl_out, rtl_state = logged[0][1], logged[4][1], logged[5][1], logged[6][1]
    assert start["after"]["requirement_text"] == "4-bit counter" and "messages" not in start["after"]
    assert logged[4][1]["input"] == [SPEC, out["requirement_id"], 1, [], None]   # exactly what the RTL helper was handed (no RTL yet)
    assert rtl_out["output"] == {"status": "COMPLETE", "rtl": RTL}         # exactly what came back
    assert rtl_state["before"]["rtl"] is None and rtl_state["after"]["rtl"] == RTL
    assert rtl_state["after"]["stages"]["generate_rtl"]["attempts"] == 1


def test_tools_are_exactly_the_existing_agents():
    names = {t.name for t in orch.make_tools()}
    assert names == {"analyze_spec", "generate_rtl", "generate_testbench", "generate_test_vectors",
                     "write_project", "simulate", "implement"}


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


def failing_sim(monkeypatch, likely_cause="rtl"):
    analysis = {"verdict": "fail", "likely_cause": likely_cause, "failures": ["cycle 3: tvalid expected 1 got 0"],
                "summary": "outputs come 4 cycles late", "suggested_fix": "fix the pipeline"}
    monkeypatch.setattr(orch, "run_simulation", lambda project, sim_time:
                        {"status": "NEEDS_REVIEW", "verdict": "fail", "analysis": analysis, "error": "simulation fail"})
    return analysis


def test_after_two_rtl_retries_with_the_same_failure_the_testbench_and_vectors_get_a_second_opinion(fakes, monkeypatch):
    failing_sim(monkeypatch)
    tb_told, tv_told, messages = [], [], []
    monkeypatch.setattr(orch, "run_testbench_generation", lambda spec, rtl, requirement_id, attempt, history, previous:
                        tb_told.append((attempt, history)) or {"status": "COMPLETE", "testbench": TB})
    monkeypatch.setattr(orch, "run_test_vector_generation", lambda spec, run_dir, requirement_id, attempt, history:
                        tv_told.append((attempt, history)) or VECTORS)
    fix = lambda: [call("generate_rtl"), call("write_project"), call("simulate")]
    out = run_with([analyze(), call("generate_rtl"), call("generate_testbench"), call("generate_test_vectors"),
                    call("write_project"), call("simulate"), *fix(), *fix(),     # sim fails 3 times blaming the RTL
                    call("generate_testbench"), call("generate_test_vectors"), final("NEEDS_REVIEW", "stop")])
    tb_notes = out["stages"]["generate_testbench"]["attempt_history"][0].get("downstream", [])
    tv_notes = out["stages"]["generate_test_vectors"]["attempt_history"][0].get("downstream", [])
    assert len(tb_notes) == 1 and tb_notes[0]["second_opinion"] is True       # only the 3rd failure adds the note
    assert "generate_rtl has been blamed 3 times" in tb_notes[0]["summary"]
    assert "order the design presents them" in tb_notes[0]["summary"]         # told what to check
    assert len(tv_notes) == 1 and "latency/handshake" in tv_notes[0]["summary"]
    assert sum(len(a.get("downstream", [])) for a in out["stages"]["generate_rtl"]["attempt_history"]) == 3
    assert tb_told[1][1][0]["downstream"] == tb_notes                         # the testbench agent is handed it
    assert tv_told[1][1][0]["downstream"] == tv_notes


def test_the_third_failure_tells_the_manager_to_re_run_the_other_side(fakes, monkeypatch):
    failing_sim(monkeypatch)
    tools = {t.name: t for t in orch.make_tools()}
    blamed = {"attempt": 1, "status": "COMPLETE", "downstream": [{"stage": "simulate"}, {"stage": "simulate"}]}
    runtime = state_with(project_dir="p", stages={
        "generate_rtl": {"attempts": 3, "attempt_history": [blamed, {"attempt": 2}, {"attempt": 3}]},
        "generate_testbench": {"attempts": 1, "attempt_history": [{"attempt": 1}]}})
    answer = json.loads(tools["simulate"].invoke({"runtime": runtime}).update["messages"][0].content)
    assert "Re-run generate_testbench" in answer["second_opinion"]           # vectors never ran: not named
    assert "before calling generate_rtl again" in answer["second_opinion"]
    first_runtime = state_with(project_dir="p", stages={"generate_rtl": {"attempts": 1, "attempt_history": [{"attempt": 1}]}})
    first = json.loads(tools["simulate"].invoke({"runtime": first_runtime}).update["messages"][0].content)
    assert "second_opinion" not in first                                      # a first failure is just a failure


def test_a_fourth_call_of_a_helper_is_refused_and_ends_the_run_when_nobody_can_answer(fakes, monkeypatch):
    told = []
    monkeypatch.setattr(orch, "run_rtl_generation", lambda spec, requirement_id, attempt, previous, last_rtl:
                        told.append(attempt) or {"status": "NEEDS_REVIEW", "rtl": RTL, "error": "lint issues remain"})
    out = run_with([analyze(), *[call("generate_rtl") for _ in range(4)], final("NEEDS_REVIEW", "gave up")])
    assert told == [1, 2, 3]                                                  # the 4th call never ran the agent
    assert out["stages"]["generate_rtl"]["attempts"] == 3
    assert out["status"] == "NEEDS_REVIEW"


def test_at_the_retry_limit_the_person_is_asked_and_their_answer_buys_another_round(fakes, monkeypatch):
    asked = []
    monkeypatch.setattr(orch.human_input, "current_run_id", lambda: "run-1")
    monkeypatch.setattr(orch.human_input, "ask", lambda run_id, q, s: asked.append((run_id, q, s)) or
                        "Try the RTL once more: use a signed multiply")
    told = []
    monkeypatch.setattr(orch, "run_rtl_generation", lambda spec, requirement_id, attempt, previous, last_rtl:
                        told.append((attempt, previous)) or {"status": "NEEDS_REVIEW", "rtl": RTL, "error": "lint"})
    tools = {t.name: t for t in orch.make_tools()}
    history = [{"attempt": n, "status": "NEEDS_REVIEW"} for n in (1, 2, 3)]
    runtime = state_with(spec=SPEC, rtl=RTL, requirement_id="r", stages={
        "generate_rtl": {"attempts": 3, "status": "NEEDS_REVIEW", "error": "lint", "attempt_history": history}})
    cmd = tools["generate_rtl"].invoke({"runtime": runtime})
    answer = json.loads(cmd.update["messages"][0].content)
    assert told == []                                                         # not run: the limit was reached
    assert answer["status"] == "RETRY_LIMIT" and answer["attempts"] == 3
    assert answer["human_answer"] == "Try the RTL once more: use a signed multiply"
    assert asked[0][0] == "run-1" and "generate_rtl" in asked[0][1]           # the person saw which helper is stuck
    rtl_stage = cmd.update["stages"]["generate_rtl"]
    assert rtl_stage["retry_limit"] == 5                                      # 3 + 2 more
    assert rtl_stage["attempt_history"][-1]["human_note"] == "Try the RTL once more: use a signed multiply"
    again = state_with(spec=SPEC, rtl=RTL, requirement_id="r", stages=cmd.update["stages"])
    cmd2 = tools["generate_rtl"].invoke({"runtime": again})
    assert told == [(4, rtl_stage["attempt_history"])]                        # the 4th call runs, handed the note
    assert cmd2.update["stages"]["generate_rtl"]["retry_limit"] == 5           # the grant survives the record


def test_requirement_folder_name_skips_the_json_wrapper_and_the_name_label():
    from datetime import datetime
    from agents.orchestrator_agent.requirement_id import new_requirement_id, requirement_name
    now = datetime(2026, 10, 28, 12, 3)
    wrapped = '{"requirement_text": "Name: simple LLR demapper 16QAM\nClock aclk, 100 MHz"}'
    assert requirement_name(wrapped) == "simple_llr_demapper_16qam_cloc"
    assert new_requirement_id(wrapped, now) == "simple_llr_demapper_16qam_cloc_T-12.03_D-28.10.2026"
    assert requirement_name("4-bit up counter: clk 100 MHz") == "4_bit_up_counter_clk_100_mhz"   # plain text unchanged
    assert requirement_name("Name: simple L") == "simple_l"


def test_a_failed_simulation_can_blame_the_test_vectors_and_the_vector_agent_is_told(fakes, monkeypatch):
    """llr_demap16 run 170022 (2026-10-29): the CSV packed a field at the wrong
    bit, the RTL was right, and the analyst could only choose rtl/testbench/
    spec. Now it can name the vectors and the blame lands on that stage."""
    analysis = {"verdict": "fail", "likely_cause": "test_vectors",
                "failures": ["beat 1 (input cycle 5): m_axis_tdata expected hi=1040 lo=1040 got hi=1024 lo=1055"],
                "summary": "the input word carries I = 1 where the golden model computed with I = 256",
                "suggested_fix": "pack I with 2^20 as the spec's s_axis_tdata[31:20] says"}
    monkeypatch.setattr(orch, "run_simulation", lambda project, sim_time:
                        {"status": "NEEDS_REVIEW", "verdict": "fail", "analysis": analysis, "error": "simulation fail"})
    told = []
    monkeypatch.setattr(orch, "run_test_vector_generation", lambda spec, run_dir, requirement_id, attempt, history:
                        told.append((attempt, history)) or VECTORS)
    out = run_with([analyze(), call("generate_rtl"), call("generate_testbench"), call("generate_test_vectors"),
                    call("write_project"), call("simulate"), call("generate_test_vectors"), final("NEEDS_REVIEW", "stop")])
    tv_first = out["stages"]["generate_test_vectors"]["attempt_history"][0]
    assert tv_first["downstream"] == [{"stage": "simulate", "verdict": "fail", "failures": analysis["failures"],
                                       "summary": analysis["summary"], "suggested_fix": analysis["suggested_fix"]}]
    assert "downstream" not in out["stages"]["generate_rtl"]["attempt_history"][0]        # the RTL is not blamed
    assert "downstream" not in out["stages"]["generate_testbench"]["attempt_history"][0]
    assert told == [(1, []), (2, [tv_first])]                                  # 2nd vector call is handed the blame
    from agents.orchestrator_agent.blame import blamed_stage
    from agents.orchestrator_agent.state import Stage
    assert blamed_stage(analysis) is Stage.GENERATE_TEST_VECTORS


def test_the_retry_limit_question_lists_every_attempt_and_suggests_the_other_side():
    from agents.orchestrator_agent.guard import attempt_reasons, retry_limit_question
    from agents.orchestrator_agent.state import Stage
    entry = {"attempt_history": [
        {"attempt": 1, "status": "COMPLETE", "error": None, "issues": None, "likely_cause": "rtl"},
        {"attempt": 2, "status": "NEEDS_REVIEW", "error": "lint issues remain", "issues": None},
        {"attempt": 3, "status": "NEEDS_REVIEW", "error": None, "issues": [{"detail": "beat 1 expected 3 got 4"}]}]}
    reasons = attempt_reasons(entry)
    question, suggestions = retry_limit_question(Stage.GENERATE_RTL, reasons)
    assert "generate_rtl has been run 3 times" in question
    assert all(line in question for line in reasons)                           # every attempt is shown
    assert "Attempt 1 (COMPLETE): rtl" in question and "Attempt 3 (NEEDS_REVIEW): beat 1 expected 3 got 4" in question
    assert suggestions[0] == "Run generate_rtl once more"
    assert any("generate_testbench" in s for s in suggestions) and any("generate_test_vectors" in s for s in suggestions)
    assert "NEEDS_REVIEW" in suggestions[-1]
    _, spec_suggestions = retry_limit_question(Stage.ANALYZE_SPEC, [])
    assert spec_suggestions == ["Run analyze_spec once more", "Stop the run so I can review it (NEEDS_REVIEW)"]


def test_simulate_is_refused_while_the_rtl_is_not_finished(fakes, monkeypatch):
    """Run be4b20ac (2026-11-11): the RTL agent stopped with NEEDS_REVIEW and
    smoke_output_stuck_at_zero open, and the manager AI simulated anyway. The
    simulation must not run; the manager is told why and what to call."""
    calls, _ = fakes
    stuck = {"status": "NEEDS_REVIEW", "rtl": RTL, "error": "2 fix attempts left the lint issues unchanged.",
             "lint": {"issues": [{"code": "smoke_output_stuck_at_zero", "detail": "0 on ALL 131 accepted beats"}]}}
    results = iter([stuck, {"status": "COMPLETE", "rtl": RTL}])
    monkeypatch.setattr(orch, "run_rtl_generation", lambda *a: next(results))
    out = run_with([analyze(), call("generate_rtl"), call("generate_testbench"), call("write_project"),
                    call("simulate"), call("generate_rtl"), call("simulate"), final("COMPLETE", "done")])
    assert [c for c in calls if isinstance(c, str) and c.startswith("sim:")] == [calls[-1]]   # only the 2nd simulate ran
    assert out["stages"]["simulate"]["attempts"] == 1                       # the refused call is not an attempt
    blocked = orch.guard_rtl_not_finished(state_with(stages={"generate_rtl": {
        "status": "NEEDS_REVIEW", "error": "stuck", "attempt_history": [{"issues": stuck["lint"]["issues"]}]}}),
        orch.Stage.SIMULATE)
    message = json.loads(blocked.update["messages"][0].content)
    assert message["status"] == "BLOCKED" and message["open_rtl_findings"] == ["smoke_output_stuck_at_zero"]
    assert "Call generate_rtl again" in message["reason"] and "stages" not in blocked.update
    # finished RTL, or a tool called before any RTL was made: nothing is refused
    assert orch.guard_rtl_not_finished(state_with(stages={"generate_rtl": {"status": "COMPLETE"}}), orch.Stage.SIMULATE) is None
    assert orch.guard_rtl_not_finished(state_with(), orch.Stage.SIMULATE) is None


def test_the_same_rtl_is_simulated_again_once_the_testbench_or_the_vectors_were_remade():
    """Run 7c74a981 (2026-11-13 14:49, equalizer): the RTL was correct, the
    first test vectors were wrong, the RTL helper returned the same file
    (unchanged_on_retry, NEEDS_REVIEW), the vectors were then re-made
    correctly, and simulate stayed BLOCKED until the step budget ran out."""
    from langchain_core.messages import ToolMessage
    from agents.orchestrator_agent.guard import remade_since_last_simulation

    def said(name, status):
        return ToolMessage(content=json.dumps({"status": status}), name=name, tool_call_id=name)

    unchanged = {"status": "NEEDS_REVIEW", "error": "2 fix attempts left the lint issues unchanged.",
                 "attempt_history": [{"issues": []}, {"issues": [{"code": "unchanged_on_retry", "detail": "same file"}]}]}
    first_round = [said("generate_rtl", "COMPLETE"), said("generate_testbench", "COMPLETE"),
                   said("generate_test_vectors", "COMPLETE"), said("write_project", "COMPLETE"),
                   said("simulate", "NEEDS_REVIEW"), said("generate_rtl", "NEEDS_REVIEW")]

    def blocked(messages, rtl=unchanged):
        return orch.guard_rtl_not_finished(state_with(stages={"generate_rtl": rtl}, messages=messages), orch.Stage.SIMULATE)

    # nothing else was re-made: the very files that failed would be simulated again
    assert json.loads(blocked(first_round).update["messages"][0].content)["status"] == "BLOCKED"
    # new test vectors (or a new testbench) since the failed simulation: a new test, so it runs
    remade = [*first_round, said("generate_test_vectors", "COMPLETE"), said("write_project", "COMPLETE")]
    assert remade_since_last_simulation({"messages": remade}) == ["generate_test_vectors"]
    assert blocked(remade) is None
    assert blocked([*first_round, said("generate_testbench", "COMPLETE")]) is None
    # a refused simulate is not a simulation: the re-made vectors still count after it
    assert blocked([*remade, said("simulate", "BLOCKED")]) is None
    # not counted: a re-make that itself failed, or one from BEFORE the last simulation that ran
    assert blocked([*first_round, said("generate_test_vectors", "NEEDS_REVIEW")]) is not None
    assert blocked([*remade, said("simulate", "NEEDS_REVIEW"), said("generate_rtl", "NEEDS_REVIEW")]) is not None
    # an RTL with any real finding stays blocked, whatever was re-made
    broken = {"status": "NEEDS_REVIEW", "attempt_history": [{"issues": [{"code": "unchanged_on_retry"},
                                                                        {"code": "smoke_output_stuck_at_zero"}]}]}
    assert blocked(remade, rtl=broken) is not None


def test_while_the_rtl_is_blamed_and_has_a_call_left_other_helpers_are_not_re_made(fakes, monkeypatch):
    """Run d4fa0f77 (2026-11-11 13:01): every simulation blamed the RTL (and the
    RTL was the only wrong part), yet after the 2nd failure the manager AI re-made
    the test vectors 3 times and the testbench once; the RTL helper's 3rd call was
    never used. Such a call is now answered BLOCKED, naming the helper to call."""
    failing_sim(monkeypatch)
    rtl_told, tv_told, tb_told = [], [], []
    monkeypatch.setattr(orch, "run_rtl_generation", lambda spec, requirement_id, attempt, previous, last_rtl:
                        rtl_told.append(attempt) or {"status": "COMPLETE", "rtl": RTL})
    monkeypatch.setattr(orch, "run_test_vector_generation", lambda spec, run_dir, requirement_id, attempt, history:
                        tv_told.append(attempt) or VECTORS)
    monkeypatch.setattr(orch, "run_testbench_generation", lambda spec, rtl, requirement_id, attempt, history, previous:
                        tb_told.append(attempt) or {"status": "COMPLETE", "testbench": TB})
    out = run_with([analyze(), call("generate_rtl"), call("generate_testbench"), call("generate_test_vectors"),
                    call("write_project"), call("simulate"),                  # fails, blames the RTL
                    call("generate_test_vectors"), call("generate_testbench"),  # both refused
                    call("generate_rtl"),                                     # the blamed helper runs
                    call("generate_testbench"),                               # the RTL changed: allowed again
                    final("NEEDS_REVIEW", "stop")])
    assert rtl_told == [1, 2] and tv_told == [1] and tb_told == [1, 2]
    assert out["stages"]["generate_test_vectors"]["attempts"] == 1            # a refused call is not an attempt
    assert out["stages"]["generate_testbench"]["attempts"] == 2


def test_the_blamed_helper_first_rule_steps_aside_when_it_should():
    from agents.orchestrator_agent.guard import blamed_helper_first, open_blame
    S = orch.Stage
    note = {"stage": "simulate", "summary": "mu diverges at beat 64"}
    blamed_rtl = {"attempts": 2, "attempt_history": [{"attempt": 1, "downstream": [note]}, {"attempt": 2, "downstream": [note]}]}
    plain = {"attempts": 1, "attempt_history": [{"attempt": 1}]}
    state = state_with(stages={"generate_rtl": blamed_rtl, "generate_testbench": plain, "generate_test_vectors": plain})
    blocked = blamed_helper_first(state, S.GENERATE_TEST_VECTORS)
    message = json.loads(blocked.update["messages"][0].content)
    assert message["status"] == "BLOCKED" and message["blamed"] == "generate_rtl"
    assert message["blamed_calls_used"] == 2 and message["blamed_calls_allowed"] == 3
    assert "Call generate_rtl now" in message["reason"] and message["failure"] == "mu diverges at beat 64"
    assert "stages" not in blocked.update                                     # nothing is written to the state
    assert blamed_helper_first(state, S.GENERATE_RTL) is None                 # the blamed helper itself runs
    # the RTL has used its 3 calls: the others may be re-made (second-opinion time)
    used_up = {"attempts": 3, "attempt_history": [{"attempt": n, "downstream": [note]} for n in (1, 2, 3)]}
    state = state_with(stages={"generate_rtl": used_up, "generate_testbench": plain})
    assert blamed_helper_first(state, S.GENERATE_TESTBENCH) is None
    # a helper that was itself told to re-check (second opinion) is not refused
    told = {"attempts": 1, "attempt_history": [{"attempt": 1, "downstream": [{**note, "second_opinion": True}]}]}
    state = state_with(stages={"generate_rtl": blamed_rtl, "generate_testbench": told})
    assert blamed_helper_first(state, S.GENERATE_TESTBENCH) is None
    assert open_blame(state.state, S.GENERATE_TESTBENCH) is None                    # a second opinion blames nobody
    # the person answered at the retry limit for the blamed helper: their word decides, not this rule
    answered = {"attempts": 3, "retry_limit": 5, "attempt_history": [{"attempt": 3, "downstream": [note], "human_note": "re-run the testbench"}]}
    state = state_with(stages={"generate_rtl": answered, "generate_testbench": plain})
    assert blamed_helper_first(state, S.GENERATE_TESTBENCH) is None
    # the RTL was re-run since the blame, or nothing has failed yet: nothing is refused
    redone = {"attempts": 2, "attempt_history": [{"attempt": 1, "downstream": [note]}, {"attempt": 2}]}
    assert blamed_helper_first(state_with(stages={"generate_rtl": redone, "generate_testbench": plain}), S.GENERATE_TESTBENCH) is None
    assert blamed_helper_first(state_with(), S.GENERATE_RTL) is None


# ── what has passed a simulation (passed.py) ─────────────────────────────
# Run 7f20d7b7 (2026-12-03 13:23, CFO estimator): the first RTL passed the
# simulation. The layout step failed on speed; the RTL worker, told only "too
# slow", rewrote sums that were right and broke them; the manager AI then
# re-made the testbench and the test vectors, which had just passed; the run
# ended with the broken RTL in the project folder.

V1 = {"entity_name": "counter4", "code": "entity counter4 is end;\n-- the sum in one tick\nacc <= acc + a * b;\n"}
V2 = {"entity_name": "counter4", "code": "entity counter4 is end;\n-- the sum in two ticks\nprod <= a * b;\nacc <= acc + prod;\n"}
V3 = {"entity_name": "counter4", "code": "entity counter4 is end;\n-- unfinished\n"}
TIMING_NOTE = "TIMING, read from Vivado's own report by code (not a guess). 1. from register `acc` to register `acc`: 18.953 ns"
TOO_SLOW = {"status": "NEEDS_REVIEW", "verdict": "fail", "error": "implementation fail", "metrics": {"wns_ns": -9.118},
            "analysis": {"verdict": "fail", "likely_cause": "rtl", "failures": ["WNS = -9.118 ns"], "summary": "too slow",
                         "suggested_fix": "pipeline", "fixed_rule": TIMING_NOTE}}
SIM_PASS = {"status": "COMPLETE", "verdict": "pass", "analysis": {"verdict": "pass"}}
SIM_FAIL_GUESSING_TESTBENCH = {"status": "NEEDS_REVIEW", "verdict": "fail", "error": "simulation fail",
                               "analysis": {"verdict": "fail", "likely_cause": "testbench", "summary": "compare looks off",
                                            "failures": ["beat 1: m_axis_tdata expected 512 got 65046"], "suggested_fix": "fix the compare"}}
ONE_CALL_EACH = {"analyze_spec": 1, "generate_rtl": 1, "generate_testbench": 1, "generate_test_vectors": 1}


def a_real_folder(monkeypatch, written):
    """The fake file server remembers the RTL / testbench it was given, so an overwritten file can be read back."""
    monkeypatch.setattr(orch.project_writer, "mcp_read_file", lambda root, rel: written.get(rel) if rel.endswith(".vhd")
                        else (None if rel == "loop_trace.csv" else f"{rel}:cycle,...\n0,...\n"))


def stages_after(**calls):
    """`stages` with one plain attempt entry per call made, e.g. generate_rtl=2."""
    return {name: {"status": "COMPLETE", "attempts": n, "attempt_history": [{"attempt": k} for k in range(1, n + 1)]}
            for name, n in {**ONE_CALL_EACH, **calls}.items()}


def test_a_speed_fix_that_breaks_a_passing_rtl_is_undone_and_nothing_proven_is_re_made(fakes, monkeypatch):
    """The 13:23 run again, with the three rules: the RTL worker is told the slow
    step and that its answers were right; its broken rewrite is blamed by code
    (the analyst guessed the testbench); the passing RTL is put back in the
    notebook and the folder; the testbench and the test vectors are not re-made;
    and the run ends holding the RTL that passed."""
    calls, written = fakes
    a_real_folder(monkeypatch, written)
    rtl_told, tb_told, tv_told = [], [], []
    rtl_results = iter([{"status": "COMPLETE", "rtl": V1}, {"status": "COMPLETE", "rtl": V2},
                        {"status": "NEEDS_REVIEW", "rtl": V3, "error": "lint issues remain"}])
    monkeypatch.setattr(orch, "run_rtl_generation", lambda spec, requirement_id, attempt, history, last_rtl:
                        rtl_told.append((attempt, history, last_rtl)) or next(rtl_results))
    monkeypatch.setattr(orch, "run_testbench_generation", lambda spec, rtl, requirement_id, attempt, history, previous:
                        tb_told.append(attempt) or {"status": "COMPLETE", "testbench": TB})
    monkeypatch.setattr(orch, "run_test_vector_generation", lambda spec, run_dir, requirement_id, attempt, history:
                        tv_told.append(attempt) or VECTORS)
    sims = iter([SIM_PASS, SIM_FAIL_GUESSING_TESTBENCH])
    monkeypatch.setattr(orch, "run_simulation", lambda project, sim_time: next(sims))
    monkeypatch.setattr(orch, "run_implementation", lambda project, part: TOO_SLOW)
    out = run_with([analyze(), call("generate_rtl"), call("generate_testbench"), call("generate_test_vectors"),
                    call("write_project"), call("simulate"),            # V1 passes
                    call("implement"),                                  # too slow, blames the RTL
                    call("generate_rtl"), call("write_project"),        # V2: the speed fix
                    call("simulate"),                                   # V2 fails -> V1 is put back
                    call("generate_testbench"), call("generate_test_vectors"),   # both refused: they passed
                    call("generate_rtl"),                               # 3rd call starts from V1; ends unfinished (V3)
                    final("NEEDS_REVIEW", "timing not met")])
    name = out["requirement_id"]
    rtl_file = f"projects/{name}/src/counter4.vhd"

    # rule 2: the layout failure reaches RTL attempt 1 with the slow step by name and "your answers were right"
    speed_note = out["stages"]["generate_rtl"]["attempt_history"][0]["downstream"][0]
    assert speed_note["stage"] == "implement" and speed_note["fixed_rule"] == TIMING_NOTE
    assert speed_note["passed_simulation"].startswith("This exact RTL PASSED the simulation")
    assert rtl_told[1][2] == V1                                        # the speed fix starts from the RTL that passed

    # rule 1: the failed simulation of V2 is the RTL's fault by code, whatever the analyst guessed
    assert out["stages"]["simulate"]["attempt_history"][-1]["likely_cause"] == "rtl"
    broke_it = out["stages"]["generate_rtl"]["attempt_history"][1]["downstream"][0]
    assert broke_it["stage"] == "simulate" and broke_it["fixed_rule"].startswith("REGRESSION, found by code")
    assert "-acc <= acc + a * b;" in broke_it["fixed_rule"] and "+prod <= a * b;" in broke_it["fixed_rule"]   # the lines it changed
    assert "expected 512 got 65046" in broke_it["failures"][0]         # the evidence still travels
    assert rtl_told[2][2] == V1 and rtl_told[2][1][1]["downstream"] == [broke_it]   # the 3rd call revises V1, not V2
    assert written[rtl_file] == V1["code"]                             # the folder holds the RTL that passed
    assert V2["code"] in [v for k, v in written.items() if "/history/" in k]   # the failed RTL is kept to look at

    # rule 3: the testbench and the test vectors that passed were not re-made, and not blamed
    assert tb_told == [1] and tv_told == [1]
    assert out["stages"]["generate_testbench"]["attempts"] == 1 and out["stages"]["generate_test_vectors"]["attempts"] == 1
    assert "downstream" not in out["stages"]["generate_testbench"]["attempt_history"][0]
    assert "downstream" not in out["stages"]["generate_test_vectors"]["attempt_history"][0]

    # the run ends holding the RTL that passed, not the unfinished 3rd one
    assert out["status"] == "NEEDS_REVIEW" and out["results"]["rtl"] == V1


def test_once_the_rtl_helper_has_used_its_calls_the_proven_testbench_and_vectors_are_still_not_re_made(fakes, monkeypatch):
    """Exactly what the 13:23 run did next: the RTL helper had used its 3 calls,
    so the older rule (blamed helper first) stepped aside and the manager AI
    re-made the testbench (34 s) and the test vectors (7 minutes). Both had
    passed; both calls are now refused, and the run still ends on the RTL that passed."""
    _, written = fakes
    a_real_folder(monkeypatch, written)
    v2b = {"entity_name": "counter4", "code": V2["code"] + "-- second try\n"}
    rtl_results = iter([{"status": "COMPLETE", "rtl": V1}, {"status": "COMPLETE", "rtl": V2}, {"status": "COMPLETE", "rtl": v2b}])
    tb_told, tv_told, messages = [], [], []
    monkeypatch.setattr(orch, "run_rtl_generation", lambda *a: next(rtl_results))
    monkeypatch.setattr(orch, "run_testbench_generation", lambda spec, rtl, requirement_id, attempt, history, previous:
                        tb_told.append(attempt) or {"status": "COMPLETE", "testbench": TB})
    monkeypatch.setattr(orch, "run_test_vector_generation", lambda spec, run_dir, requirement_id, attempt, history:
                        tv_told.append(attempt) or VECTORS)
    sims = iter([SIM_PASS, SIM_FAIL_GUESSING_TESTBENCH, SIM_FAIL_GUESSING_TESTBENCH])
    monkeypatch.setattr(orch, "run_simulation", lambda project, sim_time: next(sims))
    monkeypatch.setattr(orch, "run_implementation", lambda project, part: TOO_SLOW)

    class Spy(ScriptedToolModel):
        def _generate(self, chat, *args, **kwargs):
            messages[:] = chat
            return super()._generate(chat, *args, **kwargs)

    retry = lambda: [call("generate_rtl"), call("write_project"), call("simulate")]
    out = run_with([analyze(), call("generate_rtl"), call("generate_testbench"), call("generate_test_vectors"),
                    call("write_project"), call("simulate"), call("implement"),
                    *retry(), *retry(),                                 # two speed fixes, both fail the simulation
                    call("generate_testbench"), call("generate_test_vectors"),   # the RTL has no call left: still refused
                    final("NEEDS_REVIEW", "timing not met")], model_cls=Spy)
    assert out["stages"]["generate_rtl"]["attempts"] == 3
    assert tb_told == [1] and tv_told == [1]                               # neither helper ran again
    refused = [json.loads(m.content) for m in messages if m.type == "tool" and m.name in ("generate_testbench", "generate_test_vectors")][-2:]
    assert [r["status"] for r in refused] == ["BLOCKED", "BLOCKED"] and all(r["already_passed"] for r in refused)
    assert "second_opinion" not in messages[-3].content                    # the 3rd blame of the RTL asks nobody else
    assert out["results"]["rtl"] == V1 and written[f"projects/{out['requirement_id']}/src/counter4.vhd"] == V1["code"]


def test_a_passed_simulation_is_remembered_only_for_what_the_folder_really_held(fakes):
    from agents.orchestrator_agent.passed import fingerprint
    tools = {t.name: t for t in orch.make_tools()}
    held = {"rtl_id": fingerprint(V1), "attempts": ONE_CALL_EACH}
    cmd = tools["simulate"].invoke({"runtime": state_with(project_dir="p", rtl=V1, stages=stages_after(), written=held)})
    assert cmd.update["passed"] == {"rtl": V1, "attempts": ONE_CALL_EACH}
    # write_project is what records the folder's content
    wrote = tools["write_project"].invoke({"runtime": state_with(requirement_id="r1", spec=SPEC, rtl=V1, testbench=TB,
                                                                 stages=stages_after())})
    assert wrote.update["written"] == held
    # the RTL was made again after the last write_project: the simulation ran on the OLD file, so nothing is remembered
    stale = tools["simulate"].invoke({"runtime": state_with(project_dir="p", rtl=V2, stages=stages_after(generate_rtl=2), written=held)})
    assert "passed" not in stale.update
    never_written = tools["simulate"].invoke({"runtime": state_with(project_dir="p", rtl=V1, stages=stages_after())})
    assert "passed" not in never_written.update


def test_the_passing_rtl_is_put_back_the_moment_its_replacement_fails(fakes, monkeypatch):
    from agents.orchestrator_agent.passed import fingerprint
    _, written = fakes
    a_real_folder(monkeypatch, written)
    monkeypatch.setattr(orch, "run_simulation", lambda project, sim_time: SIM_FAIL_GUESSING_TESTBENCH)
    tools = {t.name: t for t in orch.make_tools()}

    def simulate(**changes):
        state = {"project_dir": "p", "requirement_id": "r1", "spec": SPEC, "rtl": V2, "testbench": TB,
                 "stages": stages_after(generate_rtl=2), "passed": {"rtl": V1, "attempts": ONE_CALL_EACH},
                 "written": {"rtl_id": fingerprint(V2), "attempts": {**ONE_CALL_EACH, "generate_rtl": 2}}, **changes}
        return tools["simulate"].invoke({"runtime": state_with(**state)})

    cmd = simulate()
    answer = json.loads(cmd.update["messages"][0].content)                  # what the manager AI reads
    assert cmd.update["rtl"] == V1 and written["projects/r1/src/counter4.vhd"] == V1["code"]
    assert cmd.update["written"]["rtl_id"] == fingerprint(V1)               # the folder is known to hold V1 again
    assert "has been put back" in answer["restored_passing_rtl"] and "Do NOT call generate_testbench" in answer["restored_passing_rtl"]
    assert answer["analysis"]["likely_cause"] == "rtl" and answer["analysis"]["regression"] is True
    assert any("passing RTL was put back" in w for w in cmd.update["warnings"])   # the run report prints it as a warning
    assert "second_opinion" not in answer
    # not a regression, so the normal blame applies and nothing is put back:
    for changes in ({"passed": None},                                                        # nothing ever passed
                    {"rtl": V1, "written": {"rtl_id": fingerprint(V1), "attempts": ONE_CALL_EACH}},   # the same RTL as the pass
                    {"stages": stages_after(generate_rtl=2, generate_testbench=2)},          # the testbench was re-made too
                    {"stages": stages_after(generate_rtl=2, analyze_spec=2)},                # the spec was analysed again
                    {"written": {"rtl_id": fingerprint(V1), "attempts": ONE_CALL_EACH}}):    # the folder held another RTL
        plain = simulate(**changes)
        assert "rtl" not in plain.update and "restored_passing_rtl" not in plain.update["messages"][0].content
    environment = {**SIM_FAIL_GUESSING_TESTBENCH, "verdict": "error",
                   "analysis": {"verdict": "error", "likely_cause": "environment", "summary": "Vivado not available"}}
    monkeypatch.setattr(orch, "run_simulation", lambda project, sim_time: environment)
    assert "rtl" not in simulate().update                                   # a simulation that could not run says nothing


def test_a_regression_never_asks_the_proven_helpers_for_a_second_opinion():
    from agents.orchestrator_agent.blame import apply_blame, second_opinion
    S = orch.Stage
    note = {"stage": "simulate"}
    stages = {"generate_rtl": {"attempts": 3, "attempt_history": [{"attempt": 1, "downstream": [note]},
                                                                  {"attempt": 2, "downstream": [note]}, {"attempt": 3}]},
              "generate_testbench": {"attempts": 1, "attempt_history": [{"attempt": 1}]},
              "generate_test_vectors": {"attempts": 1, "attempt_history": [{"attempt": 1}]}}
    failed = {"verdict": "fail", "likely_cause": "rtl", "summary": "s", "failures": ["f"]}
    assert second_opinion(stages, failed) is not None                       # the usual rule after two blames
    assert "downstream" in apply_blame(stages, S.SIMULATE, failed)["generate_testbench"]["attempt_history"][0]
    regression = {**failed, "regression": True}
    assert second_opinion(stages, regression) is None
    after = apply_blame(stages, S.SIMULATE, regression)
    assert "downstream" not in after["generate_testbench"]["attempt_history"][0]
    assert "downstream" not in after["generate_test_vectors"]["attempt_history"][0]
    assert len(after["generate_rtl"]["attempt_history"][2]["downstream"]) == 1   # the RTL itself is still told


def test_a_testbench_and_test_vectors_that_passed_are_not_re_made():
    from agents.orchestrator_agent.guard import already_passed, retry_limit_question
    S = orch.Stage
    passed = {"rtl": V1, "attempts": ONE_CALL_EACH}
    blocked = already_passed(state_with(stages=stages_after(generate_rtl=2), passed=passed), S.GENERATE_TESTBENCH)
    message = json.loads(blocked.update["messages"][0].content)
    assert message["status"] == "BLOCKED" and message["already_passed"] is True
    assert "already PASSED a simulation" in message["reason"] and "Call generate_rtl" in message["reason"]
    assert "stages" not in blocked.update                                    # nothing is written to the state
    assert already_passed(state_with(stages=stages_after(generate_rtl=3), passed=passed), S.GENERATE_TEST_VECTORS) is not None
    # not refused: nothing passed yet; re-made since the pass; a new spec; the RTL helper; vectors that were never made
    assert already_passed(state_with(stages=stages_after()), S.GENERATE_TESTBENCH) is None
    assert already_passed(state_with(stages=stages_after(generate_testbench=2), passed=passed), S.GENERATE_TESTBENCH) is None
    assert already_passed(state_with(stages=stages_after(analyze_spec=2), passed=passed), S.GENERATE_TESTBENCH) is None
    assert already_passed(state_with(stages=stages_after(), passed=passed), S.GENERATE_RTL) is None
    no_vectors = {"rtl": V1, "attempts": {**ONE_CALL_EACH, "generate_test_vectors": 0}}
    assert already_passed(state_with(stages=stages_after(generate_test_vectors=0), passed=no_vectors), S.GENERATE_TEST_VECTORS) is None
    # the person's answer at a retry limit decides, as for the other safety rules
    stages = stages_after(generate_rtl=3)
    stages["generate_rtl"]["attempt_history"][-1]["human_note"] = "re-run the testbench"
    assert already_passed(state_with(stages=stages, passed=passed), S.GENERATE_TESTBENCH) is None
    # and the person is not offered what is proven
    question, suggestions = retry_limit_question(S.GENERATE_RTL, ["Attempt 1 (COMPLETE): too slow"],
                                                 (S.GENERATE_TESTBENCH, S.GENERATE_TEST_VECTORS))
    assert "already passed a simulation in this run" in question
    assert suggestions == ["Run generate_rtl once more", "Stop the run so I can review it (NEEDS_REVIEW)"]


def test_the_run_is_only_complete_when_the_current_rtl_is_the_one_that_passed():
    from agents.orchestrator_agent.status_board import is_done, status_board
    both_pass = {"simulation": {"verdict": "pass"}, "implementation": {"verdict": "pass"}, "stages": stages_after(generate_rtl=2)}
    passed = {"rtl": V1, "attempts": ONE_CALL_EACH}
    assert is_done(both_pass)                                               # nothing kept: the two verdicts decide, as before
    assert is_done({**both_pass, "rtl": V1, "passed": passed})
    assert not is_done({**both_pass, "rtl": V2, "passed": passed})          # the pass was for the RTL before this one
    board = status_board({**both_pass, "rtl": V2, "passed": passed, "requirement_id": "r1"})
    assert "a simulation has PASSED in this run; proven and kept: testbench, test vectors" in board
    assert "the current RTL is NOT the one that passed" in board
    assert "the current RTL is the one that passed" in status_board({**both_pass, "rtl": V1, "passed": passed})
    assert "PASSED" not in status_board({"stages": {}})                     # before any pass the board is as it was

