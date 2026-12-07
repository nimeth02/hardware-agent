# Hardware Agent: how state is handed between the orchestrator and the agents

*Status as of 2026-11-26 (previous edition 2026-11-06). File references are to the `agents/` package unless a path says otherwise. JSON blocks show the exact field names the code builds; example values are illustrative.*

**Changed since 2026-11-06:** a third manager middleware re-asks empty replies (section 3); two blocking rules run before a tool (`blamed_helper_first`, `rtl_not_finished`, sections 3 and 12); helper warnings are collected in the run's `warnings` (section 3); the RTL and testbench agents ask the knowledge service before every write and keep the record in a new `knowledge` field (sections 7 and 8); the RTL agent may load one worked example (section 7); the RTL check runs xelab after xvhdl (section 7); the simulation analyst adds `inside_values` and blame carries it (sections 5.5, 5.7, 10); the first simulation length is sized from the CSV (section 10).

## 1. The shape of the system

One manager AI (the **orchestrator**) runs the other agents as tools. Each agent is a separate LangGraph program with its own state, its own planner and its own checkers. The orchestrator never reaches into an agent's state and no agent reads the orchestrator's state. Everything that crosses the boundary is passed explicitly as function arguments on the way in and returned as a plain result dictionary on the way out.

| Agent | Tool name | Input handed over | Output kept by the orchestrator |
|---|---|---|---|
| Spec analyst | `analyze_spec` | requirement text | `spec` |
| RTL agent | `generate_rtl` | spec, run id, attempt number, attempt history, previous RTL | `rtl` {entity_name, code, notes} |
| Testbench agent | `generate_testbench` | spec, RTL, run id, attempt number, attempt history, previous testbench | `testbench` {entity_name, code, notes} |
| Test-vector agent | `generate_test_vectors` | spec, run id, attempt number, attempt history | `test_vectors` (MATLAB run folder and CSV names) |
| Project writer | `write_project` | spec, RTL, testbench, test-vector result | `project_dir` |
| Simulation agent | `simulate` | project folder, sim time | `simulation` {status, verdict, analysis} |
| Implementation agent | `implement` | project folder, FPGA part (default `VIVADO_PART`, `xc7a35tcpg236-1`) | `implementation` {verdict, metrics} |

## 2. The orchestrator's state

`orchestrator_agent/state.py` defines one `OrchestratorState` per run, in four groups of fields. It extends LangChain's `AgentState`, so it also carries `messages` (the manager's chat).

| Group | Fields | Purpose |
|---|---|---|
| Inputs | `requirement_text`, `requirement_id` | what was asked, and the folder-safe run id |
| Artifacts | `spec`, `rtl`, `testbench`, `test_vectors`, `project_dir`, `simulation`, `implementation` | the latest answer of each agent, overwritten on every rerun |
| Per-stage records | `stages[tool name]` = {status, attempts, error, attempt_history, retry_limit} | how every agent went, attempt by attempt |
| Manager control | `status`, `iteration`, `current_stage`, `completed_stages`, `decision_reason`, `errors`, `warnings`, `error`, `summary`, `next_steps` | run status, limits and the final report |

`attempt_history` is the key record. Every call to an agent appends one entry: `{attempt, status, error, issues, likely_cause, downstream?, human_note?}`. The `downstream` list is where simulation blame is written (section 12).

`warnings` is filled by `steps.record`: every new warning string an agent returns (for example "RTL NOT compiled: ...") is appended once. The run's error report prints them as "Warning: ...".

## 3. The orchestrator's own loop

The orchestrator is a LangChain `create_agent` tool-calling loop (`orchestrator_agent/orchestrator_agent.py`). There is no fixed order and no decision node: the manager LLM reads each tool's answer in the chat and chooses the next tool itself. Three middlewares wrap every LLM call, in this order:

| Middleware | File | What it does |
|---|---|---|
| `with_status_board` (`dynamic_prompt`) | `status_board.py` | appends the current status board (every stage's status, attempts, last error cut to 120 chars, blamed cause, tool calls used of 25) to the system prompt |
| `finish_when_done` (`before_model`) | `status_board.py` | once `simulation` and `implementation` both have verdict `pass`, writes the final COMPLETE answer itself and jumps to the end without asking the manager |
| `ask_again_when_empty` (`wrap_model_call`) | `empty_reply.py` | a reply with no text and no tool call is discarded and the same request is sent again, up to `EMPTY_REPLY_RETRIES = 2` times; a third empty reply is returned as is |

The runtime's recursion limit (2 × `MAX_ITERATIONS` + 1 = 51 steps) is the hard bound. A re-asked empty reply stays inside one model step, so it does not use up steps or tool calls. `ask_manager` reads the last message's text as the final JSON answer; an empty or non-JSON answer ends the run as FAILED ("orchestration failed: ...").

```mermaid
flowchart LR
    R[requirement_text in state] --> M[Manager LLM]
    M -->|empty reply| M
    M -->|tool call, no arguments| B[tools.py: blamed_helper_first / rtl_not_finished]
    B -->|BLOCKED + reason| M
    B -->|allowed| G[guard.is_over_limit]
    G -->|allowed: inputs read from state| A[agent runs on its own fresh state]
    G -->|3 calls used| H[ask the human via the UI]
    A -->|result dict| REC[steps.record: artifact, stages, blame, warnings]
    REC -->|ToolMessage| M
    H -->|RETRY_LIMIT + human_note| M
    M -->|final JSON| OUT[report: status, summary, results, stages]
```

Every tool call goes through these steps:

1. **Blocking rules** (`tools.py`, before `run_stage`). `generate_rtl`, `generate_testbench` and `generate_test_vectors` ask `guard.blamed_helper_first`; `simulate` asks `guard.rtl_not_finished`. When a rule fires, the agent is not run and the manager reads a `{"status": "BLOCKED", "reason": ...}` tool message. Nothing is written to the state (section 12).
2. **Retry limit** (`steps.run_stage` → `guard.is_over_limit`). Artifact stages (spec, RTL, testbench, test vectors) may run 1 + `MAX_RETRIES_PER_STAGE` = 3 times. Beyond that the agent is not run; the human is asked what to do (section 12).
3. **Hand-over.** The inputs are logged and the agent's entry function is called with values read from the state, for example `run_rtl_generation(spec, requirement_id, attempt, attempt_history, previous_rtl)`. The LLM passes only small settings such as `sim_time` or `part`, never artifacts.
4. **The agent runs on its own** and returns a result dictionary (section 4).
5. **Record.** `steps.record` writes the artifact into its field, appends the attempt to `stages[...].attempt_history`, applies simulation blame, adds the agent's new warnings to `warnings`, and returns the whole result as the tool message the LLM reads next (plus `second_opinion` text when the blame keeps repeating).

## 4. The shape every independent agent shares

All six agents are built the same way (`<agent>/state.py`, `<agent>_agent.py`, `<agent>_decider.py`, `<agent>_guard.py`):

- **State** is a TypedDict with four groups: inputs, working data, stall detection, control/reporting. `initial_state(...)` builds it from the hand-over arguments alone.
- **Graph.** One `decide` node and one node per `Action`. `START → decide`; `decide` routes to the chosen action; every action returns to `decide`, except that a generate node always goes straight to its checker and `finalize` goes to `END`. Any node may set a terminal status, which ends the graph.
- **Decide node.** Checks the iteration cap and the stall cap first. Then the planner LLM proposes an action and the **guard** rules, using only facts in the state, correct it. The planner suggests; the guard has the final say.
- **Stall detection.** The checker fingerprints its issues; two fix rounds with the same fingerprint end the run as NEEDS_REVIEW.
- **Result.** A plain dict (see each agent below); status is COMPLETE, NEEDS_REVIEW or FAILED. The internal state is discarded.

```mermaid
flowchart LR
    S((START)) --> D[decide: caps, planner, guard]
    D -->|1st| LS[load_skills]
    LS --> D
    D -->|no artifact, or issues| GEN[generate]
    GEN -->|always| CHK[lint / validate]
    CHK --> D
    D -->|checker clean| FIN[finalize]
    FIN --> E((END))
```

The generate-check agents (sections 7 to 9) use exactly this graph; the RTL and testbench generate nodes first ask the knowledge service (sections 7 and 8). The run-and-judge agents (sections 10 and 11) replace load_skills/generate/check with load_project, run and analyze.

## 5. Shared data structures, exact JSON

These objects travel between agents. Every input state in sections 6 to 11 is built from them.

### 5.1 `spec` (made by the spec analyser, stored in the orchestrator's `spec`)

```json
{
  "status": "complete",
  "entity_name": "llr_demap16",
  "description": "16-QAM LLR demapper ...",
  "vhdl_version": "2008",
  "ports": [
    {"name": "aclk",         "direction": "input",  "width": "1",  "type": "std_logic"},
    {"name": "aresetn",      "direction": "input",  "width": "1",  "type": "std_logic"},
    {"name": "s_axis_tvalid","direction": "input",  "width": "1",  "type": "std_logic"},
    {"name": "s_axis_tdata", "direction": "input",  "width": "32", "type": "std_logic_vector"},
    {"name": "m_axis_tvalid","direction": "output", "width": "1",  "type": "std_logic"},
    {"name": "m_axis_tdata", "direction": "output", "width": "32", "type": "std_logic_vector"}
  ],
  "clock": {"required": true, "name": "aclk", "frequency_mhz": 100},
  "reset": {"required": true, "name": "aresetn", "type": "synchronous", "active": "low"},
  "behavior":    ["..."],
  "constraints": ["..."],
  "assumptions": ["..."],
  "ambiguities": []
}
```

`status` is `"complete"` or `"needs_clarification"`; `reset.type` is `"synchronous"`, `"asynchronous"` or `null`; `reset.active` is `"high"`, `"low"` or `null`. `vhdl_version` is `"93"` or `"2008"` (filled in by `agents/utils/vhdl_version.py` when the analyser did not set it).

### 5.2 `rtl` and `testbench` (made by the RTL and testbench agents)

```json
{"entity_name": "llr_demap16",    "code": "library ieee; ... end architecture;", "notes": ["..."]}
{"entity_name": "llr_demap16_tb", "code": "library ieee; ... end architecture;", "notes": ["..."]}
```

### 5.3 `lint` / `validation` (made by the checkers)

```json
{"compiler": "xvhdl", "issues": [{"code": "assignment_width", "detail": "line 42: ..."}]}
```

`compiler` is `null` when only the static checks could run (Vivado or the MCP servers unavailable); the RTL and testbench agents then add a `NOT_COMPILED` warning to their result. The test-vector validator returns `{"csv": {"inputs": "<path>", "outputs": "<path>"}, "num_vectors": 800, "columns": {"inputs": [...], "outputs": [...]}, "issues": [{"code", "detail"}]}` (at most 25 issues).

### 5.4 One `attempt_history` entry (written by `steps.record`)

```json
{
  "attempt": 1,
  "status": "COMPLETE",
  "error": null,
  "issues": [{"code": "...", "detail": "..."}],
  "likely_cause": null,
  "downstream": [ /* downstream notes, section 5.5; only when a later simulation blamed this attempt */ ],
  "human_note": "Run generate_rtl once more"   /* only after the retry-limit question */
}
```

`status` is the agent's own status (COMPLETE, NEEDS_REVIEW, FAILED, or WAITING_FOR_USER for the spec analyser). `issues` is the agent's remaining lint/validation issues, or the analysis `failures` for simulate/implement. `likely_cause` is set only on simulate/implement entries.

### 5.5 One downstream note (written by `blame.downstream_note`)

```json
{
  "stage": "simulate",
  "verdict": "fail",
  "failures": ["Error: beat 1 (input cycle 5): m_axis_tdata expected 1040 got 1024"],
  "summary": "two or three sentences from the analyst",
  "suggested_fix": "one concrete step",
  "fixed_rule": "FIXED RULE (not a guess): ...",
  "python_check": {"code": "...python...", "stdout": "CHECK beat=1 ..."},
  "failing_beats": [
    {
      "line": "Error: beat 1 (input cycle 5): m_axis_tdata expected 1040 got 1024",
      "beat": 1,
      "input_row":    {"cycle": "5", "aclk": "1", "aresetn": "1", "s_axis_tvalid": "1", "s_axis_tdata": "1114240"},
      "expected_row": {"cycle": "5", "m_axis_tvalid": "1", "m_axis_tdata": "1040"},
      "input_cycle": "5"
    }
  ],
  "log_excerpt": "Error: beat 1 ...\nError: beat 2 ...\n... [18 more error lines in the run record]",
  "inside_values": {
    "beats": [0, 1, 2, 62, 63, 64, 65],
    "how_to_read": "'chip' rows are the design's registers ...",
    "chip":  [ /* per beat: the design's loop registers (mu, e, v, acc, eta, y_*) read from work_proj/waves.vcd */ ],
    "model": [ /* per beat: the golden model's values from loop_trace.csv */ ],
    "first_difference": { /* the first beat and value where chip and model part */ }
  },
  "second_opinion": true
}
```

`fixed_rule`, `python_check` (code and stdout, each cut to 3,000 chars, only when the check ran OK), `failing_beats` (max 8 entries), `log_excerpt` (max 4,000 chars) and `inside_values` appear only when the analyst produced them. `inside_values.beats` holds at most 8 beats: 0 to 2 (the loop's first steps), the 2 beats before the first failing one up to it, and the next failing beats. It has `chip` only when the VCD was readable, `model` only when the golden model wrote `loop_trace.csv` (closed-loop designs), and is absent when neither exists. `second_opinion` appears only on a second-opinion note, whose `summary` then starts with "SECOND OPINION: ...". A fixed-cycle compare gives `"cycle": "17"` instead of `"beat"`; a decimating design adds `"input_row_note"`.

### 5.6 `test_vectors` (the whole test-vector agent result, stored as is)

```json
{
  "status": "COMPLETE",
  "requirement_id": "llr_demap16_T-09.15_D-06.11.2026",
  "attempt": 1,
  "run_dir": "C:/.../runs/test_vectors/llr_demap16_20261106_091500",
  "result": {
    "script": "gen_test_vectors.m",
    "input_csv": "test_vectors_in.csv",
    "output_csv": "test_vectors_out.csv",
    "input_columns":  ["cycle", "aclk", "aresetn", "s_axis_tvalid", "s_axis_tdata"],
    "output_columns": ["cycle", "m_axis_tvalid", "m_axis_tdata"],
    "num_vectors": 800,
    "scenarios": ["..."],
    "notes": ["..."]
  },
  "validation": {"csv": {"inputs": "...", "outputs": "..."}, "num_vectors": 800,
                 "columns": {"inputs": [...], "outputs": [...]}, "issues": []},
  "skills_used": ["matlab_golden_model_rules.md"],
  "iteration": 4, "decision_reason": "...", "warnings": [], "error": null
}
```

`write_project` reads `run_dir`, `result.input_csv` and `result.output_csv` from it when `status` is COMPLETE, and also copies `gen_test_vectors.m` and, when present, `loop_trace.csv` from the run folder into the project.

### 5.7 `analysis` (made by the simulation analyst; `simulation.analysis`)

```json
{
  "verdict": "fail",
  "likely_cause": "rtl",
  "failures": ["..."],
  "summary": "...",
  "suggested_fix": "...",
  "fixed_rule": "...",
  "python_check": {"status": "ok", "code": "...", "stdout": "...", "stderr": ""},
  "overridden_cause": "testbench",
  "failing_beats": [ /* as in 5.5 */ ],
  "log_excerpt": "...",
  "inside_values": { /* as in 5.5 */ }
}
```

`verdict` is `"pass"`, `"fail"` or `"error"`; `likely_cause` is `"rtl"`, `"testbench"`, `"test_vectors"`, `"spec"`, `"environment"` or `null`. `overridden_cause` records the LLM's cause when the one remaining code rule replaced it (section 10). The optional fields appear only when produced.

## 6. Spec analyser agent

Input state, exactly as `initial_state(request)` builds it:

```json
{
  "original_request": "Design a 16-QAM LLR demapper ...",
  "user_feedback": [],
  "spec": null,
  "issues": [],
  "suggestions": [],
  "answers_applied": 0,
  "issue_signature": null,
  "stall_count": 0,
  "status": "RUNNING",
  "pending_question": null,
  "iteration": 0,
  "last_action": null,
  "decision_reason": null,
  "error": null
}
```

On a resume, `user_feedback` gains the person's answer as a string and the graph continues from the checkpoint.

```mermaid
flowchart LR
    D[decide] --> G[generate_spec]
    G -->|always| EV[evaluate_spec]
    EV --> D
    D -->|issues remain| ASK[ask_user: interrupt]
    ASK -. WAITING_FOR_USER, session_id .-> O[orchestrator asks the human, resumes with the answer]
    O -. user_feedback += answer .-> D
    D -->|no issues| F[finalize_spec] --> E((END))
```

- **Guard rules.** Generate first when there is no spec or new answers are waiting; never finalize with issues (ask instead); a regeneration that changed nothing once turns into ask_user; an ask without a question gets one built from the issues.
- **Hand-over.** `tools.analyze_spec_with_user` runs the analyser, and while the result is WAITING_FOR_USER it asks the person through the UI and resumes the same session by `session_id`. Only this agent is checkpointed across calls, because it pauses.
- **Returns** `{"session_id", "status", "pending_question", "spec", "issues", "suggestions", "user_feedback", "iteration", "decision_reason", "error"}`; the orchestrator keeps `spec` (section 5.1).

## 7. RTL agent

Input state, exactly as `initial_state(spec, requirement_id, attempt, attempt_history, previous_rtl)` builds it:

```json
{
  "spec": { /* section 5.1 */ },
  "requirement_id": "llr_demap16_T-09.15_D-06.11.2026",
  "attempt": 2,
  "attempt_history": [ { /* section 5.4, with downstream notes from 5.5 */ } ],
  "previous_rtl": {"entity_name": "llr_demap16", "code": "...", "notes": ["..."]},

  "skills": {},
  "skills_loaded": false,
  "rtl": null,
  "lint": null,
  "knowledge": null,
  "lint_signature": null,
  "stall_count": 0,
  "status": "RUNNING",
  "iteration": 0,
  "last_action": null,
  "decision_reason": null,
  "warnings": [],
  "error": null
}
```

On a first call `requirement_id` is the run id, `attempt` is 1, `attempt_history` is `[]` and `previous_rtl` is `null`. When the agent is run on its own (API or tests) `requirement_id` is `null`.

**Skills.** `load_skills` reads `skills/RTL/*.md` for the spec's VHDL edition (the other edition's rulebook is skipped), then adds at most one worked example from `skills/RTL_EXAMPLES/` whose `applies_when:` line matches the spec (`rtl_examples.py`). Worked examples are switched off when `.env` sets `RTL_WORKED_EXAMPLES=off`, which is the current setting.

**Knowledge look-up.** Before every write (the first and every fix) `generate_rtl` hands the state to the knowledge service (`rtl_knowledge.knowledge_for`, client in `services/knowledge_client.py`, default `http://127.0.0.1:8001`, served by the sibling project `Agentic Hardware RAG`). The text sent is one request line (write / rewrite / "fix this compiler error: ..." / "fix the N problems") followed by `dto.knowledge_input_dto(state)` as JSON (spec, lint, rtl, run facts, rule file names only, attempt_history, previous_rtl), cut at 60,000 chars. One look-up gives one record:

```json
{"question": "Write the synthesizable VHDL-93 RTL of entity 'up_counter_4bit' from the specification (...)",
 "sent_chars": 2326,
 "found": [{"kind": "known_error" | "example" | "reference", "number": "3.2.2", "title": "...", "pages": "...", "text": "..."}],
 "seconds": 6.1,
 "error": null}
```

The record is stored in the state's `knowledge` field and emitted as a `knowledge` run event; it is **not** part of the agent's result. At most 20,000 chars are kept per kind. The service has 120 s to answer; when it is down, fails or is too slow, `error` is set, a "knowledge service not used: ..." warning is added and the write goes on without it.

What the generator LLM receives. The system prompt is the base prompt for the VHDL edition + the rule files (and worked example) + the retry rules on a retry + the fix addendum in a fix round + the revise rules on the first write of a retry + **last**, the knowledge text. The user message:

| Mode | When | User message JSON |
|---|---|---|
| First write | attempt 1, no draft yet | the `spec` object alone |
| Fix | this run's linter rejected the draft | `{"spec", "previous_code": <this run's rtl.code>, "lint_issues": [...]}` (+ `attempt_history` on a retry) |
| Revise | attempt ≥ 2, first write of the retry | `{"spec", "attempt_history": [...], "previous_code": <previous_rtl.code>}` |

When the answer is the code it was handed, unchanged, the generator re-asks once at temperature 0.2 as a fix request (`copy_guard.py`).

- **Graph** is the shared one: load_skills → generate_rtl → lint_rtl → decide → generate_rtl (fix) or finalize_rtl. Caps: `MAX_ITERATIONS` 10, `MAX_STALLED_FIXES` 2.
- **Guard rules.** Skills first and once; generate before anything else; lint before finalize; never finalize with lint issues (fix instead).
- **Checker** (`lint/rtl_linter.lint_rtl`), in this order: the static checks (forbidden constructs, declaration placement, balance, widths including function parameters and literals, multiple drivers, pipeline stage map and stage skips, valid/data length, constant valid, self-blocking advance, loop state, history chain and depth, valid without strobe, duplicate expressions, unscaled products, fixed-point alignment in `lint/rtl_fixed_point.py`, spec equations / polynomials / loop gains in `lint/rtl_equation_check.py`, packed field order); then xvhdl **and xelab** in the spec's edition; then, only when everything else is clean, the smoke dry run in xsim (`lint/rtl_smoke_check.py`). The agent's lint step adds `unchanged_on_retry` when a retry returned `previous_rtl` unchanged, and the `NOT_COMPILED` warning when `compiler` is `null`.
- **Returns** `{"status", "requirement_id", "attempt", "rtl", "lint", "skills_used", "iteration", "decision_reason", "warnings", "error"}`; the orchestrator keeps `rtl`.

## 8. Testbench agent

Input state, exactly as `initial_state(spec, rtl, requirement_id, attempt, attempt_history, previous_testbench)` builds it:

```json
{
  "spec": { /* section 5.1 */ },
  "rtl": {"entity_name": "llr_demap16", "code": "...", "notes": ["..."]},
  "requirement_id": "llr_demap16_T-09.15_D-06.11.2026",
  "attempt": 2,
  "attempt_history": [ { /* section 5.4 */ } ],
  "previous_testbench": {"entity_name": "llr_demap16_tb", "code": "...", "notes": ["..."]},

  "skills": {},
  "skills_loaded": false,
  "testbench": null,
  "lint": null,
  "knowledge": null,
  "lint_signature": null,
  "stall_count": 0,
  "status": "RUNNING",
  "iteration": 0,
  "last_action": null,
  "decision_reason": null,
  "warnings": [],
  "error": null
}
```

**Knowledge look-up.** The same as the RTL agent's (`testbench_knowledge.py` reuses its limits, cutting and text building): before every testbench write the state (spec, current testbench, its problems, the RTL it tests, earlier attempts) goes to the knowledge service, the record is kept in `knowledge` and emitted as a `knowledge` event, and a failure is a warning only.

What the generator LLM receives: always `{"spec", "rtl": {"entity_name", "code"}}`, plus `attempt_history` on a retry, plus `previous_code` and `lint_issues` in a fix round, or `previous_code` (the previous testbench) in a revise round. The RTL's `notes` are not passed. The knowledge text goes last in the system prompt, as for the RTL agent.

- **Graph and guard rules** are the same as the RTL agent's, with testbench nodes. Caps 10 and 2.
- **Fail fast.** `check_inputs` returns FAILED before the graph runs when `rtl.code` has no entity declaration.
- **Checker.** The testbench linter (streaming shape, compare order, CSV replay, mismatch cap, and the closed-loop compare rules in `lint/closed_loop_compare.py`), then xvhdl: the RTL in its own edition, the testbench as VHDL-2008. Errors found in the RTL are labelled `DUT:`, the testbench's own `testbench:`. `NOT_COMPILED` warning as for the RTL agent.
- **Returns** `{"status", "requirement_id", "attempt", "testbench", "lint", "skills_used", "iteration", "decision_reason", "warnings", "error"}`; the orchestrator keeps `testbench`.

## 9. Test-vector agent

Input state, exactly as `initial_state(spec, run_dir, requirement_id, attempt, attempt_history)` builds it. `run_dir` is `null` from the orchestrator and the agent names a fresh folder itself:

```json
{
  "spec": { /* section 5.1 */ },
  "run_dir": "C:/.../runs/test_vectors/llr_demap16_20261106_091500",
  "requirement_id": "llr_demap16_T-09.15_D-06.11.2026",
  "attempt": 1,
  "attempt_history": [],

  "skills": {},
  "skills_loaded": false,
  "result": null,
  "validation": null,
  "validation_signature": null,
  "stall_count": 0,
  "status": "RUNNING",
  "iteration": 0,
  "last_action": null,
  "decision_reason": null,
  "warnings": [],
  "error": null
}
```

What the generator LLM receives: the spec and the run folder, plus `attempt_history` on a retry, plus `previous_result` (section 5.6 `result`) and `validation_issues` in a fix round. No previous MATLAB script is handed back across orchestrator calls. This agent does not use the knowledge service.

- **Graph** is the shared one: load_skills → generate_vectors → validate_vectors → decide → fix or finalize. Caps 10 and 2.
- **Generator.** An inner tool-calling LLM (`test_vector_generator_agent/`) writes and runs a MATLAB golden model through the MATLAB MCP server with `generate_matlab_script`, `run_matlab_script` and `matlab_eval`. Per generate step: at most `MAX_AGENT_STEPS` = 30 LLM steps and `MAX_RUN_FAILURES` = 3 failed MATLAB runs (scripts and `matlab_eval` snippets count alike); the third failure ends the step with an error and the outer graph decides again.
- **MATLAB guard** (`matlab_guard.py`). Rejects a script before it runs when it lacks a finite-stimulus assert, a beat-count assert or field-range asserts, ignores a field's start bit, wraps a signed value with `mod`, reads past a list's end in a loop, indexes a fixed history with the running sample count, contains a self-contradicting assert, or is unchanged since / identical to a script that already crashed (`MAX_IDENTICAL_REJECTS` = 2). Before every run it deletes all CSVs in the run folder, so a crashed run cannot leave stale files; a crashed script is kept as `gen_test_vectors.failedN.m`. Closed-loop models also write `loop_trace.csv` (their loop values per output beat).
- **Checker** (`lint/test_vector_validator.py`, `lint/output_range_check.py`). File and row checks (`csv_missing`, `csv_empty`, `no_rows`, `ragged_row`, `row_count_mismatch`, `cycle_mismatch`, `no_cycle_column`, `column_order`, `port_column_missing`, `port_direction_unknown`, `non_integer`, `out_of_range`), handshake checks (`beat_during_reset`, `beat_while_blocked`, `no_output_beats`, `consecutive_output_beats`) and shape checks (`constant_input`, `constant_output`, `beat_rate_mismatch`, `saturated_output`), plus `matlab_run_failed`.
- **If the planner LLM is unreachable** the decide node falls back to a deterministic policy instead of failing.
- **Returns** the object in section 5.6; the orchestrator keeps it whole as `test_vectors`.

## 10. Simulation agent

Input state, exactly as `initial_state(project_dir, sim_time)` builds it:

```json
{
  "project_dir": "C:/.../projects/llr_demap16_T-09.15_D-06.11.2026",
  "sim_time": "10us",
  "project": null,
  "compile": null,
  "sim": null,
  "sim_runs": 0,
  "analysis": null,
  "status": "RUNNING",
  "iteration": 0,
  "last_action": null,
  "decision_reason": null,
  "warnings": [],
  "error": null
}
```

The working fields fill in as the graph runs:

```json
"project": {
  "name": "llr_demap16_T-09.15_D-06.11.2026",
  "dir": "C:/.../projects/llr_demap16_T-09.15_D-06.11.2026",
  "src_files": ["src/llr_demap16.vhd"],
  "tb_file": "tb/llr_demap16_tb.vhd",
  "top_entity": "llr_demap16_tb",
  "spec": { /* section 5.1, read from spec.json */ },
  "test_vectors": ["test_vectors_in.csv", "test_vectors_out.csv"],
  "test_vectors_in_csv":  "cycle,aclk,aresetn,s_axis_tvalid,s_axis_tdata\n...",
  "test_vectors_out_csv": "cycle,m_axis_tvalid,m_axis_tdata\n...",
  "loop_trace_csv": null,
  "testbench_code": "library ieee; ..."
},
"compile": {"status": "ok", "results": [{"status": "ok", "stdout": "...", "stderr": "...", "error_class": null}], "error_class": null},
"sim": {"status": "ok", "sim_passed": false, "sim_failed": true, "sim_output": "...xsim log...",
        "error_class": null, "sim_time": "10us", "outcome": "failed"},
"analysis": { /* section 5.7 */ }
```

`loop_trace_csv` holds the text of the project's `loop_trace.csv` when the golden model wrote one. `sim.outcome` is `passed`, `failed`, `no_marker` or `error`.

**Run length.** The first run uses `sim_time_for(project, sim_time)`: the longer of the requested time and one clock per input CSV row × 1.2 + 100 clocks. A rerun after `no_marker` doubles it. xsim records every signal of the design (`log_vcd /*/dut/*`) to `work_proj/waves.vcd`.

**Analyst.** First the deterministic verdict rules (pass marker, log cut at the size limit, mismatch flood). Otherwise the LLM analyst receives `{"spec", "testbench_code", "stage": "simulate" | "compile", "compile", "sim"}` with the logs trimmed (3,000 chars head + 6,000 tail), plus when they apply: `note` (mismatches stopped by the testbench's own cap; design depends on sample history), `fixed_rule_hint`, `failing_beats`, `inside_values` (section 5.5, read from `waves.vcd` and `loop_trace_csv` for the beats around the first failure), `python_check_allowed` and `python_check`. A Python check that decodes and recomputes the failing rows is allowed only when there are failing beats, no fixed rule fired, and the design's answer follows from one row (`depends_on_history` is false); at most `MAX_PYTHON_CHECKS` = 2 runs. A check's reading travels as `fixed_rule` but no longer overrides the verdict (since 2026-11-10). The only code rule that still replaces `likely_cause` is `forced_vector_cause`, which proves the test vectors wrong from the CSV files themselves (constant input, strobe never fires).

```mermaid
flowchart LR
    L[load_project] --> C[compile_design: xvhdl]
    C -->|ok| R[run_simulation: xsim, sim_time_for]
    C -->|compile error| AN[analyze_result]
    R -->|outcome| AN
    R -->|no_marker, at most 2 reruns, sim_time x2| R
    AN -->|verdict| F[finalize_simulation]
    F --> E((END))
```

Every arrow passes through `decide`, where the planner proposes and the guard corrects.

- **Guard rules.** Load once; compile once; no simulation after a compile error (analyse instead); simulate before analysing; rerun only when the run ended without a PASSED/FAILED marker and at most `MAX_SIM_RERUNS` = 2 times; analyse before finalising.
- **Status.** COMPLETE on a pass verdict; NEEDS_REVIEW on fail or error; FAILED on a tool or LLM exception.
- **Returns** `{"status", "project_dir", "project": {name, src_files, tb_file, top_entity, test_vectors}, "compile", "sim", "analysis", "verdict", "iteration", "decision_reason", "warnings", "error"}`; the orchestrator keeps it whole as `simulation` and feeds `analysis` to blame.

## 11. Implementation agent

Input state, exactly as `initial_state(project_dir, part)` builds it:

```json
{
  "project_dir": "C:/.../projects/llr_demap16_T-09.15_D-06.11.2026",
  "part": "xc7a35tcpg236-1",
  "project": null,
  "scripts": null,
  "batch": null,
  "metrics": null,
  "analysis": null,
  "status": "RUNNING",
  "iteration": 0,
  "last_action": null,
  "decision_reason": null,
  "warnings": [],
  "error": null
}
```

Working fields: `project` = `{name, dir, src_files, top_entity, spec, xdc_file}`; `scripts` = `{xdc, tcl, constraints, part, generated_xdc}`; `batch` = the Vivado batch result `{status, log_excerpt, reports_dir, error_class}`; `metrics` = numbers parsed from the reports (`wns_ns`, `lut_used`, ...); `analysis` = `{verdict, likely_cause, failures, summary, suggested_fix}`.

Graph: load_project → write_scripts → run_implementation → analyze_result → finalize_implementation. Guard rules: load once, write scripts once, **run once** (a Vivado run is minutes and deterministic), run before analysing, analyse before finalising. Cap 8 iterations. Returns `{"status", "project_dir", "part", "project", "scripts", "batch", "metrics", "analysis", "verdict", "iteration", "decision_reason", "warnings", "error"}`.

## 12. Blame and recall

When the simulation agent returns a fail or error verdict, `blame.apply_blame` maps `analysis.likely_cause` to the stage that made that artifact and appends a downstream note (section 5.5) to that stage's latest `attempt_history` entry.

```mermaid
flowchart LR
    SIM[simulate: analysis.likely_cause = rtl] -->|apply_blame| NOTE[downstream note on stages.generate_rtl.attempt_history, last entry]
    NOTE -->|next generate_rtl call| RTL[RTL agent, attempt N+1: attempt_history + previous_rtl]
    NOTE -.->|generate_testbench / generate_test_vectors meanwhile| BL[BLOCKED: blamed_helper_first]
    RTL -->|revised rtl| WP[write_project] --> SIM2[simulate again]
```

On the recall:

- The agent receives `attempt = N+1` and the full `attempt_history` including every note; its retry addendum explains the fields.
- The RTL agent receives `previous_rtl` and the testbench agent `previous_testbench`, as a separate input, so its planner cannot lint the old file, find it clean and finish unchanged.
- **Blamed helper first** (`guard.blamed_helper_first`). While the newest blame note sits on a helper that has not been re-run and still has a call left, the other two generate tools return BLOCKED and the manager is told to call the blamed one. Not blocked: the blamed helper itself; a helper that was told to re-check (second-opinion note or `human_note`); everything once the blamed helper is over its limit or the person has answered for it.
- **No simulation of unfinished RTL** (`guard.rtl_not_finished`). `simulate` returns BLOCKED while `generate_rtl`'s latest status is not COMPLETE. Exception (`same_rtl_new_inputs`): when the RTL's only open finding is `unchanged_on_retry` and the testbench or test vectors were re-made COMPLETE since the last simulation that really ran, the simulation runs.
- **Retry guard.** After 3 calls to one stage the orchestrator asks the human, listing each attempt's reason (cut to 300 chars). The answer becomes `human_note` on the latest attempt and the stage receives 2 more calls. Without a human the manager must stop.
- **Second opinion.** If a stage has been blamed twice and the failure persists, the other candidate stages receive a note with `second_opinion: true` and the manager is told to re-run them instead. A fixed rule, because the analyst can blame the same wrong stage repeatedly.
- `write_project`, `simulate` and `implement` are not retry-limited; they rerun whenever an input changed.

## 13. Isolation guarantees and open items

- An agent sees only its arguments: the spec, the artifacts it needs, its own history and its own previous output. It never sees another agent's history or the manager's chat. The knowledge service sees the RTL or testbench agent's state as JSON (section 7); nothing else leaves the process.
- The orchestrator keeps each agent's full answer in the `stages` record and the artifact in its field, so the UI can show every agent's own status and errors.
- Every LLM call, knowledge look-up and state change is traced to `observability/traces.db` with the stage name, the inputs handed over and the before/after state.

Open items:

- The test-vector agent's retry prompt (`prompts/test_vector/retry.prompty`) still does not explain the downstream note, so it receives the blame but does not act on it.
- The second-opinion note still copies the originally blamed agent's `suggested_fix` (`blame.second_opinion_note`); it should carry advice aimed at the receiving agent.
- The manager's tool message includes every evidence field, now `inside_values` too; if its prompt grows too large, trim them in `steps.record`, not in the note.
- The manager's reply length is not capped (`get_llm()` passes no `max_tokens`). `ask_again_when_empty` survives two runaway replies, but each one can still use the provider's 131,072-token maximum.
- `tools.analyze_spec_with_user` passes `result.get("suggested_answers")` to the human question, but the spec analyser never returns that key, so its questions always come without suggested answers.
- Only the RTL and testbench agents use the knowledge service; the test-vector agent and the simulation analyst do not.
