# Hardware Agent: how the agents' memory is managed

*Status as of 2026-11-26 (previous edition 2026-11-09). Companion to `state_handover.md`, which describes the state objects themselves. This document describes what each agent remembers, for how long, where it is kept, and what it is deliberately not allowed to remember.*

**Changed since 2026-11-09:** the RTL and testbench agents now retrieve text from an external knowledge service before every write (new layer, section 6.2), so "no retrieval" no longer holds; the RTL agent can be shown one worked example (section 6.1, currently switched off); the simulation analyst reads the design's own registers from the waveform file (section 2); the manager re-asks an empty reply (section 4.2); helper warnings are kept in the run (section 4.1). Line references and row counts are updated.

## 1. Summary

The system has no learned long-term memory. Nothing an agent experiences in one run is written anywhere that an agent reads in a later run. Memory is split into six layers with different lifetimes; the long-term layers are maintained by people, not by the agents. One long-term layer, the knowledge service, lives outside this repository and is only read from here.

| Layer | Memory type | Lifetime | Where it lives | Who reads it |
|---|---|---|---|---|
| Prompt context | working memory | one LLM call | the messages list built for that call | the LLM |
| Agent state | short-term episodic | one agent call (one `run_*` invocation) | LangGraph `TypedDict` state, in process | the agent's nodes, planner and writer LLM |
| Orchestrator state + chat | run-level episodic | one orchestrator run | `OrchestratorState` and the `messages` list, in process | the manager LLM, the guard, blame |
| Durable records | long-term episodic | forever | `observability/traces.db`, `checkpoints/*.db`, `projects/<name>/`, `runs/` | people, the web UI, resume logic. Never an agent at decision time |
| Rules and checkers | semantic + procedural | forever, edited by hand | `skills/*.md`, `prompts/*.py`, the deterministic linters, validators, guards and analyst rules | every agent, on every run |
| Knowledge service | semantic, retrieved | forever, maintained in the sibling project `Agentic Hardware RAG` | an HTTP service, default `http://127.0.0.1:8001` | the RTL and testbench agents, before every write |

```mermaid
flowchart TB
    subgraph longterm[Long-term, hand-maintained]
        SK[skills/*.md rule files + RTL_EXAMPLES]
        PR[prompts/*.py system prompts]
        CH[deterministic checkers and guards]
    end
    subgraph external[Long-term, outside this repo]
        KS[knowledge service: known errors, earlier designs, reference sections]
    end
    subgraph run[One orchestrator run, in memory]
        OS[OrchestratorState: artifacts, stages, attempt_history, downstream notes, warnings]
        MSG[Manager chat: HumanMessage + ToolMessages]
    end
    subgraph call[One agent call, in memory]
        AS[Agent state: attempt_history, previous_*, lint, knowledge, stall_count]
        LLM[LLM call: system prompt + skills + knowledge text + payload]
    end
    subgraph durable[Durable records, write-only for agents]
        TR[traces.db: agent_runs, agent_events, llm_calls, tool_calls]
        CK[checkpoints: spec_analyzer.db]
        PJ[projects/<name>/ + history/, runs/test_vectors/]
    end
    SK --> LLM
    PR --> LLM
    CH --> AS
    AS -->|state as JSON| KS
    KS -->|found text| AS
    OS -->|inputs| AS
    AS -->|result dict| OS
    OS --> MSG
    AS --> LLM
    run --> TR
    call --> TR
    OS --> PJ
    AS --> PJ
    PJ -.->|read back by simulation and implementation agents only| AS
```

## 2. Working memory: what one LLM call sees

Every LLM call is stateless. The code rebuilds the full message list each time; the model keeps nothing between calls. Each agent has two LLM roles with different views.

| Role | Sees | Does not see |
|---|---|---|
| Writer (generator) | system prompt + rule files (section 6) + for RTL/testbench, the knowledge text found for this write (last in the system prompt) + spec + feedback (`attempt_history`, `previous_code`, `lint_issues`) | other agents' states, earlier runs |
| Planner (decider) | a compact picture of the run: `spec`, `skills_loaded`, `skill_names`, `has_rtl`, `lint`, `iteration`, `max_iterations` (`rtl_agent/dto.py:decider_input_dto`) | the code itself, the chat, any log |
| Manager (orchestrator) | its system prompt + a rebuilt status board + the whole chat of tool answers | agent-internal state, skills, knowledge look-ups |
| Simulation analyst | spec, testbench code, failing beats (max 8), log head 3,000 chars + tail 6,000 chars, `inside_values` (the design's registers from `work_proj/waves.vcd` next to the golden model's `loop_trace.csv`, for the beats around the first failure), python check output (4,000 chars) | the full log, the RTL source |

The planner deliberately never receives code. The manager deliberately never receives code inside the status board; code reaches it only as tool answers already in the chat (`orchestrator_agent/status_board.py`).

## 3. Short-term episodic memory inside one agent call

Each agent's LangGraph state is created fresh by `initial_state(...)` and discarded when the graph ends. Five agents compile their graph with no checkpointer (`rtl_agent.py:47`, `testbench_agent.py:50`, `test_vector_agent.py:46`, `simulation_agent.py:47`, `implementation_agent.py:46`), so a process restart loses the call entirely. Within the call the state remembers:

| Field group | Example fields | What it remembers |
|---|---|---|
| Its own drafts | `rtl`, `testbench`, `test_vectors`, `lint`, `validation` | the current draft and the checker's verdict on it |
| Fix loop | `previous_code`, `lint_issues` (passed to the writer) | the draft the checker rejected and why, so the writer repairs it rather than restarting |
| Knowledge look-up | `knowledge` (RTL and testbench agents) | the last look-up record: request line, characters sent, what was found, seconds, error. Overwritten on every write and **not** returned to the orchestrator; each look-up is also a `knowledge` run event |
| Stall detection | `lint_signature` / `validation_signature`, `stall_count` | the fingerprint of the last issue list; two unchanged repairs end the call (`MAX_STALLED_FIXES = 2`) |
| Hand-over from earlier calls | `attempt`, `attempt_history`, `previous_rtl` / `previous_testbench` | what the orchestrator learned from this agent's earlier calls in the same run (section 4) |
| Budget | `iteration`, `MAX_ITERATIONS = 10` (8 for implementation) | how many planner decisions are left |

The test-vector agent holds extra short-term memory: a single MATLAB process kept alive for the whole agent call (`matlab_session.py`). Every attempt's script runs inside it, so MATLAB's two-minute boot is paid once. Before each run every CSV in the run folder is deleted, so a crashed run cannot leave the previous run's files behind. Each script that crashes is copied to `runs/test_vectors/<run>/gen_test_vectors.failedN.m` before the next attempt overwrites the file, a guard rejects a resend of a script identical to one that already crashed (`MAX_IDENTICAL_REJECTS = 2`), and one generate step allows 3 failed MATLAB runs (`MAX_RUN_FAILURES`, scripts and `matlab_eval` snippets counted together) and 30 LLM steps (`MAX_AGENT_STEPS`).

## 4. Run-level episodic memory in the orchestrator

The orchestrator remembers across agent calls within one run, and this is the only place where one agent's experience reaches another agent.

### 4.1 Structured memory: `stages[...]` and `warnings`

Every agent call appends one entry to `stages[tool].attempt_history`: `{attempt, status, error, issues, likely_cause, downstream?, human_note?}`. On the next call of the same agent the whole list is handed over as `attempt_history`, together with the last delivered artifact as `previous_rtl` / `previous_testbench`. The writer prompt then switches to revise mode and receives the old code as `previous_code`.

Blame is written into this memory by `blame.apply_blame`: when a simulation fails, the analyst's `likely_cause` selects a stage and a `downstream` note is appended to that stage's latest entry. The note carries the analyst's `summary` and `suggested_fix`, a `fixed_rule` when a deterministic rule fired, the `python_check` code and output, up to 8 `failing_beats` rows, up to 4,000 characters of `log_excerpt`, and `inside_values` when the analyst produced them. When the same stage has been blamed `MAX_RETRIES_PER_STAGE = 2` times, a `second_opinion` note goes to the other candidate stages as well.

The same notes drive two blocking rules (`guard.py`): `blamed_helper_first` refuses to re-make another artifact while the blamed helper has an unanswered note and a call left, and `rtl_not_finished` refuses to simulate an RTL whose latest status is not COMPLETE (except when only `unchanged_on_retry` is open and the testbench or test vectors were re-made since the last simulation). Both read the memory and write nothing.

`warnings` collects every new warning string an agent returns (for example "RTL NOT compiled: ..." or "knowledge service not used: ..."), each once, in arrival order (`steps.record`).

### 4.2 Conversational memory: the `messages` list

The manager is a LangChain `create_agent` loop. Its chat starts with one `HumanMessage` (the requirement) and grows by one `ToolMessage` per tool call, containing the agent's full result as JSON (`steps.py:59`), or a BLOCKED / RETRY_LIMIT answer. The chat is never summarised or trimmed. Two things limit its growth:

- the hard budget of `MAX_ITERATIONS = 25` tool calls, enforced by the LangGraph recursion limit of 2 × 25 + 1;
- the status board, rebuilt before every manager call from `stages`, which keeps the manager's picture of the run current without re-reading old tool answers. Each error is cut to 120 characters there.

An empty manager reply (no text, no tool call) is discarded and the same request is sent again, up to 2 times (`empty_reply.py`); discarded replies never enter the chat, but each one is a row in `llm_calls`.

The orchestrator graph has no checkpointer. A pending human question lives in a process-local dict (`human_input.py`), so a server restart loses the run and the question.

### 4.3 Human memory

When a stage has used its three calls, the guard asks the person. Their answer is stored in the latest `attempt_history` entry as `human_note` and the stage's `retry_limit` is raised by 2 (`guard.py:104-110`). The note travels to the agent on its next call like any other history entry, and it also releases the `blamed_helper_first` block for that stage.

## 5. Durable records: long-term episodic memory that agents never read

Everything below survives restarts and is written on every run. None of it is consulted by any agent at decision time; it exists for people, the UI and resume. Row counts are from 2026-11-26.

| Store | Tables / layout | Written by | Read by |
|---|---|---|---|
| `observability/traces.db` (about 3 GB) | `agent_runs` (339 rows), `agent_events` (121,995, of which 69 `knowledge`), `llm_calls` (18,740), `tool_calls` (29,680), legacy `traces` (103,445), `steps` (85) | `AgentRunRecorder`, a LangChain callback injected by `observe_run(...)`; the orchestrator adds `agent_input`, `agent_output` and `state` snapshots (`tracing.py`); the RTL and testbench agents add one `knowledge` event per look-up | web UI, Streamlit, people debugging a run |
| `checkpoints/spec_analyzer.db` | LangGraph `checkpoints`, `writes` (2,133 / 11,148 rows) | `SqliteSaver`, one row per node step, keyed by `thread_id` = session id | `resume(session_id, answer)` to continue a session that is waiting for the user |
| `projects/<name>/` | `spec.json`, `src/*.vhd`, `tb/*.vhd`, `test_vectors_*.csv`, `gen_test_vectors.m`, `loop_trace.csv` (closed loops only), `work_proj/` (xsim output, including `waves.vcd`), `history/<src|tb>_<file>_<HHMMSS>.vhd` | `project_writer`, which copies any overwritten `.vhd` into `history/` first; xsim writes `work_proj/` | simulation and implementation agents load the current files; the simulation analyst reads `waves.vcd` and `loop_trace.csv` in the same call that wrote them; `history/` is for people |
| `runs/test_vectors/<run>/` | `gen_test_vectors.m`, `gen_test_vectors.failedN.m`, the CSVs | the test-vector agent and its MATLAB guard | `write_project` (copies the CSVs, script and loop trace into the project); people |

Every `llm_calls` row stores the full input message list, the output, token counts and a `prompt_version`: an 8-character hash of the system prompt, so runs can be compared across prompt edits. Tool payloads are stored whole up to 300,000 characters (`FULL_PAYLOAD_LIMIT`); beyond that the head and the last 20,000 characters (`PAYLOAD_TAIL`) are kept, where a testbench prints its result marker. A reply's finish reason and any unparsed tool calls are not stored.

Only the spec analyser is checkpointed, because it is the one agent that pauses for a human mid-graph (`interrupt()` in `ask_user_node`). Its state keeps `user_feedback` as a growing list of answers and `answers_applied` as the count already used by the generator, so a resumed session knows which answers are new.

## 6. Semantic memory: what the agents know

### 6.1 Rule files and worked examples (this repository)

Rule files are loaded whole on every call and placed in the system prompt.

| Agent | Knowledge source | Selection rule |
|---|---|---|
| RTL | `skills/RTL/*.md` (6 files: language rules, 93 and 2008 design rules, Vivado guidelines, pipeline stage map, streaming datapath recipe) | `skill_matches_version(name, version)`: the file for the other VHDL version is skipped, the rest are loaded (`rtl_agent.py:77`) |
| RTL, worked example | `skills/RTL_EXAMPLES/*.md` (2 files: complex FIR equalizer, timing recovery with Farrow and Gardner) | at most one, the file whose first line `applies_when: ...` matches the spec (`rtl_examples.py`); none at all while `.env` has `RTL_WORKED_EXAMPLES=off`, the current setting |
| Testbench | `skills/TESTBENCH/vhdl_2008_testbench_rules.md` | all files |
| Test vectors | `skills/TEST_VECTOR/matlab_golden_model_rules.md` | all files |
| Spec analyser, simulation, implementation | system prompt only | none |

Files are read through the file-server MCP, not `open()`, so every read appears as a tool call in the run record (`agents/utils/skill_loader.py`). A load failure is a warning, not a failure: the agent continues with `skills = {}`. The loaded text is appended to the system prompt under one heading per file. The planner is told only the file names (`skill_names`).

The spec itself is the shared factual memory of a run. It is handed to every agent unchanged and written to `projects/<name>/spec.json`.

### 6.2 The knowledge service (retrieved, outside this repository)

Before every write, the first one and every fix, the RTL and testbench agents send their state to the knowledge service (`rtl_knowledge.py`, `testbench_knowledge.py`, client `services/knowledge_client.py`). The service runs from the sibling project `Agentic Hardware RAG` and returns original text it found, in three kinds:

| Kind | Service field | Content |
|---|---|---|
| `known_error` | `errors_read` | tool messages seen before, each with its cause and fix |
| `example` | `examples_read` | source files of the team's earlier designs |
| `reference` | `sections_read` | sections of IEEE 1076-2000/2008 and the AMD user guides |

What is sent: one request line saying what the agent is about to do (for a compiler error, the error text itself), then the agent's state as JSON with the rule files by name only, cut at 60,000 characters. What comes back is cut to 20,000 characters per kind and added last to the writer's system prompt. The look-up has 120 seconds; when the service is down, fails or is too slow, the write goes on without it and the agent adds a "knowledge service not used: ..." warning. This repository never writes to the service, so a run's own mistakes do not reach it.

## 7. Procedural memory: lessons encoded as code

The project's learning loop is manual: a failed run is diagnosed from `traces.db`, and the lesson is written into one of three places. The agents then apply it on every later run without needing to remember the incident.

| Where the lesson goes | Examples | Effect at run time |
|---|---|---|
| Rule file (`skills/`) | product widths as named constants, one process per pipeline stage, closed loops on real values, sample-history indexing, the closed-loop trace the golden model writes | the writer LLM reads it as an instruction |
| Deterministic checker | RTL linter (widths, loop state, history depth, fixed-point alignment, spec equations and loop gains, packed field order, xelab), testbench linter (closed-loop compare), vector validator (`constant_input`, `beat_rate_mismatch`, `consecutive_output_beats`, `saturated_output`), MATLAB guard (`loop_index_overruns`, `missing_beat_count_assert`, contradicting asserts) | the draft is rejected with a `fix` text before it leaves the agent |
| Analyst rule | `fixed_rule_hint`, `forced_vector_cause`, `python_check`, `mismatches_capped`, `depends_on_history`, `inside_values` | the verdict is decided by code when the pattern is recognised, and the exact rule text and evidence travel to the blamed agent word for word; since 2026-11-10 only `forced_vector_cause` may override the analyst's blame |

Guards are the procedural memory of the planners and the manager: deterministic rules that override an LLM's choice (no finalize while issues remain, a question must be present for `ask_user`, iteration and stall caps, blamed helper first, no simulation of unfinished RTL). They apply the same way on every call.

## 8. Forgetting: the caps that keep memory small

| Boundary | Cap | Reason |
|---|---|---|
| Blame note to the recalled agent | 8 failing rows, 4,000 chars of log, 3,000 chars each of python check code and output, 20 error lines | enough to see the pattern, small enough for the writer prompt |
| Inside values | at most 8 beats per side: beats 0 to 2, the 2 beats before the first failure up to it, and the next failing beats | shows how the loop started and where the design and the model part, not the whole run |
| Analyst log | 3,000 chars head + 6,000 chars tail | the result marker and totals are at the end |
| Knowledge look-up | 60,000 chars sent, 20,000 chars kept per kind (3 kinds), 120 s | the service's request limit; one example's spec and RTL fit in one kind |
| Status board | 120 chars per error | the board is appended to every manager call |
| Human question | 300 chars per attempt reason | one readable question |
| Stored tool payload | 300,000 chars, else head + 20,000-char tail | the UI shows the whole xsim log |
| Decider input | no code at all | the planner judges progress, not design |
| Agent call budget | 10 planner decisions (8 for implementation), 2 stalled fixes | ends loops that do not converge |
| MATLAB per generate step | 3 failed runs, 30 LLM steps | stops a golden model that keeps crashing |
| Manager budget | 25 tool calls, 3 calls per artifact stage, 2 re-asks of an empty reply | bounds the chat and the cost |
| Manager reply length | none | open item: a runaway reply can use the provider's 131,072-token maximum |

## 9. What is not there

- **No automatic cross-run memory.** A new run of the same requirement starts from an empty state; it does not look at `projects/` or `traces.db`. Two runs of the same design on the same day cannot learn from each other except through a person editing the rule files, or through earlier designs a person has added to the knowledge service.
- **Retrieval only for the RTL and testbench writers.** The test-vector agent, the simulation analyst, the planners and the manager get no knowledge look-up. The rule files are still loaded whole, not searched.
- **No chat compaction.** The manager's `messages` list grows until the run ends. The budget bounds it, not a summariser.
- **Checkpointing only where a human pause exists.** The orchestrator and the five worker agents are not resumable after a restart.
- **Observability is write-only for agents.** `llm_calls` and `tool_calls` are the richest record in the system and no agent consults them.

Candidate next steps, in order of value: a per-requirement summary of past runs handed to the manager as a tool answer; a knowledge look-up for the test-vector agent and the simulation analyst; a reply-length cap for the manager; trimming or summarising old `ToolMessage`s once the chat passes a token threshold; a checkpointer for the orchestrator so a stopped run can be resumed with its `stages` intact.
