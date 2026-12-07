# Hardware Agent: demo video script

Two versions of the same 2:47 video, 1920×1080:

- `hardware-agent-demo-narrated.mp4` has a voice-over (Windows' built-in Zira voice) and captions.
- `hardware-agent-demo.mp4` has captions only, for narrating live. The lines below are timed to it.

The video shows the real web UI. The run on screen is a real orchestrator run recorded on 25 Nov 2026 (the 4-bit up counter, 306 s, `qwen/qwen3.8-27b`), replayed at a watchable pace through a small replay server; a label on screen says so. Nothing ran on the live server for the recording, and no LLM, Vivado or MATLAB calls were made.

Kept out of the video on purpose:

- Other runs. The run lists show only the generic counter runs, so no other design task appears.
- Prompts. Only tool rows and tool nodes are opened; no LLM row is opened, so no system prompt is shown.
- Local paths. Folder paths are shortened to `C:\hardware-agent\...` and the Windows user name is replaced.
- The "All LLM calls" tab and the Test vectors section (collapsed) are not opened.

| Time | Scene | Line |
|---|---|---|
| 0:00 | Title | Hardware Agent is an AI assistant for digital circuit design. Describe the circuit you need in plain words, and a team of AI agents writes the design, tests it, and checks that it fits on a real chip. |
| 0:15 | 1 · Requirement | Start in the Agents tab, with the orchestrator selected. Type the requirement: a 4-bit up counter with a 100 MHz clock, a reset and an enable. |
| 0:30 | 2 · Run | One click starts the whole flow. The orchestrator is a language model that calls the other agents as tools, and decides from each result what to run next. |
| 0:41 | 2 · Run | First the spec analyzer turns the sentence into a structured specification. Then the RTL agent writes the VHDL, and checks it with a linter and the real Xilinx compiler. |
| 0:53 | 2 · Run | The testbench agent writes a self-checking test program, and the test vector agent builds a golden model in MATLAB to produce the expected answers. |
| 1:03 | 2 · Run | The simulation agent runs the design in the Vivado simulator. The implementation agent then places and routes it, and reads the timing and utilization reports. |
| 1:16 | 3 · Timeline | Every row in the timeline is one step. Click a row to open it in full: here, what the Vivado simulator returned, ending in simulation passed. |
| 1:29 | 4 · Result | At the end, the orchestrator reports what was produced: the specification, the chip code, the test program, the test vectors and a project folder. |
| 1:46 | 4 · Result | Each stage keeps its evidence. Here the simulation passed, and the layout met timing with 8.6 ns to spare, using four flip-flops and two lookup tables. |
| 1:58 | 5 · Errors report | A report written for the FPGA engineer lists every problem a run recorded, step by step, and exports to PDF. This run has no open errors. |
| 2:10 | 6 · Observability | The Observability tab shows the same run as a trace: the orchestrator, each agent it called, and every model and tool call, with timing and token counts. |
| 2:26 | Closing | Hardware Agent: LangGraph and LangChain for the agents, MCP servers for Vivado and MATLAB, a local or hosted language model, and a FastAPI web interface. Rule-based checks, not just the model's opinion, decide when each step is done. |
