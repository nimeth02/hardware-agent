// server/static/app.js — tiny vanilla-JS UI: agent lab, observability viewer

function $(sel) { return document.querySelector(sel); }
function $all(sel) { return document.querySelectorAll(sel); }

function escapeHtml(str) {
  const div = document.createElement("div");
  div.textContent = str ?? "";
  return div.innerHTML;
}

function renderSuggestions(listSel, suggestions) {
  const list = $(listSel);
  list.innerHTML = "";
  const items = suggestions || [];
  if (items.length === 0) {
    const li = document.createElement("li");
    li.className = "empty";
    li.textContent = "No issues found — spec looks structurally complete.";
    list.appendChild(li);
    return;
  }
  items.forEach((s) => {
    const li = document.createElement("li");
    li.textContent = s;
    list.appendChild(li);
  });
}

function formatMs(ms) {
  return ms >= 1000 ? `${(ms / 1000).toFixed(2)} s` : `${Math.round(ms)} ms`;
}

function fillLintList(list, lint) {
  list.innerHTML = "";
  const issues = (lint && lint.issues) || [];
  const via = lint && lint.compiler ? `static checks + ${lint.compiler}` : "static checks only";
  if (issues.length === 0) {
    const li = document.createElement("li");
    li.className = "empty";
    li.textContent = `No lint issues (${via}).`;
    list.appendChild(li);
    return;
  }
  issues.forEach((i) => {
    const li = document.createElement("li");
    li.textContent = `[${i.code}] ${i.detail}`;
    list.appendChild(li);
  });
}

// ── Tabs ─────────────────────────────────────────────────────────────
$all("header .tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    $all("header .tab-btn").forEach((b) => b.classList.remove("active"));
    $all("main > .tab").forEach((t) => t.classList.remove("active"));
    btn.classList.add("active");
    $(`#tab-${btn.dataset.tab}`).classList.add("active");
    if (btn.dataset.tab === "observability") initObsTab();
    if (btn.dataset.tab === "agents") initAgentsTab();
  });
});

// ── Agents tab (single-agent lab) ─────────────────────────────────────
let agentsLoaded = false;
let agentCatalog = [];

// Sub-navigation inside the Agents tab: "Run" (input + current run) and
// "Previous runs" (history). Opening a run from history jumps back to Run.
function showAgentsView(name) {
  $all(".subnav .tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.subtab === name));
  $all("#tab-agents .subtab").forEach((v) => v.classList.toggle("active", v.id === `agents-view-${name}`));
  if (name === "history") loadAgentRuns();
}
$all(".subnav .tab-btn").forEach((btn) => btn.addEventListener("click", () => showAgentsView(btn.dataset.subtab)));

async function initAgentsTab() {
  if (agentsLoaded) return;
  agentsLoaded = true;
  agentCatalog = await (await fetch("/api/agents")).json();
  const sel = $("#agent-select");
  agentCatalog.forEach((a) => {
    const opt = document.createElement("option");
    opt.value = a.name;
    opt.textContent = `${a.name} v${a.version}`;
    sel.appendChild(opt);
  });
  sel.addEventListener("change", onAgentChange);
  onAgentChange();
}

// xsim's `run <time>` wants a plain decimal plus unit ("10us", "2.5 ms");
// anything else (scientific notation, bare numbers) hangs the simulator.
// Same pattern as the server (app.py) and the Vivado MCP server.
const SIM_TIME_RE = /^\s*\d+(\.\d+)?\s*(fs|ps|ns|us|ms|s)\s*$/i;
const SIM_TIME_HINT = "sim_time must be a decimal number followed by fs/ps/ns/us/ms/s, e.g. 10us or 2.5ms";
function simTimeError(input) {
  if (!input || typeof input !== "object" || !("sim_time" in input)) return null;
  const v = input.sim_time;
  if (v == null || v === "") return null;  // the agent applies its default (10us)
  return typeof v === "string" && SIM_TIME_RE.test(v) ? null : `Invalid sim_time ${JSON.stringify(v)}: ${SIM_TIME_HINT}.`;
}

function onAgentChange() {
  const a = agentCatalog.find((x) => x.name === $("#agent-select").value);
  if (!a) return;
  $("#agent-desc").textContent = a.description;
  const template = { ...(a.input_template || {}) };
  if ("sim_time" in template && !template.sim_time) template.sim_time = "10us";
  $("#agent-input").value = JSON.stringify(template, null, 2);
  $("#agent-input-hint").textContent = "sim_time" in template ? `${SIM_TIME_HINT} (default 10us).` : "";
  // "Fill from latest runs" only makes sense when the template has a field an
  // upstream agent produces (spec / rtl / testbench).
  const fillable = Object.keys(PRODUCERS).some((k) => k in (a.input_template || {}));
  $("#agent-fill-btn").classList.toggle("hidden", !fillable);
  renderAgentExamples(a);
  loadAgentRuns();
}

// Whole-input examples for agents whose input is not free text: a chip
// replaces the JSON input with the example object.
const AGENT_EXAMPLES = {
  simulation_agent: [
    { label: "counter4 project (10us)", input: { project: "counter4", sim_time: "10us" } },
  ],
  implementation_agent: [
    { label: "counter4 project (xc7a35tcpg236-1)", input: { project: "counter4", part: "xc7a35tcpg236-1" } },
  ],
  orchestrator: [
    { label: "4-bit up counter (full flow)", input: { requirement_text: "4-bit up counter: clk 100 MHz, rst active-high synchronous, en input, count output, wraps from 15 to 0." } },
  ],
};

// Example requirements for agents that take free text (spec_text): a chip
// fills that field of the JSON input, keeping the rest of the template.
function renderAgentExamples(agent) {
  const row = $("#agent-examples-row");
  row.innerHTML = "";
  (AGENT_EXAMPLES[agent.name] || []).forEach((ex) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "example-btn";
    btn.textContent = ex.label;
    btn.addEventListener("click", () => {
      $("#agent-input").value = JSON.stringify(ex.input, null, 2);
    });
    row.appendChild(btn);
  });
  if (!("spec_text" in agent.input_template)) return;
  EXAMPLE_SPECS.forEach((ex) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "example-btn";
    btn.textContent = ex.label;
    btn.addEventListener("click", () => {
      $("#agent-input").value = JSON.stringify({ ...agent.input_template, spec_text: ex.text }, null, 2);
    });
    row.appendChild(btn);
  });
}

// ── Chaining agents: feed one agent's result into another's input ─────
// Input keys that are produced by an upstream agent, and the result status
// values under which the produced value is usable.
const PRODUCERS = {
  spec: { agent: "spec_analyzer", statuses: ["COMPLETE"] },
  rtl: { agent: "rtl_agent", statuses: ["COMPLETE", "NEEDS_REVIEW"] },
  testbench: { agent: "testbench_agent", statuses: ["COMPLETE", "NEEDS_REVIEW"] },
};

function producedValue(run, key) {
  const fr = run && run.final_result;
  const p = PRODUCERS[key];
  if (!p || !fr || typeof fr !== "object" || run.agent_name !== p.agent) return undefined;
  if (!p.statuses.includes(fr.status) || fr[key] == null) return undefined;
  return fr[key];
}

function runLabel(run) {
  return `run ${run.id.slice(0, 8)} (${new Date(run.started_at * 1000).toLocaleString()})`;
}

// Name of the single string field of an agent's template (orchestrator ->
// requirement_text, spec_analyzer -> spec_text), or null when the agent
// takes a richer input.
function plainTextField(agent) {
  const keys = Object.keys((agent && agent.input_template) || {});
  return keys.length === 1 && typeof agent.input_template[keys[0]] === "string" ? keys[0] : null;
}

// Parse the input box for `agent`. Valid JSON is used as-is; anything else
// is wrapped into the agent's single text field when it has one. Returns
// { input } or { error }.
function parseAgentInput(agent) {
  const raw = $("#agent-input").value;
  try {
    return { input: JSON.parse(raw) };
  } catch (err) {
    const field = plainTextField(agent);
    const text = raw.trim();
    if (field && text) return { input: { ...agent.input_template, [field]: text } };
    if (field) return { error: `Input is empty: type the requirement text for ${agent.name}.` };
    const fields = Object.keys((agent && agent.input_template) || {}).join(", ");
    const textAgents = agentCatalog.filter(plainTextField).map((a) => a.name).join(", ");
    return {
      error: `Input must be JSON with fields: ${fields || "(none)"} — or pick an agent that takes plain text (${textAgents}). JSON error: ${err.message}`,
    };
  }
}

// Current textarea input if usable (JSON object or wrapped plain text), else
// the selected agent's template.
function currentAgentInput() {
  const a = agentCatalog.find((x) => x.name === $("#agent-select").value);
  const v = parseAgentInput(a).input;
  if (v && typeof v === "object" && !Array.isArray(v)) return v;
  return a ? { ...a.input_template } : {};
}

// Latest run of the producer whose final_result carries `key` with an
// acceptable status; null when none of the recent runs qualifies.
async function findLatestProduced(key) {
  const p = PRODUCERS[key];
  const runs = await (await fetch(`/api/agent-runs?agent_name=${encodeURIComponent(p.agent)}&limit=20`)).json();
  for (const r of runs) {
    const res = await fetch(`/api/agent-runs/${r.id}`);
    if (!res.ok) continue;
    const run = await res.json();
    const value = producedValue(run, key);
    if (value !== undefined) return { run, value };
  }
  return null;
}

$("#agent-fill-btn").addEventListener("click", async () => {
  const status = $("#agent-run-status");
  const btn = $("#agent-fill-btn");
  status.classList.remove("error");
  const input = currentAgentInput();
  const keys = Object.keys(PRODUCERS).filter((k) => k in input);
  if (!keys.length) {
    status.textContent = "This input has no spec / rtl / testbench field to fill.";
    return;
  }
  status.textContent = `Looking up latest ${keys.join(", ")}...`;
  btn.disabled = true;
  const filled = [];
  const missing = [];
  try {
    for (const key of keys) {
      const hit = await findLatestProduced(key);
      if (hit) {
        input[key] = hit.value;
        filled.push(`${key} from ${runLabel(hit.run)}`);
      } else {
        missing.push(`${key} (no ${PRODUCERS[key].agent} run with a usable result)`);
      }
    }
    $("#agent-input").value = JSON.stringify(input, null, 2);
    status.textContent = (filled.length ? `Filled ${filled.join("; ")}.` : "Nothing filled.") +
      (missing.length ? ` Not found: ${missing.join("; ")}.` : "");
    status.classList.toggle("error", filled.length === 0);
  } catch (err) {
    status.textContent = `Error: ${err.message}`;
    status.classList.add("error");
  } finally {
    btn.disabled = false;
  }
});

// On a displayed producer run: one "Use as input for <agent>" button per
// agent whose template takes the produced key.
function renderUseAsInput(run) {
  const row = $("#agent-use-row");
  row.innerHTML = "";
  const key = Object.keys(PRODUCERS).find((k) => PRODUCERS[k].agent === run.agent_name);
  const value = key ? producedValue(run, key) : undefined;
  const consumers = value === undefined ? [] : agentCatalog.filter((a) => a.input_template && key in a.input_template);
  if (!consumers.length) { row.classList.add("hidden"); return; }
  consumers.forEach((a) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "example-btn";
    btn.textContent = `Use as input for ${a.name}`;
    btn.addEventListener("click", () => {
      const sel = $("#agent-select");
      if (sel.value !== a.name) {
        sel.value = a.name;
        sel.dispatchEvent(new Event("change"));
      }
      const input = currentAgentInput();
      input[key] = value;
      $("#agent-input").value = JSON.stringify(input, null, 2);
      const status = $("#agent-run-status");
      status.classList.remove("error");
      status.textContent = `${key} filled from run ${run.id.slice(0, 8)}`;
      showAgentsView("run");
      $("#agent-input").scrollIntoView({ behavior: "smooth", block: "start" });
    });
    row.appendChild(btn);
  });
  row.classList.remove("hidden");
}

$("#agent-run-btn").addEventListener("click", async () => {
  const status = $("#agent-run-status");
  status.classList.remove("error");
  const name = $("#agent-select").value;
  const parsed = parseAgentInput(agentCatalog.find((x) => x.name === name));
  if (parsed.error) {
    status.textContent = parsed.error;
    status.classList.add("error");
    return;
  }
  const input = parsed.input;
  const simErr = simTimeError(input);
  if (simErr) {
    status.textContent = simErr;
    status.classList.add("error");
    return;
  }
  status.textContent = `Starting ${name}...`;
  $("#agent-run-btn").disabled = true;
  try {
    const res = await fetch(`/api/agents/${name}/run`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ input }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Request failed");
    watchRun(data.run_id, status, $("#agent-run-btn"), name);
  } catch (err) {
    status.textContent = `Error: ${err.message}`;
    status.classList.add("error");
    $("#agent-run-btn").disabled = false;
  }
});

// Follow a running agent over SSE: redraw the run on every recorded event,
// finish on `done`. Returns nothing; the status span/button are updated here.
let runStream = null;

function watchRun(runId, statusEl, buttonEl, agentName) {
  if (runStream) runStream.close();
  const started = performance.now();
  let redrawPending = false;
  const redraw = () => {
    if (redrawPending) return;
    redrawPending = true;
    showAgentRun(runId).finally(() => { redrawPending = false; });
  };

  $("#agent-run-panel").classList.remove("hidden");
  redraw();
  statusEl.textContent = "running... (live)";
  statusEl.classList.remove("cancelled");
  showStopButton(runId);
  runStream = new EventSource(`/api/agent-runs/${runId}/stream`);
  runStream.addEventListener("step", (e) => {
    const ev = JSON.parse(e.data);
    const verb = stopRequested ? "stopping… finishing the current step:" : "running...";
    const know = ev.event_type === "knowledge";   // the RTL, testbench or test-vector worker asked the knowledge service
    statusEl.textContent = `${verb} ${know ? KNOWLEDGE_LABEL : ev.event_type}${ev.data && (ev.data.node || ev.data.stage) ? " " + (ev.data.node || ev.data.stage) : ""}` +
      (ev.event_type === "llm_call" ? ` — ${ctxText(llmContext(ev))}` : "") + (know ? ` — ${knowledgeSummary(ev).brief}` : "");
    redraw();
  });
  runStream.addEventListener("done", (e) => {
    const run = JSON.parse(e.data);
    runStream.close();
    runStream = null;
    hideStopButton();
    const agent = run.final_result || {};
    const stopped = run.status === "stopped";
    statusEl.textContent = `${run.status}${agent.status ? " · " + agent.status : ""} in ${((performance.now() - started) / 1000).toFixed(1)}s`;
    statusEl.classList.toggle("error", run.status === "failed" || (!stopped && ["FAILED", "NEEDS_REVIEW"].includes(agent.status)));
    statusEl.classList.toggle("cancelled", stopped || agent.status === "CANCELLED");
    showAgentRun(runId).then(loadAgentRuns);
    buttonEl.disabled = false;
  });
  runStream.addEventListener("error", () => {
    statusEl.textContent = "stream lost — click Refresh to reload";
    statusEl.classList.add("error");
    if (runStream) { runStream.close(); runStream = null; }
    hideStopButton();
    buttonEl.disabled = false;
  });
}

// ── Stop button: visible only while watchRun follows a live run ───────
// Stopping is cooperative: the server flips a flag the agent checks at its
// next step (LLM call, tool call or graph node), so a step already in
// flight finishes first; the run then ends with status "stopped".
let stopRequested = false;

function showStopButton(runId) {
  const btn = $("#agent-stop-btn");
  stopRequested = false;
  btn.dataset.runId = runId;
  btn.textContent = "Stop";
  btn.disabled = false;
  btn.classList.remove("hidden");
}

function hideStopButton() {
  const btn = $("#agent-stop-btn");
  btn.classList.add("hidden");
  delete btn.dataset.runId;
  stopRequested = false;
}

$("#agent-stop-btn").addEventListener("click", async () => {
  const btn = $("#agent-stop-btn");
  const runId = btn.dataset.runId;
  if (!runId) return;
  const status = $("#agent-run-status");
  btn.disabled = true;
  btn.textContent = "stopping…";
  try {
    const res = await fetch(`/api/agent-runs/${runId}/stop`, { method: "POST" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Request failed");
    stopRequested = true;
    status.classList.remove("error");
    status.textContent = "stopping… the current step finishes first";
  } catch (err) {
    status.textContent = `Could not stop: ${err.message}`;
    status.classList.add("error");
    btn.disabled = false;
    btn.textContent = "Stop";
  }
});

$("#agent-runs-refresh").addEventListener("click", loadAgentRuns);
$("#agent-orch-expand-all").addEventListener("click", () => setAllOrchGroups(true));
$("#agent-orch-collapse-all").addEventListener("click", () => setAllOrchGroups(false));
$("#agent-events-expand-all").addEventListener("click", () => setAllEventDetails(true));
$("#agent-events-collapse-all").addEventListener("click", () => setAllEventDetails(false));

async function loadAgentRuns() {
  const name = $("#agent-select").value;
  const runs = await (await fetch(`/api/agent-runs?agent_name=${encodeURIComponent(name)}&limit=30`)).json();
  const tbody = $("#agent-runs");
  tbody.innerHTML = "";
  runs.forEach((r) => {
    const tr = document.createElement("tr");
    const agentBad = r.agent_status && ["FAILED", "NEEDS_REVIEW"].includes(r.agent_status);
    const stopped = r.status === "stopped" || r.agent_status === "CANCELLED";
    const cls = stopped ? "badge-cancelled"
      : r.status === "failed" || agentBad ? "badge-error"
      : r.status === "completed" ? "badge-ok" : "";
    // A run that "completed" but whose report says FAILED is shown as FAILED, not completed.
    const statusText = r.agent_status
      ? (r.status === "completed" && r.agent_status === "FAILED" ? r.agent_status : `${r.status} · ${r.agent_status}`)
      : r.status;
    // Last column: a real error is red; a plain "why it stopped" sentence
    // (stop_reason, e.g. "Simulation passed ...") is shown in muted text.
    const realError = r.error || r.agent_error || "";
    const lastText = realError || r.stop_reason || "";
    const lastCls = !lastText ? "" : stopped ? "badge-cancelled" : realError ? "badge-error" : "status";
    // Requirement column: first line of what the run was asked to build; the
    // full title is shown on hover.
    const reqTitle = r.requirement_title || "";
    const reqShort = reqTitle.length > 60 ? reqTitle.slice(0, 60) + "…" : reqTitle;
    tr.innerHTML = `
      <td>${new Date(r.started_at * 1000).toLocaleString()}</td>
      <td>${escapeHtml(r.agent_name)} v${escapeHtml(r.agent_version || "")}</td>
      <td>${escapeHtml(reqShort || "-")}</td>
      <td><span class="${cls}">${escapeHtml(statusText)}</span></td>
      <td>${r.duration_ms != null ? formatMs(r.duration_ms) : "-"}</td>
      <td class="${lastCls}">${escapeHtml(lastText.slice(0, 80))}</td>`;
    if (reqTitle) tr.children[2].title = reqTitle;
    tr.dataset.runId = r.id;
    tr.addEventListener("click", async () => {
      await showAgentRun(r.id);
      showAgentsView("run");
      $("#agent-run-panel").scrollIntoView({ behavior: "smooth", block: "start" });
    });
    tbody.appendChild(tr);
  });
}

function markSelectedRun(runId) {
  $all("#agent-runs tr").forEach((tr) => tr.classList.toggle("selected", tr.dataset.runId === runId));
}

// The recorder stores short previews in the event itself ("... [truncated N
// chars]"); the row's detail panel shows the full record, so the marker is
// dropped from the one-line summary.
function stripTruncMarker(s) { return String(s ?? "").replace(/\.{3} \[truncated \d+ chars\]\s*$/, "…"); }

// Context size of an LLM call: how much the model was sent (input tokens),
// how much it answered (output tokens) and how many chat messages went in.
// New runs carry these on the llm_call event itself; older runs only have
// them on the stored run.llm_calls record (evtCtx.llms), so fall back to it.
const CTX_WARN_TOKENS = 16000, CTX_HIGH_TOKENS = 32000;
function llmContext(e) {
  const d = e.data || {};
  const rec = (evtCtx.run && evtCtx.llms[e.step]) || {};
  const pick = (a, b) => (a != null ? a : b != null ? b : null);
  return {
    input: pick(d.input_tokens, rec.input_tokens),
    output: pick(d.output_tokens, rec.output_tokens),
    messages: pick(d.messages, Array.isArray(rec.input) ? rec.input.length : null),
  };
}
function fmtTok(n) { return n == null ? "?" : Number(n).toLocaleString(); }
function ctxText(c) { return `ctx ${fmtTok(c.input)}${c.input != null ? " tok" : ""}`; }
function ctxClass(c) {
  return c.input == null ? "" : c.input > CTX_HIGH_TOKENS ? "ctx-high" : c.input > CTX_WARN_TOKENS ? "ctx-warn" : "";
}
function ctxBadgeHtml(e) {
  const c = llmContext(e);
  const parts = [ctxText(c)];
  if (c.output != null) parts.push(`out ${fmtTok(c.output)}`);
  if (c.messages != null) parts.push(`${fmtTok(c.messages)} msgs`);
  return `<span class="ctx-badge ${ctxClass(c)}" title="context sent to the model (input tokens) | answer size | chat messages sent">${escapeHtml(parts.join(" | "))}</span>`;
}

function eventDetail(e) {
  const d = e.data || {};
  switch (e.event_type) {
    case "agent_step": return `node: ${d.node}`;
    case "llm_call": return (d.tool_calls && d.tool_calls.length ? `-> tools: ${d.tool_calls.join(", ")}` : "") +
      (d.output_preview ? ` ${stripTruncMarker(d.output_preview)}` : "");
    case "tool_call": return `${d.tool}(${JSON.stringify(d.input).slice(0, 160)})`;
    case "tool_result": return `${d.tool}: ${stripTruncMarker(d.output_preview)}`;
    case "error": return d.error || d.llm_error || "";
    case "run_resumed": return `answer: ${(d.input && d.input.answer) || ""}`;
    case "question": return `The AI asks: ${d.question || ""}` +
      (d.suggestions && d.suggestions.length ? `  [suggested: ${d.suggestions.join(" | ")}]` : "");
    case "answer": return `You answered: ${d.answer || ""}`;
    case "agent_input":
    case "agent_output":
    case "state": return orchMetaSummary(e);
    case "knowledge": {
      const k = knowledgeSummary(e);
      return k.brief + (k.secs != null ? ` · ${k.secs.toFixed(1)} s` : "") + (k.question ? ` — ${k.question}` : "");
    }
    default: return d.agent || d.error || "";
  }
}

function detailsBlock(title, body) {
  const det = document.createElement("details");
  det.className = "msg-block";
  const sum = document.createElement("summary");
  sum.textContent = title;
  const pre = document.createElement("pre");
  pre.style.margin = "8px 0 0";
  pre.style.whiteSpace = "pre-wrap";
  pre.textContent = body;
  det.appendChild(sum);
  det.appendChild(pre);
  return det;
}

// Copy text to the clipboard; falls back to a hidden textarea + execCommand
// for non-secure contexts (plain http on a LAN address).
async function copyText(text) {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    try { await navigator.clipboard.writeText(text); return true; } catch (_) { /* fall through */ }
  }
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.setAttribute("readonly", "");
  ta.style.position = "fixed";
  ta.style.left = "-9999px";
  document.body.appendChild(ta);
  ta.select();
  let ok = false;
  try { ok = document.execCommand("copy"); } catch (_) { ok = false; }
  document.body.removeChild(ta);
  return ok;
}

// Render a "Generated code" section for every top-level key of a result whose
// value is an object with a string `code` field (e.g. rtl, testbench).
function renderCodeBlocks(containerSel, result) {
  const box = $(containerSel);
  box.innerHTML = "";
  if (!appendCodeBlocks(box, result)) { box.classList.add("hidden"); return; }
  box.classList.remove("hidden");
}

// Append "Generated code" + one copyable block per `{code}` entry of `result`
// to `box`; returns the number of blocks added.
function appendCodeBlocks(box, result) {
  const entries = result && typeof result === "object"
    ? Object.entries(result).filter(([, v]) => v && typeof v === "object" && typeof v.code === "string" && v.code.length)
    : [];
  if (!entries.length) return 0;
  const label = document.createElement("label");
  label.textContent = "Generated code";
  box.appendChild(label);
  entries.forEach(([key, v]) => {
    const head = document.createElement("div");
    head.className = "code-block-head";
    const title = document.createElement("span");
    title.textContent = `${key} — entity ${v.entity_name || "?"}`;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "copy-btn";
    btn.textContent = "Copy";
    btn.addEventListener("click", async () => {
      const ok = await copyText(v.code);
      btn.textContent = ok ? "Copied" : "Copy failed";
      setTimeout(() => { btn.textContent = "Copy"; }, 1500);
    });
    head.appendChild(title);
    head.appendChild(btn);
    const pre = document.createElement("pre");
    pre.className = "result-box code-block vhdl-code";
    pre.textContent = v.code;
    box.appendChild(head);
    box.appendChild(pre);
  });
  return entries.length;
}

// A titled, copyable code block (same head + Copy pattern as renderCodeBlocks).
// `html`, when given, is the (already escaped) markup shown instead of the
// plain text; Copy still copies `text`.
function copyableCodeBlock(title, text, html, extraClass) {
  const frag = document.createDocumentFragment();
  const head = document.createElement("div");
  head.className = "code-block-head";
  const span = document.createElement("span");
  span.textContent = title;
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "copy-btn";
  btn.textContent = "Copy";
  btn.addEventListener("click", async () => {
    const ok = await copyText(text);
    btn.textContent = ok ? "Copied" : "Copy failed";
    setTimeout(() => { btn.textContent = "Copy"; }, 1500);
  });
  head.appendChild(span);
  head.appendChild(btn);
  const pre = document.createElement("pre");
  pre.className = "result-box code-block" + (extraClass ? " " + extraClass : "");
  if (html != null) pre.innerHTML = html; else pre.textContent = text;
  frag.appendChild(head);
  frag.appendChild(pre);
  return frag;
}

// ── Small element builders shared by the simulation / implementation panels ──
function panelLine(text, cls) {
  const p = document.createElement("p");
  p.className = cls || "status";
  p.style.margin = "6px 0";
  p.textContent = text;
  return p;
}
function panelLabel(text) {
  const l = document.createElement("label");
  l.style.marginTop = "10px";
  l.textContent = text;
  return l;
}
function panelList(items, emptyText) {
  const ul = document.createElement("ul");
  ul.className = "suggestions-list";
  if (!items.length) {
    const li = document.createElement("li");
    li.className = "empty";
    li.textContent = emptyText;
    ul.appendChild(li);
  }
  items.forEach((it) => {
    const li = document.createElement("li");
    li.textContent = typeof it === "string" ? it : JSON.stringify(it);
    ul.appendChild(li);
  });
  return ul;
}
// Verdict pill + "STATUS · iteration N · decision_reason" line.
function verdictHead(fr) {
  const verdict = fr.verdict || (fr.status === "FAILED" ? "error" : null);
  const head = document.createElement("div");
  head.className = "row";
  head.style.margin = "0";
  head.style.justifyContent = "flex-start";
  const badge = document.createElement("span");
  badge.className = `verdict-badge verdict-${verdict || "none"}`;
  badge.textContent = verdict ? verdict.toUpperCase() : "NO VERDICT";
  head.appendChild(badge);
  head.appendChild(panelLine(`${fr.status || ""}` + (fr.iteration != null ? ` · iteration ${fr.iteration}` : "") +
    (fr.decision_reason ? ` · ${fr.decision_reason}` : "")));
  return head;
}
// Analysis block (summary, likely cause, failures, suggested fix) appended via `add`.
function appendAnalysis(add, an) {
  if (!an) return;
  add(panelLabel("Analysis"));
  if (an.summary) add(panelLine(an.summary, "sim-text"));
  if (an.likely_cause) add(panelLine(`Likely cause: ${an.likely_cause}`));
  const failures = Array.isArray(an.failures) ? an.failures : [];
  if (failures.length || an.verdict !== "pass") {
    add(panelLabel("Failures"));
    add(panelList(failures, "No failures reported"));
  }
  if (an.suggested_fix) {
    add(panelLabel("Suggested fix"));
    add(panelLine(an.suggested_fix, "sim-text"));
  }
}

// Simulation agent (v2): verdict badge, analysis, project info, simulator
// output, compile errors and warnings from its final_result.
function renderSimulationPanel(run) {
  const block = $("#agent-sim-block");
  const fr = run.final_result;
  if (run.agent_name !== "simulation_agent" || !fr || typeof fr !== "object") { block.classList.add("hidden"); return; }
  const body = $("#agent-sim-body");
  body.innerHTML = "";
  fillSimulationBody(body, fr);
  block.classList.remove("hidden");
}

function fillSimulationBody(body, fr) {
  const add = (el) => body.appendChild(el);
  const line = panelLine;
  const label = panelLabel;
  const list = panelList;

  add(verdictHead(fr));
  if (fr.error) add(line(`Error: ${fr.error}`, "status error"));

  const p = fr.project;
  if (p) {
    add(line(`project ${p.name || "?"} · top ${p.top_entity || "?"} · tb ${p.tb_file || "?"}` +
      ` · src ${(p.src_files || []).join(", ") || "-"} · vectors ${p.test_vectors || "-"}`));
  } else if (fr.project_dir) {
    add(line(`project dir ${fr.project_dir}`));
  }

  appendAnalysis(add, fr.analysis);

  const sim = fr.sim;
  if (sim) {
    add(label("Simulation"));
    add(line(`status ${sim.status || "?"} · outcome ${sim.outcome || "?"} · sim_time ${sim.sim_time || "?"}` +
      (sim.vcd_path ? ` · vcd ${sim.vcd_path}` : "")));
    if (sim.sim_output) add(copyableCodeBlock("sim_output", sim.sim_output));
  }

  const c = fr.compile;
  if (c) {
    add(label("Compile"));
    add(line(`status ${c.status || "?"}` + (c.error_class ? ` · ${c.error_class}` : "")));
    if (c.status === "error") {
      const srcs = (p && p.src_files) || [];
      (c.results || []).forEach((r, i) => {
        if (r.status !== "error" && !r.errors_found) return;
        const name = srcs[i] || `file #${i + 1}`;
        const text = [r.stdout, r.stderr].filter((s) => s && s.trim()).join("\n--- stderr ---\n");
        add(copyableCodeBlock(`${name} (${r.error_class || "error"})`, text || "(no compiler output)"));
      });
    }
  }

  const warnings = Array.isArray(fr.warnings) ? fr.warnings : [];
  if (warnings.length) {
    add(label("Warnings"));
    add(list(warnings, ""));
  }
}

// Implementation agent (v2): verdict badge, project, timing/utilisation
// metrics, analysis, constraints, batch log and warnings from its final_result.
function renderImplementationPanel(run) {
  const block = $("#agent-impl-block");
  const fr = run.final_result;
  if (run.agent_name !== "implementation_agent" || !fr || typeof fr !== "object") { block.classList.add("hidden"); return; }
  const body = $("#agent-impl-body");
  body.innerHTML = "";
  fillImplementationBody(body, fr);
  block.classList.remove("hidden");
}

function fillImplementationBody(body, fr) {
  const add = (el) => body.appendChild(el);

  add(verdictHead(fr));
  if (fr.error) add(panelLine(`Error: ${fr.error}`, "status error"));

  const p = fr.project;
  const part = fr.part || (fr.scripts && fr.scripts.part) || "?";
  if (p) {
    add(panelLine(`project ${p.name || "?"} · top ${p.top_entity || "?"} · src ${(p.src_files || []).join(", ") || "-"}` +
      ` · xdc ${p.xdc_file || "-"} · part ${part}`));
  } else if (fr.project_dir) {
    add(panelLine(`project dir ${fr.project_dir} · part ${part}`));
  }

  // Metrics table: one row per figure; "-" when the metric is absent.
  const m = fr.metrics;
  if (m && typeof m === "object" && Object.keys(m).length) {
    add(panelLabel("Metrics"));
    if (m.unconstrained) add(panelLine("unconstrained: no timing constraints applied, timing figures are not meaningful", "status warn"));
    const num = (v, unit) => (v == null || v === "" ? "-" : `${v}${unit || ""}`);
    const util = (used, pct) => (used == null && pct == null ? "-" : `${num(used)}${pct != null ? ` (${pct}%)` : ""}`);
    const rows = [
      ["WNS", num(m.wns_ns, " ns")], ["TNS", num(m.tns_ns, " ns")], ["WHS", num(m.whs_ns, " ns")],
      ["Failing endpoints", num(m.failing_endpoints)],
      ["LUT", util(m.lut_used, m.lut_pct)], ["FF", util(m.ff_used, m.ff_pct)],
      ["BRAM", util(m.bram_used, m.bram_pct)], ["DSP", util(m.dsp_used, m.dsp_pct)],
    ];
    const table = document.createElement("table");
    table.className = "metrics-table";
    const tbody = document.createElement("tbody");
    rows.forEach(([k, v]) => {
      const tr = document.createElement("tr");
      const th = document.createElement("th");
      th.textContent = k;
      const td = document.createElement("td");
      td.textContent = v;
      tr.appendChild(th);
      tr.appendChild(td);
      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    add(table);
    const reports = Array.isArray(m.reports) ? m.reports : [];
    if (reports.length) {
      add(panelLabel("Reports"));
      add(panelList(reports, ""));
    }
  } else if (m && typeof m === "object") {
    add(panelLine("Metrics: none collected"));
  }

  appendAnalysis(add, fr.analysis);

  const s = fr.scripts;
  if (s) {
    add(panelLabel("Constraints"));
    if (s.generated_xdc === false) {
      add(panelLine(`project XDC: ${s.xdc || (p && p.xdc_file) || "?"}`));
    } else if (s.constraints) {
      add(copyableCodeBlock(s.xdc || "generated.xdc", s.constraints));
    } else {
      add(panelLine(`xdc ${s.xdc || "-"} · no constraints text`));
    }
    if (s.tcl) add(panelLine(`tcl ${s.tcl}`));
  }

  const b = fr.batch;
  if (b) {
    add(panelLabel("Batch"));
    add(panelLine(`status ${b.status || "?"}` + (b.error_class ? ` · ${b.error_class}` : "") +
      (b.journal ? ` · journal ${b.journal}` : "") + (b.reports_dir ? ` · reports ${b.reports_dir}` : ""),
      b.status === "error" ? "status error" : "status"));
    if (b.log_excerpt) add(copyableCodeBlock("log_excerpt", b.log_excerpt));
  }

  const warnings = Array.isArray(fr.warnings) ? fr.warnings : [];
  if (warnings.length) {
    add(panelLabel("Warnings"));
    add(panelList(warnings, ""));
  }
}

// Minimal CSV line splitter (handles double-quoted fields with "" escapes).
function splitCsvLine(line) {
  const out = [];
  let cur = "";
  let q = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (q) {
      if (ch === '"' && line[i + 1] === '"') { cur += '"'; i++; }
      else if (ch === '"') { q = false; }
      else { cur += ch; }
    } else if (ch === '"') { q = true; }
    else if (ch === ",") { out.push(cur); cur = ""; }
    else { cur += ch; }
  }
  out.push(cur);
  return out;
}

let vectorsCsvText = "";

// Test vectors panel: CSV preview (first 50 rows) + validation issues.
async function renderTestVectors(validation) {
  const block = $("#agent-vectors-block");
  if (!validation || !validation.csv) { block.classList.add("hidden"); return; }
  const meta = $("#agent-vectors-meta");
  const thead = $("#agent-vectors-table thead");
  const tbody = $("#agent-vectors-table tbody");
  thead.innerHTML = "";
  tbody.innerHTML = "";
  vectorsCsvText = "";
  meta.textContent = "loading...";
  block.classList.remove("hidden");

  fillVectorIssues($("#agent-vectors-issues"), validation.issues);
  vectorsCsvText = await loadVectorsInto(thead, tbody, meta, validation);
}

// Validation issues list ("[code] detail" rows, or an empty marker).
function fillVectorIssues(list, issues) {
  list.innerHTML = "";
  const items = Array.isArray(issues) ? issues : [];
  if (!items.length) {
    const li = document.createElement("li");
    li.className = "empty";
    li.textContent = "No validation issues";
    list.appendChild(li);
    return;
  }
  items.forEach((i) => {
    const li = document.createElement("li");
    li.textContent = `[${i.code}] ${i.detail}`;
    list.appendChild(li);
  });
}

// Fetch the CSV named by `validation.csv`, fill the given table head/body
// (first 50 rows) and meta line; resolves to the CSV text ("" on failure).
async function loadVectorsInto(thead, tbody, meta, validation) {
  let res;
  try { res = await fetch(`/api/run-files?path=${encodeURIComponent(validation.csv)}`); } catch (_) { res = null; }
  if (!res || !res.ok) {
    meta.textContent = `could not load CSV (${res ? res.status : "network error"}): ${validation.csv}`;
    return "";
  }
  const file = await res.json();
  const csvText = file.content || "";
  const lines = csvText.split(/\r?\n/).filter((l) => l.trim().length);
  const header = lines.length ? splitCsvLine(lines[0]) : [];
  const rows = lines.slice(1);
  const trh = document.createElement("tr");
  header.forEach((h) => { const th = document.createElement("th"); th.textContent = h; trh.appendChild(th); });
  thead.appendChild(trh);
  rows.slice(0, 50).forEach((line) => {
    const tr = document.createElement("tr");
    splitCsvLine(line).forEach((c) => { const td = document.createElement("td"); td.textContent = c; tr.appendChild(td); });
    tbody.appendChild(tr);
  });
  const cols = (Array.isArray(validation.columns) && validation.columns.length ? validation.columns : header).join(", ");
  meta.textContent = `${rows.length} rows · columns: ${cols}` +
    (rows.length > 50 ? " (showing first 50)" : "") + (file.truncated ? " · file truncated at 2 MB" : "");
  return csvText;
}

$("#agent-vectors-copy").addEventListener("click", async () => {
  const btn = $("#agent-vectors-copy");
  const ok = await copyText(vectorsCsvText);
  btn.textContent = ok ? "Copied" : "Copy failed";
  setTimeout(() => { btn.textContent = "Copy CSV"; }, 1500);
});

$("#agent-vectors-download").addEventListener("click", () => {
  const blob = new Blob([vectorsCsvText], { type: "text/csv" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "test_vectors.csv";
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});

// ── Orchestrator panel ───────────────────────────────────────────────
// "status · iteration N · decision_reason" line for a sub-agent result.
function statusLine(fr) {
  return panelLine(`${fr.status || "?"}` + (fr.iteration != null ? ` · iteration ${fr.iteration}` : "") +
    (fr.decision_reason ? ` · ${fr.decision_reason}` : ""), fr.status === "FAILED" ? "status error" : "status");
}
function appendWarnings(add, fr) {
  const warnings = Array.isArray(fr.warnings) ? fr.warnings : [];
  if (!warnings.length) return;
  add(panelLabel("Warnings"));
  add(panelList(warnings, ""));
}

// spec_analyzer result: status, pending question, suggestions, spec JSON.
function fillSpecBody(body, fr) {
  const add = (el) => body.appendChild(el);
  add(statusLine(fr));
  if (fr.error) add(panelLine(`Error: ${fr.error}`, "status error"));
  if (fr.pending_question) add(panelLine(`Pending question: ${fr.pending_question}`, "status warn"));
  if (Array.isArray(fr.suggestions)) {
    add(panelLabel("Suggestions"));
    add(panelList(fr.suggestions, "No issues found — spec looks structurally complete."));
  }
  if (fr.spec) add(copyableCodeBlock(`spec.json — entity ${fr.spec.entity_name || "?"}`, JSON.stringify(fr.spec, null, 2)));
}

// rtl_agent / testbench_agent result: status, code block(s), notes, lint, warnings.
function fillCodeAgentBody(body, fr, key) {
  const add = (el) => body.appendChild(el);
  add(statusLine(fr));
  if (fr.error) add(panelLine(`Error: ${fr.error}`, "status error"));
  appendCodeBlocks(body, fr);
  const notes = fr[key] && Array.isArray(fr[key].notes) ? fr[key].notes : [];
  if (notes.length) {
    add(panelLabel("Notes"));
    add(panelList(notes, ""));
  }
  if (fr.lint) {
    add(panelLabel("Lint"));
    const ul = document.createElement("ul");
    ul.className = "suggestions-list";
    fillLintList(ul, fr.lint);
    add(ul);
  }
  appendWarnings(add, fr);
}

// test_vector_agent result: status, run dir, validation issues, CSV preview + Copy.
function fillTestVectorsBody(body, fr) {
  const add = (el) => body.appendChild(el);
  add(statusLine(fr));
  if (fr.error) add(panelLine(`Error: ${fr.error}`, "status error"));
  if (fr.run_dir) add(panelLine(`run dir ${fr.run_dir}`));
  const v = fr.validation;
  if (v) {
    add(panelLabel("Validation"));
    const ul = document.createElement("ul");
    ul.className = "suggestions-list";
    fillVectorIssues(ul, v.issues);
    add(ul);
  }
  if (v && v.csv) {
    const head = document.createElement("div");
    head.className = "code-block-head";
    const meta = document.createElement("span");
    meta.textContent = "loading...";
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "copy-btn";
    btn.textContent = "Copy CSV";
    head.appendChild(meta);
    head.appendChild(btn);
    add(head);
    const wrap = document.createElement("div");
    wrap.className = "vectors-table-wrap";
    const table = document.createElement("table");
    const thead = document.createElement("thead");
    const tbody = document.createElement("tbody");
    table.appendChild(thead);
    table.appendChild(tbody);
    wrap.appendChild(table);
    add(wrap);
    let csvText = "";
    btn.addEventListener("click", async () => {
      const ok = await copyText(csvText);
      btn.textContent = ok ? "Copied" : "Copy failed";
      setTimeout(() => { btn.textContent = "Copy CSV"; }, 1500);
    });
    loadVectorsInto(thead, tbody, meta, v).then((text) => { csvText = text; });
  } else if (fr.result) {
    add(copyableCodeBlock("result", JSON.stringify(fr.result, null, 2)));
  }
  appendWarnings(add, fr);
}

// write_project result: status, project dir, files written.
function fillProjectBody(body, fr) {
  const add = (el) => body.appendChild(el);
  add(statusLine(fr));
  if (fr.error) add(panelLine(`Error: ${fr.error}`, "status error"));
  if (fr.project_dir) add(panelLine(`project dir ${fr.project_dir}`));
  add(panelLabel("Files"));
  add(panelList(Array.isArray(fr.files) ? fr.files : [], "No files listed"));
}

// One plain line per item the manager's helpers produced, as far as the run
// got (final_result.results). Missing or null keys are skipped; code text is
// never shown here — the collapsible sections below carry it.
function producedItems(results) {
  const r = results || {};
  const obj = (v) => v && typeof v === "object";
  const items = [];
  if (obj(r.spec)) items.push(`Spec${r.spec.entity_name ? ` for ${r.spec.entity_name}` : ""}`);
  if (obj(r.rtl)) items.push(`Chip code${r.rtl.entity_name ? ` (${r.rtl.entity_name})` : ""}`);
  if (obj(r.testbench)) items.push(`Test program${r.testbench.entity_name ? ` (${r.testbench.entity_name})` : ""}`);
  if (obj(r.test_vectors)) items.push(`Test vectors${r.test_vectors.num_vectors != null ? ` (${r.test_vectors.num_vectors} rows)` : ""}`);
  if (typeof r.project_dir === "string" && r.project_dir) items.push(`Project folder: ${r.project_dir}`);
  if (obj(r.simulation)) items.push(`Dry run: ${r.simulation.verdict || "no verdict"}`);
  if (obj(r.implementation)) items.push(`Chip layout: ${r.implementation.verdict || "no verdict"}`);
  return items;
}

// Order and renderer for each key the orchestrator may put in `results`.
const ORCH_SECTIONS = [
  ["spec", "Spec", fillSpecBody],
  ["rtl", "RTL", (body, fr) => fillCodeAgentBody(body, fr, "rtl")],
  ["testbench", "Testbench", (body, fr) => fillCodeAgentBody(body, fr, "testbench")],
  ["test_vectors", "Test vectors", fillTestVectorsBody],
  ["project", "Project", fillProjectBody],
  ["simulation", "Simulation", fillSimulationBody],
  ["implementation", "Implementation", fillImplementationBody],
];

// Plain-words reason a run ended: the report's stop_reason, or "you pressed Stop"
// for a stopped run with no saved report. Empty string for old runs.
function stopReasonOf(run) {
  const fr = run && run.final_result;
  if (fr && typeof fr === "object" && typeof fr.stop_reason === "string" && fr.stop_reason) return fr.stop_reason;
  if (run && run.status === "stopped" && !(fr && typeof fr === "object" && Object.keys(fr).length)) return "you pressed Stop";
  return "";
}

// Orchestrator: status badge, summary, next steps, error, then one
// collapsible section per sub-agent result present in `results`.
function renderOrchestratorPanel(run) {
  const block = $("#agent-orch-block");
  const fr = run.final_result;
  if (run.agent_name !== "orchestrator" || !fr || typeof fr !== "object") { block.classList.add("hidden"); return; }
  const body = $("#agent-orch-body");
  body.innerHTML = "";
  const add = (el) => body.appendChild(el);

  const head = document.createElement("div");
  head.className = "row";
  head.style.margin = "0";
  head.style.justifyContent = "flex-start";
  const badge = document.createElement("span");
  const status = fr.status || "UNKNOWN";
  badge.className = `verdict-badge orch-${status.toLowerCase()}`;
  badge.textContent = status;
  head.appendChild(badge);
  add(head);
  const why = stopReasonOf(run);
  if (why) add(panelLine(`Why it stopped: ${why}`, "status"));
  if (fr.summary) {
    add(panelLabel("Summary"));
    add(panelLine(fr.summary, "sim-text"));
  }
  if (fr.next_steps) {
    add(panelLabel("Next steps"));
    add(panelLine(fr.next_steps, "sim-text"));
  }
  if (fr.error) add(panelLine(`Error: ${fr.error}`, "status error"));

  const results = fr.results && typeof fr.results === "object" ? fr.results : {};
  const produced = producedItems(results);
  if (produced.length) {
    add(panelLabel("What was produced"));
    add(panelList(produced, ""));
  }
  const present = ORCH_SECTIONS.filter(([key]) => results[key] && typeof results[key] === "object");
  if (!present.length) add(panelLine("No agent results recorded.", "status"));
  present.forEach(([key, title, fill]) => {
    const det = document.createElement("details");
    det.className = "orch-section";
    det.open = true;
    const sum = document.createElement("summary");
    const sub = results[key];
    sum.textContent = `${title} (${key})` + (sub.status ? ` — ${sub.status}` : "");
    det.appendChild(sum);
    const secBody = document.createElement("div");
    secBody.className = "orch-section-body";
    try {
      fill(secBody, sub);
    } catch (err) {
      secBody.appendChild(panelLine(`Could not render: ${err.message}`, "status error"));
      secBody.appendChild(copyableCodeBlock(`${key} (raw)`, JSON.stringify(sub, null, 2)));
    }
    if (key === "rtl" || key === "testbench" || key === "test_vectors") {   // under the status line: was the knowledge service asked for this worker's writes?
      const mark = knowledgeMarker(run.events, key);
      if (mark) secBody.insertBefore(mark, secBody.children[1] || null);
    }
    det.appendChild(secBody);
    add(det);
  });
  block.classList.remove("hidden");
}

// ── Event timeline rows (all agents and the orchestrator) ────────────
// One compact row per event; a click opens a full-width detail row below it
// holding the complete record: the event's own data plus the matching
// run.tool_calls / run.llm_calls entry (full arguments, full tool output,
// full prompt and response). Expansion state is keyed
// "<run id>:<event type>:<step>:<ordinal>" and survives the table rebuilds
// watchRun triggers on every SSE event.
const evtOpen = new Map();
let evtRows = [];                                   // rows on screen, for Expand/Collapse all
let evtCtx = { run: null, tools: {}, llms: {}, seen: {} };

function setEventContext(run) {
  const tools = {}, llms = {};
  (run.tool_calls || []).forEach((t) => { (tools[t.step] = tools[t.step] || []).push(t); });
  (run.llm_calls || []).forEach((c) => { llms[c.step] = c; });
  evtCtx = { run, tools, llms, seen: {} };
  evtRows = [];
}
function setAllEventDetails(open) {
  evtRows.forEach((r) => { evtOpen.set(r.key, open); r.refresh(); });
}
// Hide/show a timeline row together with its detail row (used by the
// orchestrator's collapsible groups). A group row nested in another group
// hides/shows its own children along with it, keeping its own open state.
function setRowHidden(tr, hidden) {
  if (tr._evt) tr._evt.setHidden(hidden);
  else if (tr._group) tr._group.setHidden(hidden);
  else tr.classList.toggle("hidden", hidden);
}

function eventRow(e, typeLabel, detail) {
  const tr = document.createElement("tr");
  tr.className = "evt-row";
  const cls = ["ok", "COMPLETE"].includes(e.status) ? "badge-ok" : ["error", "FAILED"].includes(e.status) ? "badge-error"
    : ["NEEDS_REVIEW", "WAITING_FOR_USER"].includes(e.status) ? "badge-warn"
    : ["stopped", "requested"].includes(e.status) ? "badge-cancelled" : "";
  // A knowledge service look-up gets its own badge and row tint; the event
  // carries no duration, so the service's answer time (data.seconds) is shown.
  const know = e.event_type === "knowledge" ? knowledgeSummary(e) : null;
  const ms = e.duration_ms != null ? e.duration_ms : know && know.secs != null ? know.secs * 1000 : null;
  tr.innerHTML = `
      <td data-label="#">${e.step ?? ""}</td>
      <td data-label="Event">${escapeHtml(typeLabel || e.event_type)}</td>
      <td data-label="Detail"><span class="evt-toggle">▸</span>${e.event_type === "llm_call" ? ctxBadgeHtml(e) : ""}${know ? knowledgeBadgeHtml() : ""}<span class="evt-summary${know && know.failed ? " badge-error" : ""}">${escapeHtml(detail != null ? detail : eventDetail(e))}</span></td>
      <td data-label="Status"><span class="${cls}">${escapeHtml(e.status || "")}</span></td>
      <td data-label="Duration">${ms != null ? formatMs(ms) : ""}</td>`;
  if (know) tr.classList.add("evt-knowledge");
  const k = `${e.event_type}:${e.step}`;
  const n = (evtCtx.seen[k] = (evtCtx.seen[k] || 0) + 1);
  const key = `${evtCtx.run ? evtCtx.run.id : ""}:${k}:${n}`;
  let detailRow = null;
  const row = { key, tr, isOpen: () => evtOpen.get(key) === true };
  // The detail row is built lazily on first open (LLM prompts can be large)
  // and only once the summary row is in the table.
  row.refresh = () => {
    const open = row.isOpen();
    tr.querySelector(".evt-toggle").textContent = open ? "▾" : "▸";
    tr.classList.toggle("evt-open", open);
    if (open && !detailRow && tr.parentNode) {
      detailRow = document.createElement("tr");
      detailRow.className = "evt-detail";
      tr.classList.forEach((c) => { if (c.startsWith("orch-agent-") || c === "orch-nested" || c === "evt-inner") detailRow.classList.add(c); });
      const td = document.createElement("td");
      td.colSpan = 5;
      td.appendChild(buildEventDetail(e));
      detailRow.appendChild(td);
      tr.insertAdjacentElement("afterend", detailRow);
    }
    if (detailRow) detailRow.classList.toggle("hidden", !open || tr.classList.contains("hidden"));
  };
  row.setHidden = (hidden) => {
    tr.classList.toggle("hidden", hidden);
    if (detailRow) detailRow.classList.toggle("hidden", hidden || !row.isOpen());
  };
  tr.addEventListener("click", (ev) => {
    if (ev.target.closest("button, a") || (window.getSelection && String(window.getSelection()))) return;
    evtOpen.set(key, !row.isOpen());
    row.refresh();
  });
  tr._evt = row;
  evtRows.push(row);
  return tr;
}

// Inner-agent rows in a worker's own timeline: the test vector agent (the
// only worker with one, see INNER_AGENTS) runs a generator loop (AI +
// MATLAB tool calls) inside its generate_vectors step; those rows are
// indented and tinted (renderWorkerRows keeps only the rows whose `parent`
// is that node). New runs carry data.path: the
// graph nodes that were running when the row was written, outermost first.
// Old runs (no path) fall back to step numbers and timestamps: the enclosing
// node of E is the agent_step A with the largest step below E's whose row
// was written at or after E (an outer node's row is only written when it ends).
function enclosingStep(e, events) {
  let best = null;
  events.forEach((a) => {
    if (a === e || a.event_type !== "agent_step" || !(a.step < e.step)) return;
    if (a.timestamp == null || e.timestamp == null || a.timestamp < e.timestamp) return;
    if (!best || a.step > best.step) best = a;
  });
  return best;
}
// null for a normal row, else { step: <is an inner agent_step>, parent: <outer node name> }.
// `base` is the path length of the worker's own top-level step rows: 0 in a
// worker's own run; inside an orchestrator run the path also starts with the
// orchestrator's node(s), so the caller measures it (see renderNestedRows).
// `events` (the fallback's search space) may be restricted to one agent group.
function innerInfo(e, events, base = 0) {
  const d = e.data || {};
  const isStep = e.event_type === "agent_step";
  // A node's own row: its agent_step, or the error row written when it failed.
  const nodeRow = isStep || (e.event_type === "error" && d.node != null);
  if (Array.isArray(d.path)) {
    const inner = d.path.length >= base + 2 || (nodeRow && d.path.length >= base + 1);
    return inner ? { step: isStep, parent: d.path[base] || "" } : null;
  }
  const enc = enclosingStep(e, events);
  if (!enc) return null;
  // Climb past the generator's model/tools wrappers (LangGraph can record two
  // `tools` rows for one batch of tool calls) to the worker node holding them.
  const isInnerNode = (x) => ["model", "tools"].includes(((x && x.data) || {}).node);
  let outer = enc, up = enclosingStep(enc, events);
  while (up && isInnerNode(outer)) { outer = up; up = enclosingStep(outer, events); }
  const innerStep = isStep && isInnerNode(e);
  if (!innerStep && outer === enc && !up) return null;   // no chain: a worker-level row
  if (outer === enc && up) outer = up;                    // chain two deep: the ancestor is the outer node
  return { step: isStep, parent: (outer.data || {}).node || "" };
}

function prettyJson(v) { return typeof v === "string" ? v : JSON.stringify(v, null, 2); }
function messageText(m) {
  const c = m && m.content;
  return typeof c === "string" ? c : (c == null ? "" : JSON.stringify(c, null, 2));
}

// Tool output as recorded from the LangChain ToolMessage: a plain string or
// an MCP content list [{type:"text", text:...}]. Returns the joined text.
function unwrapToolOutput(output) {
  if (Array.isArray(output)) {
    return output.map((p) => (p && typeof p === "object" && typeof p.text === "string") ? p.text
      : (typeof p === "string" ? p : JSON.stringify(p, null, 2))).join("\n");
  }
  if (output && typeof output === "object") return JSON.stringify(output, null, 2);
  return output == null ? "" : String(output);
}
// String fields of a tool result that are console logs (xsim / xvhdl / Vivado
// batch output): shown as their own log blocks with real newlines.
const LOG_FIELDS = ["sim_output", "stdout", "stderr", "log_excerpt", "log", "elaboration_output", "compile_output"];
function collectLogFields(obj, path, out) {
  if (!obj || typeof obj !== "object") return;
  if (Array.isArray(obj)) { obj.forEach((v, i) => collectLogFields(v, `${path}[${i}]`, out)); return; }
  Object.keys(obj).forEach((k) => {
    const v = obj[k];
    const p = path ? `${path}.${k}` : k;
    if (LOG_FIELDS.includes(k) && typeof v === "string" && v.trim()) out.push({ path: p, text: v });
    else if (v && typeof v === "object") collectLogFields(v, p, out);
  });
}
const TRUNC_NOTE = "This text was cut when it was captured (marker in the text); a long simulation log keeps its first 180 KB and its last 20 KB, " +
  "so the result marker at the end is kept. The complete log is in the project folder under work_proj/xsim.log.";
function noteIfTruncated(box, text) {
  if (/\[truncated[, ]/.test(text)) box.appendChild(panelLine(TRUNC_NOTE, "status warn"));
}

// True when a tool result carries generated VHDL (rtl / testbench `code` strings).
function hasGeneratedCode(v) {
  return Boolean(v && typeof v === "object" && Object.values(v).some((x) => x && typeof x === "object" && typeof x.code === "string" && x.code.length));
}
function renderToolOutput(box, output) {
  const text = unwrapToolOutput(output);
  let parsed = null;
  try { parsed = JSON.parse(text); } catch (_) { parsed = null; }
  if (parsed && typeof parsed === "object") {
    const logs = [];
    collectLogFields(parsed, "", logs);
    logs.forEach((l) => box.appendChild(copyableCodeBlock(`${l.path} (${l.text.length.toLocaleString()} chars)`, l.text)));
    if (hasGeneratedCode(parsed)) addJsonWithFoldedCode(box, "result (JSON)", parsed, "", true);
    else box.appendChild(copyableCodeBlock("result (JSON)", JSON.stringify(parsed, null, 2)));
  } else {
    box.appendChild(copyableCodeBlock(`output (${text.length.toLocaleString()} chars)`, text || "(empty)"));
  }
  noteIfTruncated(box, text);
}

// ── Orchestrator hand-off / notebook events ──────────────────────────
// Around every helper call the orchestrator records exactly what it handed
// over (agent_input), exactly what came back (agent_output) and its notebook
// (state) before and after. One-line summaries for the timeline rows and
// full panels below; long multi-line strings (VHDL, logs) are folded into
// collapsed blocks so the JSON stays readable.
const ORCH_META_EVENTS = ["agent_input", "agent_output", "state"];
const toJson = (v) => (v === undefined ? "undefined" : JSON.stringify(v, null, 2));

function isCodeString(v) { return typeof v === "string" && (v.split("\n").length >= 4 || v.length > 400); }
function codeLabel(s) {
  const n = s.split("\n").length;
  const kind = /\b(entity|architecture|library\s+ieee|std_logic)\b/i.test(s) ? "VHDL code" : "text";
  return `${kind}, ${n} line${n === 1 ? "" : "s"}`;
}
// Deep copy of `v` with every long string replaced by a short placeholder;
// the strings themselves are pushed to `out` as {path, text}.
function foldCode(v, path, out) {
  if (isCodeString(v)) { out.push({ path, text: v }); return `<< ${codeLabel(v)} — expand below >>`; }
  if (Array.isArray(v)) return v.map((x, i) => foldCode(x, `${path}[${i}]`, out));
  if (v && typeof v === "object") {
    const o = {};
    Object.keys(v).forEach((k) => { o[k] = foldCode(v[k], path ? `${path}.${k}` : k, out); });
    return o;
  }
  return v;
}
function dedupeFolded(list) {
  const seen = new Set();
  return list.filter((f) => !seen.has(f.path) && seen.add(f.path));
}
// Closed <details> holding a copyable code block.
function collapsedCodeBlock(title, text) {
  const det = document.createElement("details");
  det.className = "msg-block code-fold";
  const sum = document.createElement("summary");
  sum.textContent = `${title} (click to expand)`;
  det.appendChild(sum);
  det.appendChild(copyableCodeBlock(title, text));
  return det;
}
// Pretty JSON block followed by one collapsed block per folded string.
function addJsonWithFoldedCode(box, title, value, rootPath, openCode) {
  const folded = [];
  const shown = foldCode(value, rootPath || "", folded);
  box.appendChild(copyableCodeBlock(title, toJson(shown)));
  dedupeFolded(folded).forEach((f) => {
    if (openCode && /(^|\.)code$/.test(f.path)) box.appendChild(copyableCodeBlock(`${f.path} — ${codeLabel(f.text)}`, f.text, null, "vhdl-code"));
    else box.appendChild(collapsedCodeBlock(`${f.path || title} — ${codeLabel(f.text)}`, f.text));
  });
}
// Short description of one value for a one-line summary.
function describeValue(v) {
  if (v == null) return "nothing";
  if (isCodeString(v)) return codeLabel(v);
  if (typeof v === "string") return `"${v.length > 40 ? v.slice(0, 40) + "…" : v}"`;
  if (Array.isArray(v)) return `list of ${v.length}`;
  if (typeof v === "object") {
    const keys = Object.keys(v);
    return `{${keys.slice(0, 5).join(", ")}${keys.length > 5 ? ", …" : ""}}`;
  }
  return String(v);
}
// Keys whose value differs between before and after; at the start (no
// before) the keys that hold something.
function stateChangedKeys(d) {
  const before = d.before, after = d.after || {};
  const empty = (v) => v == null || (Array.isArray(v) && !v.length) || (typeof v === "object" && !Object.keys(v).length);
  if (!before || typeof before !== "object") return Object.keys(after).filter((k) => !empty(after[k]));
  const keys = new Set([...Object.keys(before), ...Object.keys(after)]);
  return [...keys].filter((k) => JSON.stringify(before[k]) !== JSON.stringify(after[k]));
}
function orchMetaSummary(e) {
  const d = e.data || {};
  const stage = d.stage || "?";
  switch (e.event_type) {
    case "agent_input": {
      const items = Array.isArray(d.input) ? d.input : (d.input == null ? [] : [d.input]);
      return `Handed to ${stage}: ${items.length ? items.map(describeValue).join(", ") : "nothing (reads the notebook)"}`;
    }
    case "agent_output": {
      const out = (d.output && typeof d.output === "object") ? d.output : {};
      const status = e.status || out.status || "done";
      const err = out.error ? ` — error: ${String(out.error).slice(0, 120)}` : "";
      const keys = Object.keys(out).filter((k) => !["status", "error"].includes(k) && out[k] != null);
      return `${stage} answered: ${status}${err}${keys.length ? ` (${keys.join(", ")})` : ""}`;
    }
    case "state": {
      const changed = stateChangedKeys(d);
      const what = d.before ? "changed" : "set";
      return `Notebook after ${stage} — ${changed.length ? `${what}: ${changed.join(", ")}` : "nothing changed"}`;
    }
    default: return "";
  }
}
// Side-by-side before / after of the changed notebook fields.
function stateDiffTable(before, after, keys, folded) {
  const table = document.createElement("table");
  table.className = "state-diff";
  table.innerHTML = "<thead><tr><th>field</th><th>before</th><th>after</th></tr></thead>";
  const tbody = document.createElement("tbody");
  keys.forEach((k) => {
    const tr = document.createElement("tr");
    const th = document.createElement("th");
    th.textContent = k;
    tr.appendChild(th);
    [["before", before[k]], ["after", after[k]]].forEach(([side, v]) => {
      const td = document.createElement("td");
      const pre = document.createElement("pre");
      pre.textContent = v === undefined ? "(not set)" : toJson(foldCode(v, `${side}.${k}`, folded));
      td.appendChild(pre);
      tr.appendChild(td);
    });
    tbody.appendChild(tr);
  });
  table.appendChild(tbody);
  return table;
}
// The whole notebook after the step, changed fields highlighted.
function stateAfterBlock(after, changed, folded) {
  const keys = Object.keys(after);
  const lines = keys.map((k, i) => {
    const text = `  ${JSON.stringify(k)}: ${toJson(foldCode(after[k], `after.${k}`, folded)).replace(/\n/g, "\n  ")}${i < keys.length - 1 ? "," : ""}`;
    return changed.includes(k) ? `<mark class="state-changed">${escapeHtml(text)}</mark>` : escapeHtml(text);
  });
  return copyableCodeBlock("notebook after this step (JSON, changed fields highlighted)", toJson(after), `{\n${lines.join("\n")}\n}`);
}
function buildOrchMetaDetail(box, e) {
  const d = e.data || {};
  const stage = d.stage || "?";
  const add = (n) => box.appendChild(n);
  switch (e.event_type) {
    case "agent_input": {
      const items = Array.isArray(d.input) ? d.input : (d.input == null ? [] : [d.input]);
      add(panelLine(`Handed to ${stage} — ${items.length} item(s)`, "evt-head"));
      if (!items.length) add(panelLine("No arguments: the helper read what it needed from the notebook.", "status"));
      items.forEach((v, i) => addJsonWithFoldedCode(box, `input ${i + 1} of ${items.length}: ${describeValue(v)}`, v, `input[${i}]`));
      break;
    }
    case "agent_output": {
      const out = d.output;
      const status = e.status || (out && out.status) || "done";
      add(panelLine(`${stage} answered — ${status}`, "evt-head"));
      if (out && out.error) add(copyableCodeBlock("error", String(out.error)));
      addJsonWithFoldedCode(box, "answer (JSON)", out === undefined ? null : out, "output", true);
      break;
    }
    case "state": {
      const after = (d.after && typeof d.after === "object") ? d.after : {};
      const changed = stateChangedKeys(d);
      const folded = [];
      add(panelLine(`Notebook after ${stage}`, "evt-head"));
      add(panelLine(changed.length ? `${d.before ? "Changed" : "Set"}: ${changed.join(", ")}` : "Nothing changed.", "status"));
      if (d.before && typeof d.before === "object" && changed.length) add(stateDiffTable(d.before, after, changed, folded));
      add(stateAfterBlock(after, changed, folded));
      dedupeFolded(folded).forEach((f) => add(collapsedCodeBlock(`${f.path} — ${codeLabel(f.text)}`, f.text)));
      break;
    }
    default: break;
  }
}

// ── Knowledge service look-ups (event type "knowledge") ──────────────
// Before every write the RTL worker, the testbench worker and the test-vector
// worker (before each MATLAB golden model write) ask the knowledge service and
// record the look-up as one run event (agents/rtl_agent/rtl_knowledge.py,
// agents/testbench_agent/testbench_knowledge.py, and the test-vector worker's own):
//   data = { stage, round, question, sent_chars, seconds, error,
//            found: [{ kind: "known_error" | "example" | "reference", number, title, pages, text }] }
// `stage` says who asked: "generate_testbench" = the testbench worker,
// "generate_vectors" = the test-vector worker,
// "generate_rtl" or none (runs from before the testbench asked) = the RTL worker.
// `error` set = the service gave no answer and the file was written without it.
// The found text is file content from another service: it reaches the page
// only through escapeHtml / textContent, never as markup.
const KNOWLEDGE_LABEL = "Knowledge service";
const KNOWLEDGE_ICON = obsSvg('<path d="M8 4.3C6.6 3.3 4.7 2.9 2.5 3.1v8.8c2.2-.2 4.1.2 5.5 1.2 1.4-1 3.3-1.4 5.5-1.2V3.1c-2.2-.2-4.1.2-5.5 1.2zM8 4.3v8.8"/>');   // an open book
// kind, heading in the detail views, one / many in the one-line summary
const KNOWLEDGE_KINDS = [
  ["known_error", "Known errors", "known error", "known errors"],
  ["example", "Example designs", "example file", "example files"],
  ["reference", "Reference text", "reference section", "reference sections"],
];
function knowledgeBadgeHtml() {
  return `<span class="know-badge" title="This came from the knowledge service, not from the AI model and not from the rule files">${KNOWLEDGE_ICON}${KNOWLEDGE_LABEL}</span>`;
}
function knowledgeFound(e) {
  const found = (e.data || {}).found;
  return Array.isArray(found) ? found.filter((f) => f && typeof f === "object") : [];
}
// [[heading, items, one, many], ...]: the three kinds in the order the record
// keeps them, plus "Other" for a kind this page does not know (never dropped).
function knowledgeGroups(found) {
  const groups = KNOWLEDGE_KINDS.map(([kind, heading, one, many]) => [heading, found.filter((f) => f.kind === kind), one, many]);
  const other = found.filter((f) => !KNOWLEDGE_KINDS.some(([kind]) => kind === f.kind));
  if (other.length) groups.push(["Other", other, "other item", "other items"]);
  return groups;
}
// Which worker asked: key (the result panel it belongs under), the file it
// writes, and what of its state was sent along with the question.
function knowledgeWorker(e) {
  const stage = (e.data || {}).stage;
  if (stage === "generate_testbench") return { key: "testbench", file: "testbench", state: "spec, current testbench, the problems found in it, the RTL it tests, earlier attempts" };
  if (stage === "generate_vectors") return { key: "test_vectors", file: "MATLAB golden model", state: "spec, the problems the checks found in the test vectors, the summary of the last model, earlier attempts" };
  return { key: "rtl", file: "RTL", state: "spec, current RTL, the problems found in it, earlier attempts" };
}
// The pieces of a look-up's one-line summary. `brief` is "round 2 · 1 known
// error, 2 example files, 3 reference sections", "round 2 · nothing found" or,
// with no answer, "round 2 · not used: <why> (the RTL was written without it)".
function knowledgeSummary(e) {
  const d = e.data || {};
  const failed = Boolean(d.error) || e.status === "error";
  const counts = knowledgeGroups(knowledgeFound(e)).filter(([, items]) => items.length)
    .map(([, items, one, many]) => `${items.length} ${items.length === 1 ? one : many}`);
  const what = failed ? `not used: ${d.error || "no answer"} (the ${knowledgeWorker(e).file} was written without it)` : (counts.join(", ") || "nothing found");
  const secs = d.seconds != null && Number.isFinite(Number(d.seconds)) ? Number(d.seconds) : null;
  return { failed, secs, brief: (d.round != null ? `round ${d.round} · ` : "") + what, question: d.question ? String(d.question) : "" };
}
// "10.2 Wait statement — pages 120, 121" (an example file has no number and no pages).
function knowledgeItemTitle(f) {
  const name = [f.number, f.title].filter((v) => v != null && v !== "").join(" ") || "(no title)";
  const pages = Array.isArray(f.pages) ? f.pages.join(", ") : f.pages;
  const one = Array.isArray(f.pages) ? f.pages.length === 1 : typeof f.pages === "number";
  return name + (pages != null && pages !== "" ? ` — ${one ? "page" : "pages"} ${pages}` : "");
}
// One line for the RTL, testbench or test-vector result panel (key "rtl" /
// "testbench" / "test_vectors"):
// how many times that worker asked the knowledge service in this run and what
// its latest write got from it (null: never asked).
function knowledgeMarker(events, key) {
  const asked = (events || []).filter((e) => e.event_type === "knowledge" && knowledgeWorker(e).key === key);
  if (!asked.length) return null;
  const last = asked[asked.length - 1];   // events come ordered by step
  const k = knowledgeSummary(last);
  const p = panelLine("", k.failed ? "status error" : "status");
  p.innerHTML = knowledgeBadgeHtml() + escapeHtml(`asked ${asked.length} time${asked.length === 1 ? "" : "s"} in this run | latest ${knowledgeWorker(last).file} write: ${k.brief}` +
    ' | the full text is in the "knowledge" rows of the Timeline');
  return p;
}
// Detail panel of a look-up: the question, how much was sent, then what came
// back under one heading per kind, every item folded (the texts are long).
function buildKnowledgeDetail(box, e) {
  const d = e.data || {};
  const add = (n) => box.appendChild(n);
  const k = knowledgeSummary(e), found = knowledgeFound(e), w = knowledgeWorker(e);
  const head = panelLine("", "evt-head");
  head.innerHTML = knowledgeBadgeHtml() + escapeHtml(`asked by the ${w.file} worker before the ${w.file} write${d.round != null ? ` of round ${d.round}` : ""}` +
    (k.secs != null ? ` | took ${k.secs.toFixed(1)} s` : ""));
  add(head);
  if (k.failed) add(panelLine(`Not used: ${d.error || "no answer"}. The ${w.file} was written without the knowledge service.`, "status error"));
  else if (found.length) add(panelLine("The text under the headings below came from the knowledge service — not from the AI model and not from the rule files. " +
    `It was added to what the AI model was given for this ${w.file} write.`, "status"));
  else add(panelLine(`Nothing found: the service answered, but had nothing for this ${w.file} write.`, "status"));
  add(panelLabel("Question"));
  if (k.question) add(copyableCodeBlock(`what the ${w.file} worker asked`, k.question));
  else add(panelLine("No question was recorded (the call failed before it was sent).", "status"));
  if (d.sent_chars != null) add(panelLine(`${Number(d.sent_chars).toLocaleString()} characters were sent in all: the question line plus the ${w.file} worker's state ` +
    `(${w.state}).`, "status"));
  if (!found.length) return;
  knowledgeGroups(found).forEach(([heading, items]) => {
    add(panelLabel(`${heading} (${items.length})`));
    if (!items.length) add(panelLine("none", "status"));
    items.forEach((f) => {
      const text = String(f.text ?? "");
      add(collapsedCodeBlock(`${knowledgeItemTitle(f)} — ${text.length.toLocaleString()} characters`, text));
    });
  });
}

function buildEventDetail(e) {
  const d = e.data || {};
  const box = document.createElement("div");
  box.className = "evt-panel";
  const add = (n) => box.appendChild(n);
  const toolRec = (evtCtx.tools[e.step] || []).find((t) => !d.tool || t.tool_name === d.tool) || null;
  try {
    switch (e.event_type) {
      case "tool_call": {
        const input = toolRec ? toolRec.input : d.input;
        add(panelLine(`${d.tool || "tool"} — arguments`, "evt-head"));
        add(copyableCodeBlock("arguments (JSON)", prettyJson(input)));
        if (typeof input === "string") noteIfTruncated(box, input);
        break;
      }
      case "tool_result": {
        add(panelLine(`${d.tool || "tool"} — result` + (toolRec ? ` | ${formatMs(toolRec.latency_ms || 0)} | ${toolRec.status}` : ""), "evt-head"));
        if (!toolRec) {
          add(panelLine("Full result not recorded yet (tool still running or record missing) — showing the event preview.", "status"));
          add(copyableCodeBlock("output preview", String(d.output_preview || "")));
          break;
        }
        if (toolRec.error) add(copyableCodeBlock("error", String(toolRec.error)));
        renderToolOutput(box, toolRec.output);
        break;
      }
      case "llm_call": {
        const rec = evtCtx.llms[e.step];
        if (!rec) {
          add(panelLine("Full LLM record not stored yet — showing the event preview.", "status"));
          add(copyableCodeBlock("output preview", String(d.output_preview || "")));
          break;
        }
        add(panelLine(`${rec.model || ""} | ${formatMs(rec.latency_ms || 0)} | tokens in ${rec.input_tokens ?? "?"} / out ${rec.output_tokens ?? "?"}` +
          ` | prompt ${rec.prompt_version || "-"} | ${rec.status}`, "status"));
        add(panelLabel(`Prompt — ${(rec.input || []).length} message(s)`));
        (rec.input || []).forEach((m, i) => {
          const calls = m.tool_calls && m.tool_calls.length ? ` — calls ${m.tool_calls.map((t) => t.name).join(", ")}` : "";
          const body = messageText(m) + (m.tool_calls && m.tool_calls.length ? "\n\n[tool_calls]\n" + JSON.stringify(m.tool_calls, null, 2) : "");
          add(copyableCodeBlock(`[${i + 1}] ${m.role}${calls}`, body || "(empty)"));
        });
        add(panelLabel("Response"));
        const out = rec.output || {};
        if (rec.error) add(copyableCodeBlock("error", String(rec.error)));
        add(copyableCodeBlock("content", messageText(out) || "(empty)"));
        if (out.tool_calls && out.tool_calls.length) add(copyableCodeBlock("tool calls (JSON)", JSON.stringify(out.tool_calls, null, 2)));
        break;
      }
      case "error":
        add(copyableCodeBlock("error", String(d.error || d.llm_error || "")));
        if (toolRec && toolRec.output != null) renderToolOutput(box, toolRec.output);
        break;
      case "agent_input":
      case "agent_output":
      case "state":
        buildOrchMetaDetail(box, e);
        break;
      case "knowledge":
        buildKnowledgeDetail(box, e);
        break;
      default:
        break;
    }
  } catch (err) {
    add(panelLine(`Could not render: ${err.message}`, "status error"));
  }
  add(detailsBlock("event record (raw JSON)", JSON.stringify(e, null, 2)));
  return box;
}

// ── Orchestrator timeline ────────────────────────────────────────────
// Every orchestrator tool is one of the other agents: the events recorded
// between a tool_call (started) and its tool_result belong to that
// sub-agent. The orchestrator's own events are the `model` / `tools` graph
// steps, the llm_calls naming one of these tools, and the tool_call /
// tool_result pairs for them.
const ORCH_TOOL_AGENTS = {
  analyze_spec: "spec_analyzer",
  answer_spec_question: "spec_analyzer",
  generate_rtl: "rtl_agent",
  generate_testbench: "testbench_agent",
  generate_test_vectors: "test_vector_agent",
  write_project: null,
  simulate: "simulation_agent",
  implement: "implementation_agent",
};
function isOrchTool(name) { return Object.prototype.hasOwnProperty.call(ORCH_TOOL_AGENTS, name); }

// Expansion state of tool-call groups, keyed "<run id>:<step>"; kept across
// the redraws watchRun triggers on every SSE event. Groups are open unless
// the user collapsed them (or pressed "Collapse all").
const orchGroupOpen = new Map();
// Groups of the timeline currently on screen, for Expand all / Collapse all.
let orchGroups = [];
function setAllOrchGroups(open) {
  orchGroups.forEach((g) => { orchGroupOpen.set(g.key, open); g.refresh(); });
}
// CSS class carrying the per-agent colour band; "write_project" has no agent.
function orchAgentClass(agent) { return `orch-agent-${agent || "none"}`; }

// A collapsible group header row, appended to `tbody`: the orchestrator's
// "<tool> → <agent>" rows and a worker's inner-generator rows share this
// markup. Open/closed state lives in orchGroupOpen under `key` (survives the
// rebuilds of a live run); `defaultOpen` applies until the user clicks the
// row or presses Expand/Collapse groups.
function makeGroupRow(tbody, { key, step, eventLabel, detailHtml, agentCls, defaultOpen }) {
  const tr = document.createElement("tr");
  tr.className = `orch-group ${agentCls}`;
  tr.innerHTML = `
      <td data-label="#">${step ?? ""}</td>
      <td data-label="Event">${escapeHtml(eventLabel)}</td>
      <td data-label="Detail"><span class="orch-toggle"></span>${detailHtml}<span class="orch-count"></span></td>
      <td data-label="Status"><span class="orch-status">running...</span></td>
      <td data-label="Duration" class="orch-ms"></td>`;
  tbody.appendChild(tr);
  const g = { key, step, agentCls, tr, children: [], hidden: false };
  // Nested events, counting a nested group's rows in place of its header row.
  const count = () => {
    const n = g.children.reduce((s, c) => s + (c._group ? c._group.children.length : 1), 0);
    tr.querySelector(".orch-count").textContent = ` (${n} nested event${n === 1 ? "" : "s"})`;
  };
  g.isOpen = () => (orchGroupOpen.has(key) ? orchGroupOpen.get(key) : defaultOpen);
  g.refresh = () => {
    const open = g.isOpen();
    tr.querySelector(".orch-toggle").textContent = open ? "▾" : "▸";
    count();
    tr.classList.toggle("orch-group-open", open);
    g.children.forEach((c) => setRowHidden(c, g.hidden || !open));
  };
  // Hidden by an enclosing group: the row and its children go, the open
  // state stays, so reopening the enclosing group restores the same view.
  g.setHidden = (hidden) => {
    g.hidden = hidden;
    tr.classList.toggle("hidden", hidden);
    g.refresh();
  };
  g.addChild = (child) => {
    g.children.push(child);
    child.classList.add(agentCls);
    setRowHidden(child, g.hidden || !g.isOpen());
    count();
  };
  g.setOutcome = (label, cls, durationMs) => {
    const st = tr.querySelector(".orch-status");
    st.textContent = label;
    st.className = `orch-status ${cls || ""}`;
    tr.querySelector(".orch-ms").textContent = durationMs != null ? formatMs(durationMs) : "";
    g.refresh();
  };
  tr.addEventListener("click", () => { orchGroupOpen.set(key, !g.isOpen()); g.refresh(); });
  tr._group = g;
  g.refresh();
  orchGroups.push(g);
  return g;
}

// The workers that really run an inner AI worker inside one of their steps:
// `node` is the worker step that holds the inner loop, `label` the text of
// its group header row. Only the test vector agent has one (the test vector
// generator's AI + MATLAB loop, `_tool_loop`, runs only inside its
// `generate_vectors` step). Rows nested under any other step of that worker
// (decide, load_skills, validate_vectors, finalize_vectors: the decider's
// llm_call, skill-loading tool calls, validator rows) and every other
// worker's model/tools rows render as plain rows (renderWorkerRows skips the
// inner detection without a config and drops rows under a different node).
const INNER_AGENTS = {
  test_vector_agent: { node: "generate_vectors", label: "test vector generator (AI + MATLAB loop)" },
};
function innerAgent(agent) { return INNER_AGENTS[agent] || null; }

// The group row "<outer node> → <generator> (N nested events)" an inner
// generator's rows fold under; closed by default. Orange (evt-inner-group),
// distinct from the worker's own colour band.
function makeInnerGroupRow(tbody, { key, step, parentNode, label, agentCls }) {
  const g = makeGroupRow(tbody, {
    key, step, eventLabel: "inner generator", agentCls, defaultOpen: false,
    detailHtml: `<strong>${escapeHtml(parentNode || "?")}</strong> → <span class="orch-agent-badge evt-inner-badge">${escapeHtml(label)}</span>`,
  });
  g.tr.classList.add("evt-inner-group");
  g.parent = parentNode;
  g.events = [];
  return g;
}
// Indent/tint an inner-generator row (no-op for a normal row).
function markInnerRow(tr, inner) {
  if (!inner) return;
  tr.classList.add("evt-inner");
  if (inner.step) tr.classList.add("evt-inner-step");
  tr.dataset.parent = inner.parent;
  if (inner.parent) tr.title = `Inner generator, running inside the step "${inner.parent}"`;
}
// Status / duration of an inner group = the outer node's own row: the
// agent_step (or error) event for that node with the largest step below the
// first inner row, written at or after the last inner row, searched in
// `events`. In a live run that row does not exist yet: the group stays
// "running...".
function setInnerGroupOutcome(g, events) {
  const first = g.events[0], last = g.events[g.events.length - 1];
  let outer = null;
  events.forEach((a) => {
    if (!["agent_step", "error"].includes(a.event_type) || (a.data || {}).node !== g.parent || !(a.step < first.step)) return;
    if (a.timestamp != null && last.timestamp != null && a.timestamp < last.timestamp) return;
    if (!outer || a.step > outer.step) outer = a;
  });
  if (!outer) return;
  const st = outer.event_type === "error" ? "error" : outer.status;
  const text = st === "ok" ? "COMPLETE" : st === "error" ? "FAILED" : (st || "done");
  const cls = st === "ok" ? "badge-ok" : st === "error" ? "badge-error" : st === "stopped" ? "badge-cancelled" : "";
  g.setOutcome(text, cls, outer.duration_ms);
}

// Fold the rows of one worker (its own run, or one sub-agent call of the
// orchestrator) : each event becomes a row, inner-generator rows (see
// innerInfo) are collapsed under an inner group row placed where the first
// inner row is. The outer node's own agent_step row stays where it is (it
// precedes the inner rows: its step number is taken when the node starts, the
// row written when it ends). The group key uses the first inner row's step,
// which is stable across the rebuilds of a live run (the outer step's row
// does not exist until it ends). `opts.keyPrefix` scopes the keys,
// `opts.base` is the path length of the worker's top-level steps, and
// `opts.onRow(tr, group)` places each row (group = its inner group or null).
// `cfg` ({ node, label }, see INNER_AGENTS) is null for a worker without an
// inner generator: no row is marked inner and no group row is made. With a
// config, only rows whose enclosing worker node is cfg.node are inner; rows
// nested under any other node of the worker stay plain.
function renderWorkerRows(tbody, events, cfg, agentCls, opts) {
  const steps = events.filter((e) => e.event_type === "agent_step");
  const groups = [];
  let group = null;                       // the group collecting rows right now
  events.forEach((e) => {
    let inner = cfg ? innerInfo(e, steps, opts.base || 0) : null;
    if (inner && inner.parent !== cfg.node) inner = null;
    // A worker-level node finishing (its own agent_step row) or a different
    // enclosing node ends the current group.
    const nodeRow = e.event_type === "agent_step" || (e.event_type === "error" && (e.data || {}).node != null);
    if (group && ((!inner && nodeRow) || (inner && inner.parent !== group.parent))) group = null;
    // Old runs (no data.path) only mark the model/tools steps as inner: the
    // llm_call / tool_call rows between them ran inside the same node.
    if (group && !inner && !Array.isArray((e.data || {}).path) && !String(e.event_type).startsWith("run_")) inner = { step: false, parent: group.parent };
    if (inner && !group) {
      group = makeInnerGroupRow(tbody, { key: `${opts.keyPrefix}:${inner.parent}:${e.step}`, step: e.step, parentNode: inner.parent, label: cfg.label, agentCls });
      groups.push(group);
      opts.onRow(group.tr, null);
    }
    const tr = e.event_type === "agent_step" && opts.nodeLabel
      ? eventRow(e, inner && inner.step ? "inner step" : "node", (e.data || {}).node || "")
      : eventRow(e, inner && inner.step ? "inner step" : undefined);
    markInnerRow(tr, inner);
    tbody.appendChild(tr);
    if (inner) { group.addChild(tr); group.events.push(e); }
    opts.onRow(tr, inner ? group : null);
  });
  groups.forEach((g) => setInnerGroupOutcome(g, events));
}

// A worker's own timeline (see renderWorkerRows).
function renderWorkerTimeline(tbody, run) {
  orchGroups = [];
  const agentCls = orchAgentClass(run.agent_name);
  renderWorkerRows(tbody, run.events, innerAgent(run.agent_name), agentCls, { keyPrefix: run.id, base: 0, onRow: () => {} });
}

// Is `e` the orchestrator's own event (vs. one nested in the open sub-agent
// call `parent`)? Events come sorted by step, and a tool_result shares the
// step of its tool_call, so it precedes the nested events: a group is
// therefore closed by timestamp (parent.endTs), not by the tool_result.
function isOrchestratorEvent(e, parent, events) {
  const d = e.data || {};
  const isWrapper = (n) => n === "model" || n === "tools";
  // Written while a worker's own node (decide, generate_vectors, ...) was
  // running: never the orchestrator's, whatever the event type (an `error`
  // from the worker's inner tools node used to close the open group).
  if (Array.isArray(d.path) && !d.path.every(isWrapper)) return false;
  switch (e.event_type) {
    // A failure: the worker's (its node, tool or LLM call) is nested, the
    // orchestrator's own is top-level. Without a path (old runs) a wrapper
    // node's error is the orchestrator's only when no call is open.
    case "error":
      if (d.tool) return isOrchTool(d.tool);
      if (d.node && !isWrapper(d.node)) return false;
      return !parent || (parent.endTs != null && e.timestamp > parent.endTs);
    // The orchestrator's own model/tools wrappers, or the worker's inner
    // generator loop (its own model/tools steps) when a sub-agent call is
    // open. The orchestrator's `tools` row is written just before its
    // tool_result, so after the call returned it is told apart by its path
    // (no worker node around it) or, in old runs without a path, by having
    // no worker node row enclosing it (lower step inside the call, written
    // at or after it).
    case "agent_step": {
      if (d.node !== "model" && d.node !== "tools") return false;
      if (!parent) return true;
      if (Array.isArray(d.path)) return d.path.every((n) => n === "model" || n === "tools");
      if (parent.endTs == null) return false;          // call still running: only the worker is stepping
      if (e.timestamp >= parent.endTs) return true;
      return !(events || []).some((a) => a.event_type === "agent_step" && !["model", "tools"].includes((a.data || {}).node) &&
        a.step > parent.step && a.step < e.step && a.timestamp != null && a.timestamp >= e.timestamp);
    }
    case "tool_call":
    case "tool_result": return isOrchTool(d.tool);
    case "llm_call":
      if (d.tool_calls && d.tool_calls.length) return d.tool_calls.some(isOrchTool);
      // Text-only reply: the orchestrator's final answer when no sub-agent
      // call is in progress, otherwise a sub-agent's structured output.
      return !parent || (parent.endTs != null && e.timestamp > parent.endTs);
    case "agent_input":   // what the orchestrator handed to a helper
    case "agent_output":  // what the helper answered
    case "state": return true; // the orchestrator's notebook before/after
    // A worker (RTL, testbench or test-vector) asked the knowledge service: recorded without
    // a path, and never the orchestrator's own (it would close the open call).
    case "knowledge": return false;
    default: return true; // run_started / run_completed / error / run_resumed
  }
}

// {label, cls} summarising a finished orchestrator tool call from the JSON
// result's status / verdict / error (full output from run.tool_calls when
// available, else the truncated event preview).
function orchToolOutcome(e, rec) {
  const d = e.data || {};
  let out = rec && rec.output;
  if (typeof out === "string") { try { out = JSON.parse(out); } catch (_) { out = null; } }
  if (!out || typeof out !== "object") {
    out = {};
    const prev = d.output_preview || "";
    ["status", "verdict", "error"].forEach((k) => {
      const m = prev.match(new RegExp(`"${k}"\\s*:\\s*"([^"]*)"`));
      if (m) out[k] = m[1];
    });
  }
  const error = (rec && rec.error) || d.error || (typeof out.error === "string" ? out.error : "");
  const parts = [];
  if (out.status) parts.push(String(out.status));
  if (out.verdict) parts.push(String(out.verdict));
  if (error) parts.push(`error: ${String(error).slice(0, 80)}`);
  if (!parts.length) parts.push(e.status || "done");
  const bad = e.status === "error" || Boolean(error) || out.status === "FAILED" || out.verdict === "fail";
  const warn = !bad && (["NEEDS_REVIEW", "WAITING_FOR_USER"].includes(out.status) || out.verdict === "error");
  return { label: parts.join(" · "), cls: bad ? "badge-error" : warn ? "badge-warn" : "badge-ok" };
}

// Hierarchical timeline: a top-level row per orchestrator LLM decision and a
// collapsible group row per orchestrator tool call ("<tool> → <agent>") that
// holds the sub-agent's steps, LLM calls and MCP tool calls. Works on a
// finished run and on the partial event list of a live one (an unfinished
// group stays the parent until its tool_result arrives).
function renderOrchestratorTimeline(tbody, run) {
  const records = {};
  (run.tool_calls || []).forEach((t) => { if (isOrchTool(t.tool_name)) records[`${t.step}:${t.tool_name}`] = t; });
  orchGroups = [];

  const startGroup = (e) => {
    const d = e.data || {};
    const agent = ORCH_TOOL_AGENTS[d.tool];
    const agentCls = orchAgentClass(agent);
    // Default: expanded so the sub-agent's inner work is visible; a click (or
    // Expand/Collapse groups) overrides that for the rest of the session.
    const g = makeGroupRow(tbody, {
      key: `${run.id}:${e.step}`, step: e.step, eventLabel: "tool_call", agentCls, defaultOpen: true,
      detailHtml: `<strong>${escapeHtml(d.tool)}</strong> →
        <span class="orch-agent-badge ${agentCls}">${escapeHtml(agent || "write_project (file writes, no agent)")}</span>`,
    });
    g.tool = d.tool;
    g.agent = agent;
    g.endTs = null;
    g.pending = [];   // the call's nested events, rendered together when it closes
    return g;
  };
  const finishGroup = (g, e) => {
    g.endTs = e.timestamp;
    const o = orchToolOutcome(e, records[`${e.step}:${g.tool}`]);
    g.setOutcome(o.label, o.cls, e.duration_ms);
  };
  // The nested rows of a sub-agent call go in once all of them are known
  // (the inner/outer split needs the worker's own step rows as a baseline);
  // the next top-level row is only appended after this, so the order holds.
  const flushGroup = (g) => {
    if (!g || !g.pending) return;
    renderNestedRows(tbody, g, g.pending);
    g.pending = null;
  };

  let parent = null;
  run.events.forEach((e) => {
    const d = e.data || {};
    const orch = isOrchestratorEvent(e, parent, run.events);
    // An orchestrator event recorded after the open call returned closes it
    // (the `tools` wrapper step, the tool_result itself and the hand-off /
    // notebook events written from inside the tool call do not).
    if (parent && orch && e.event_type !== "tool_result" && !(e.event_type === "agent_step" && d.node === "tools") &&
        !ORCH_META_EVENTS.includes(e.event_type) &&
        (parent.endTs == null || e.timestamp > parent.endTs)) { flushGroup(parent); parent = null; }

    if (orch && e.event_type === "tool_call") { flushGroup(parent); parent = startGroup(e); return; }
    if (orch && e.event_type === "tool_result" && parent && parent.tool === d.tool && parent.step === e.step) {
      finishGroup(parent, e);
      return;
    }
    if (orch) {
      if (e.event_type === "agent_step") return; // model / tools wrappers: folded into the rows below
      let tr;
      if (e.event_type === "llm_call") {
        const detail = d.tool_calls && d.tool_calls.length
          ? `call ${d.tool_calls.join(", ")}`
          : `final answer: ${stripTruncMarker(d.output_preview) || "(empty)"}`;
        tr = eventRow(e, "decision", detail);
      } else {
        tr = eventRow(e);
        if (ORCH_META_EVENTS.includes(e.event_type)) tr.classList.add("orch-meta");
      }
      tr.classList.add("orch-top");
      tbody.appendChild(tr);
      return;
    }
    // Sub-agent event: collected under the open call (rendered by
    // renderNestedRows); without one it is shown as a plain row.
    if (parent) { parent.pending.push(e); return; }
    tbody.appendChild(e.event_type === "agent_step" ? eventRow(e, "node", d.node || "") : eventRow(e));
  });
  flushGroup(parent);   // the call still running in a live run
}

// The nested rows of one sub-agent call `g` in the orchestrator timeline: the
// worker's steps as "node" rows (their node name as the detail, like the
// standalone timelines), and its inner generator folded under a second-level
// group row (see renderWorkerRows). data.path here also holds the
// orchestrator's node(s) in front of the worker's, so the baseline is the
// shortest path among the worker's own step rows (while only the first
// decide's rows exist in a live run, their path is one longer than that).
function renderNestedRows(tbody, g, events) {
  const cfg = innerAgent(g.agent);   // null except for generate_test_vectors
  const pathLens = (list) => list.map((e) => (e.data || {}).path).filter(Array.isArray).map((p) => p.length);
  let lens = pathLens(events.filter((e) => e.event_type === "agent_step")), base = 0;
  if (lens.length) base = Math.min(...lens);
  else if ((lens = pathLens(events)).length) base = Math.max(0, Math.min(...lens) - 1);
  renderWorkerRows(tbody, events, cfg, g.agentCls, {
    keyPrefix: g.key, base, nodeLabel: true,
    onRow: (tr, innerGroup) => {
      tr.classList.add("orch-nested");
      // Inner rows belong to their inner group (already added there); the
      // inner group row and the worker's own rows belong to the agent group.
      if (!innerGroup) g.addChild(tr);
    },
  });
  g.refresh();   // recount now that the inner groups have their rows
}

// Only the latest showAgentRun call may touch the DOM: a redraw from an SSE
// step and the final refetch on `done` can overlap (each awaits the run and
// the live state), and two callers appending after their awaits rendered the
// timeline twice.
let showRunSeq = 0;
// " | largest context N tok, total input M tok" from the stored LLM records
// (empty when no call reported its token counts).
function contextSummary(llmCalls) {
  const sizes = (llmCalls || []).map((c) => c.input_tokens).filter((n) => n != null);
  if (!sizes.length) return "";
  const max = Math.max(...sizes), total = sizes.reduce((a, b) => a + b, 0);
  return ` | largest context ${fmtTok(max)} tok, total input ${fmtTok(total)} tok`;
}
async function showAgentRun(runId) {
  const seq = ++showRunSeq;
  const res = await fetch(`/api/agent-runs/${runId}`);
  if (!res.ok || seq !== showRunSeq) return;
  const run = await res.json();
  if (seq !== showRunSeq) return;
  $("#agent-run-panel").classList.remove("hidden");
  markSelectedRun(runId);
  $("#agent-run-meta").textContent =
    `run ${run.id.slice(0, 8)} | ${new Date(run.started_at * 1000).toLocaleString()} | ` +
    `${run.agent_name} v${run.agent_version || ""} | ${run.status} | ${run.duration_ms != null ? formatMs(run.duration_ms) : "-"}` +
    ` | model ${run.model || ""} | ${run.llm_calls.length} LLM call(s), ${run.tool_calls.length} tool call(s)` +
    contextSummary(run.llm_calls) +
    (run.error ? ` | error: ${run.error}` : "");
  const agentResult = run.final_result || {};
  const agentError = run.error || agentResult.error;
  const meta = $("#agent-run-meta");
  const cancelled = agentResult.status === "CANCELLED" || run.status === "stopped";
  meta.classList.toggle("error", Boolean(agentError) && !cancelled);
  meta.classList.toggle("cancelled", cancelled);
  if (agentResult.status) {
    meta.textContent += ` | agent: ${agentResult.status}` + (agentResult.error && !run.error ? ` — ${agentResult.error}` : "");
  }
  const whyStopped = stopReasonOf(run);
  if (whyStopped) meta.textContent += ` | Why it stopped: ${whyStopped}`;

  const isOrch = run.agent_name === "orchestrator";
  // Clear and refill the timeline in one synchronous pass (no await between),
  // so every render replaces the rows rather than adding to them.
  const tbody = $("#agent-events");
  tbody.innerHTML = "";
  // The worker's colour (shared with the orchestrator timeline) tints its
  // rows and the legend's first swatch; the orchestrator view (every worker
  // in its own colour) shows the test vector agent's yellow there.
  tbody.className = isOrch ? "" : orchAgentClass(run.agent_name);
  const legend = $("#agent-events-legend");
  legend.className = `status evt-legend ${orchAgentClass(isOrch ? "test_vector_agent" : run.agent_name)}`;
  setEventContext(run);
  if (isOrch) renderOrchestratorTimeline(tbody, run);
  else renderWorkerTimeline(tbody, run);
  // Expand/Collapse groups also serve a worker's inner-generator groups.
  $("#agent-orch-tl-tools").classList.toggle("hidden", !isOrch && !orchGroups.length);
  // Rows are in the table now: reopen the detail panels the user had open.
  evtRows.forEach((r) => r.refresh());

  const llm = $("#agent-llm-calls");
  llm.innerHTML = "";
  run.llm_calls.forEach((c, i) => {
    const out = c.output || {};
    const title = `#${c.step} ${c.model || ""} | ${formatMs(c.latency_ms || 0)} | tokens in ${c.input_tokens ?? "?"} / out ${c.output_tokens ?? "?"}` +
      ` | prompt ${c.prompt_version || "-"} | ${c.status}` + (out.tool_calls && out.tool_calls.length ? ` | calls ${out.tool_calls.map((t) => t.name).join(", ")}` : "");
    const body = "── INPUT ──\n" + (c.input || []).map((m) => `[${m.role}] ${typeof m.content === "string" ? m.content : JSON.stringify(m.content)}`).join("\n\n") +
      "\n\n── OUTPUT ──\n" + (c.error ? `ERROR: ${c.error}` : (typeof out.content === "string" ? out.content : JSON.stringify(out.content))) +
      (out.tool_calls && out.tool_calls.length ? "\n\n── TOOL CALLS ──\n" + JSON.stringify(out.tool_calls, null, 2) : "");
    llm.appendChild(detailsBlock(title, body));
  });
  if (!run.llm_calls.length) llm.textContent = "none";

  const tools = $("#agent-tool-calls");
  tools.innerHTML = "";
  run.tool_calls.forEach((t) => {
    const title = `#${t.step} ${t.tool_name} | ${formatMs(t.latency_ms || 0)} | ${t.status}`;
    const body = "── INPUT ──\n" + JSON.stringify(t.input, null, 2) + "\n\n── OUTPUT ──\n" +
      (t.error ? `ERROR: ${t.error}` : (typeof t.output === "string" ? t.output : JSON.stringify(t.output, null, 2)));
    let parsedOut = null;
    if (!t.error) { try { parsedOut = JSON.parse(unwrapToolOutput(t.output)); if (typeof parsedOut === "string") parsedOut = JSON.parse(parsedOut); } catch (_) { parsedOut = null; } }
    if (hasGeneratedCode(parsedOut)) {       // generator tools: the VHDL as a real code block
      const det = detailsBlock(title, "── INPUT ──\n" + JSON.stringify(t.input, null, 2));
      appendCodeBlocks(det, parsedOut);
      const rest = {}; Object.keys(parsedOut).forEach((k) => { rest[k] = (parsedOut[k] && typeof parsedOut[k] === "object" && typeof parsedOut[k].code === "string") ? { ...parsedOut[k], code: "(shown above)" } : parsedOut[k]; });
      det.appendChild(detailsBlock("rest of the output (JSON)", JSON.stringify(rest, null, 2)));
      tools.appendChild(det);
    } else tools.appendChild(detailsBlock(title, body));
  });
  if (!run.tool_calls.length) tools.textContent = "none";

  $("#agent-result").textContent = run.final_result != null ? JSON.stringify(run.final_result, null, 2) : (run.error || "(no result)");
  renderCodeBlocks("#agent-code-blocks", run.final_result);
  renderUseAsInput(run);
  renderSimulationPanel(run);
  renderImplementationPanel(run);
  renderOrchestratorPanel(run);
  renderTestVectors(run.final_result && run.final_result.validation);

  // Agents that evaluate a spec return suggestions: show them as a list too.
  const suggestionsBlock = $("#agent-suggestions-block");
  if (run.final_result && Array.isArray(run.final_result.suggestions)) {
    renderSuggestions("#agent-suggestions", run.final_result.suggestions);
    suggestionsBlock.classList.remove("hidden");
  } else {
    suggestionsBlock.classList.add("hidden");
  }

  // Resumable agents: a WAITING_FOR_USER result carries the question and the
  // session to continue.
  const fr = run.final_result || {};
  const clarify = $("#agent-clarify");
  if (fr.status === "WAITING_FOR_USER" && fr.session_id) {
    agentSession = { agent: run.agent_name, sessionId: fr.session_id };
    $("#agent-question").textContent = fr.pending_question || "";
    $("#agent-answer").value = "";
    $("#agent-answer-status").textContent = "";
    // Clickable suggestions: the agent's suggested answers if it sends them,
    // otherwise its fix hints. Clicking copies the text into the answer box.
    fillAnswerOptions((Array.isArray(fr.suggested_answers) && fr.suggested_answers.length
      ? fr.suggested_answers : (fr.suggestions || [])));
    $("#agent-answer-btn").textContent = "Answer & resume session";
    clarify.classList.remove("hidden");
  } else if (run.status === "running") {
    // A live run may be paused on a question (orchestrator + spec analyzer).
    let pending = null;
    try { pending = (await (await fetch(`/api/agent-runs/${runId}/question`)).json()).pending; } catch (_) {}
    if (seq !== showRunSeq) return;
    if (pending) {
      const fresh = !agentSession || !agentSession.live || agentSession.runId !== runId || agentSession.question !== pending.question;
      agentSession = { live: true, runId, question: pending.question };
      $("#agent-question").textContent = pending.question || "";
      if (fresh) {
        $("#agent-answer").value = "";
        $("#agent-answer-status").textContent = "";
        fillAnswerOptions(pending.suggestions);
      }
      $("#agent-answer-btn").disabled = false;
      $("#agent-answer-btn").textContent = "Send answer";
      clarify.classList.remove("hidden");
    } else {
      agentSession = null;
      clarify.classList.add("hidden");
    }
  } else {
    agentSession = null;
    clarify.classList.add("hidden");
  }
  renderRunErrors(runId, run, seq);
}

// ── Errors for the FPGA engineer ─────────────────────────────────────
// Every problem the run recorded (GET /api/agent-runs/{id}/errors), grouped
// by requirement, then step, then attempt. Redrawn on every live update and
// shown for every ending (done, needs review, failed, stopped, crashed).
let errCtx = null;   // {runId, run, data, waiting}

// Green "Fixed in ..." tag, red "Still open" tag, grey "Continues" for an error that is still there next round.
function stateTag(i) {
  if (i.state === "fixed") return ` <span class="err-tag fixed">${escapeHtml(i.fixed_label || "Fixed")}</span>`;
  if (i.state === "open") return ' <span class="err-tag open">Still open</span>';
  if (i.state === "carried") return ' <span class="err-tag carried">Continues</span>';
  return "";
}

function specList(items) {
  return `<ul>${items.map((t) => `<li>${escapeHtml(typeof t === "string" ? t : JSON.stringify(t))}</li>`).join("")}</ul>`;
}

// The requirement as a title plus labelled parts, folded when long.
function renderRequirementBody(req) {
  const sp = req.spec;
  let parts = "";
  const line = (label, value) => value === undefined || value === null || value === "" ? "" :
    `<div class="req-line"><span class="req-label">${escapeHtml(label)}</span> ${escapeHtml(String(value))}</div>`;
  const listBlock = (label, v) => `<div class="req-line"><span class="req-label">${escapeHtml(label)} (${v.length})</span></div>${specList(v)}`;
  if (sp) {
    const used = new Set(["status"]);
    const take = (k) => { used.add(k); return sp[k]; };
    parts += line("Name", take("entity_name"));
    parts += line("What it must do", take("description"));
    parts += line("VHDL version", take("vhdl_version"));
    const clk = take("clock"), rst = take("reset");
    if (clk && typeof clk === "object") parts += line("Clock", `${clk.name || ""}${clk.frequency_mhz ? `, ${clk.frequency_mhz} MHz` : ""}${clk.required === false ? " (not used)" : ""}`);
    if (rst && typeof rst === "object") parts += line("Restart", `${rst.name || ""}${rst.type ? `, ${rst.type}` : ""}${rst.active ? `, active ${rst.active}` : ""}`);
    const ports = take("ports");
    if (Array.isArray(ports) && ports.length) {
      parts += listBlock("Inputs and outputs", ports.map((p) =>
        typeof p === "object" ? `${p.name} - ${p.direction || ""}, ${p.width || "?"} bit${p.type ? `, ${p.type}` : ""}` : p));
    }
    [["behavior", "Behaviour"], ["constraints", "Limits"], ["assumptions", "Assumptions"], ["ambiguities", "Unclear points"]].forEach(([k, label]) => {
      const v = take(k);
      if (Array.isArray(v) && v.length) parts += listBlock(label, v);
    });
    Object.keys(sp).filter((k) => !used.has(k) && sp[k] !== null && sp[k] !== "").forEach((k) => {
      const v = sp[k];
      parts += Array.isArray(v) ? (v.length ? listBlock(k, v) : "") : line(k, typeof v === "object" ? JSON.stringify(v) : v);
    });
  } else if (req.text) {
    parts = `<div class="req-text">${escapeHtml(req.text)}</div>`;
  }
  if (!parts) return "";
  const long = parts.length > 900;
  return `<div class="req-card ${long ? "folded" : ""}"><div class="req-body">${parts}</div>` +
    (long ? '<button type="button" class="req-toggle" data-req-toggle>Show more</button>' : "") + "</div>";
}

document.addEventListener("click", (ev) => {
  const b = ev.target.closest("[data-req-toggle]");
  if (!b) return;
  const card = b.closest(".req-card");
  card.classList.toggle("folded");
  b.textContent = card.classList.contains("folded") ? "Show more" : "Show less";
});

async function renderRunErrors(runId, run, seq) {
  const block = $("#agent-errors-block");
  let data;
  try {
    const res = await fetch(`/api/agent-runs/${runId}/errors`);
    if (!res.ok) throw new Error("no data");
    data = await res.json();
  } catch (_) { block.classList.add("hidden"); errCtx = null; $("#agent-errors-pdf").disabled = true; return; }
  if (seq !== showRunSeq) return;
  const running = run.status === "running";
  const waiting = Boolean(agentSession && agentSession.live && agentSession.runId === runId);
  errCtx = { runId, run, data, waiting };
  $("#agent-errors-pdf").disabled = false;
  $("#agent-errors-pdf-status").textContent = "";
  block.classList.remove("hidden");
  block.classList.toggle("clean", data.total === 0);
  const fixedTotal = data.fixed_total || 0;
  $("#agent-errors-summary").textContent =
    (data.total === 0 ? "No open errors" : `${data.total} open error${data.total === 1 ? "" : "s"}`) +
    (fixedTotal ? `, ${fixedTotal} fixed` : "") +
    (running ? " so far (updating live)" : ` | run ${run.status}${data.requirements[0].status ? " · " + data.requirements[0].status : ""}`);

  let html = "";
  const stepsWithErrors = [];
  if (data.stop_reason) html += `<div class="status"><b>Why it stopped:</b> ${escapeHtml(data.stop_reason)}</div>`;
  data.requirements.forEach((req) => {
    const badge = `<span class="err-badge ${req.count ? "" : "zero"}">${req.count} open</span>` +
      (req.fixed_count ? ` <span class="err-badge zero">${req.fixed_count} fixed</span>` : "");
    html += `<div class="err-req">Requirement: ${escapeHtml(req.title)} ${badge} ${req.count ? "" : '<span class="err-ok">no open errors</span>'}</div>`;
    html += renderRequirementBody(req);
    req.notes.forEach((n) => { html += `<div class="status" style="margin-left:8px">${escapeHtml(n)}</div>`; });
    if (req.run_level.length) {
      html += `<details class="err-step" open><summary>Whole run (manager level) <span class="err-badge">${req.run_level.length}</span></summary><div class="err-attempt"><ul>` +
        req.run_level.map((t) => `<li>${escapeHtml(t)}</li>`).join("") + "</ul></div></details>";
    }
    req.steps.forEach((st) => {
      if (st.count) stepsWithErrors.push(st);
      const found = st.found_count || 0;
      html += `<details class="err-step ${st.count ? "" : "zero"}" ${st.count ? "open" : ""}><summary>${escapeHtml(st.label)} ` +
        `<span class="err-badge ${st.count ? "" : "zero"}">${st.count}</span>` +
        (found ? ` <span class="status">${found} found, ${st.fixed_count || 0} fixed, ${st.count} still open</span>` : "") +
        `${st.status ? ` <span class="status">(${escapeHtml(st.status)})</span>` : ""}</summary>`;
      st.attempts.forEach((a) => {
        const lint = a.lint || [];
        const issues = a.issues || [];
        const issueItems = issues.map((i) =>
          `<li class="lint ${i.state === "fixed" ? "fixed" : ""}"><span class="err-code">${escapeHtml(i.code)}</span>${stateTag(i)}<span class="err-detail">${escapeHtml(i.detail)}</span></li>`);
        const lintLi = (i) => i.note
          ? `<li class="note lint"><b>Note, not an error:</b> ${escapeHtml(i.detail)}</li>`
          : `<li class="lint ${i.state === "fixed" ? "fixed" : ""}"><span class="err-code">${escapeHtml(i.code)}</span>` +
            `${i.location ? ` <span class="err-loc">${escapeHtml(i.location)}</span>` : ""}${stateTag(i)}` +
            `<span class="err-detail">${escapeHtml(i.detail)}</span></li>`;
        const lintItems = lint.map(lintLi);
        const rounds = a.rounds || [];
        const roundHtml = rounds.map((r) =>
          `<div class="err-explain"><b>Fix round ${escapeHtml(String(r.round))}${r.max ? ` of ${escapeHtml(String(r.max))}` : ""}` +
          `${r.compiler ? ` (${escapeHtml(r.compiler)})` : ""}:</b><ul>${r.lint.map(lintLi).join("")}</ul></div>`).join("");
        const items = a.errors.map((t, k) => {
          const es = (a.error_states || [])[k] || {};
          return `<li class="${es.state === "fixed" ? "fixed" : ""}">${stateTag(es)}${escapeHtml(t)}</li>`;
        }).concat(issueItems, lintItems, a.notes.map((t) => `<li class="note">${escapeHtml(t)}</li>`));
        const realCount = a.errors.length + issues.length + lint.filter((i) => !i.note).length +
          rounds.reduce((n, r) => n + r.lint.filter((i) => !i.note).length, 0);
        html += `<div class="err-attempt">${a.attempt != null ? `Attempt ${a.attempt}` : "During the run"}` +
          `${a.status ? ` (${escapeHtml(a.status)})` : ""}: ${realCount ? "" : '<span class="err-ok">no errors</span>'}` +
          (items.length ? `<ul>${items.join("")}</ul>` : "") + roundHtml +
          (a.explanation ? `<div class="err-explain"><b>The AI's own explanation:</b> ${escapeHtml(a.explanation)}</div>` : "") +
          (a.suggested_fix ? `<div class="err-explain"><b>The AI suggests:</b> ${escapeHtml(a.suggested_fix)}</div>` : "") + "</div>";
      });
      html += "</details>";
    });
  });
  $("#agent-errors-body").innerHTML = html;

  // Step chooser for "Retry from this step": keep the engineer's choice across redraws.
  const sel = $("#agent-errors-step");
  const previous = sel.value;
  const options = stepsWithErrors.length ? stepsWithErrors : data.requirements.flatMap((r) => r.steps);
  const seenStages = new Set();   // RTL and RTL lint retry from the same step: list it once
  const uniqueOptions = options.filter((s) => !seenStages.has(s.stage) && seenStages.add(s.stage));
  sel.innerHTML = uniqueOptions.map((s) => `<option value="${escapeHtml(s.stage)}">${escapeHtml(s.label)}</option>`).join("");
  if (uniqueOptions.some((s) => s.stage === previous)) sel.value = previous;

  const canAct = waiting || !running;
  $all("#agent-errors-block [data-err-action], #agent-errors-send").forEach((b) => { b.disabled = !canAct; });
  const st = $("#agent-errors-status");
  if (!canAct) {
    st.textContent = "The AI is still working. These buttons switch on when it asks you something or when the run ends.";
    st.classList.remove("error");
  } else if (st.textContent.startsWith("The AI is still working")) {
    st.textContent = waiting ? "The AI is waiting for your answer: your choice is sent to it." : "";
  }
}

// What each button tells the AI: the answer to a waiting run, or the extra
// instruction added to a fresh run.
function errorsInstruction(action) {
  const stepEl = $("#agent-errors-step");
  const stepName = stepEl.value || "";
  const stepLabel = stepEl.selectedOptions[0] ? stepEl.selectedOptions[0].textContent : stepName;
  const extra = $("#agent-errors-text").value.trim();
  const base = {
    "retry-req": "Retry this requirement from the beginning.",
    "retry-step": `Retry starting from the step "${stepName}" (${stepLabel}); keep what came before it.`,
    "skip": "Skip this requirement: stop working on it and report what you have.",
    "manual": "The FPGA engineer will fix this by hand. Stop now and report what is left to fix.",
    "send": "",
  }[action];
  return [base, extra && `Instructions from the FPGA engineer: ${extra}`].filter(Boolean).join(" ");
}

$("#agent-errors-block").addEventListener("click", async (ev) => {
  const btn = ev.target.closest("[data-err-action], #agent-errors-send");
  if (!btn || !errCtx) return;
  const action = btn.id === "agent-errors-send" ? "send" : btn.dataset.errAction;
  const status = $("#agent-errors-status");
  status.classList.remove("error");
  const text = errorsInstruction(action);
  if (!text) { status.textContent = "Type instructions first, or press one of the buttons."; status.classList.add("error"); return; }
  const { runId, run, waiting } = errCtx;
  try {
    if (waiting) {                       // the AI is paused on a question: answer it
      const res = await fetch(`/api/agent-runs/${runId}/answer`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ answer: text }) });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Request failed");
      agentSession = null;
      $("#agent-clarify").classList.add("hidden");
      status.textContent = "Sent to the AI. The run continues.";
      return;
    }
    if (action === "skip" || action === "manual") {   // run is over: nothing on the server to change
      status.textContent = action === "skip"
        ? "Noted here only: the system keeps no 'skipped' flag for finished runs, nothing was changed."
        : "Noted here only. Fix the files by hand, then press 'Retry this requirement' to run again.";
      return;
    }
    const input = { ...(run.input || {}) };      // finished run: start a new run with the same input
    if (run.agent_name === "orchestrator" && input.requirement_text && (action !== "retry-req" || $("#agent-errors-text").value.trim())) {
      input.requirement_text += `\n\n--- Instructions from the FPGA engineer (previous run ${runId.slice(0, 8)}) ---\n${text}`;
    }
    const res = await fetch(`/api/agents/${run.agent_name}/run`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ input }) });
    const data = await res.json();
    if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail));
    status.textContent = `Started a new run ${data.run_id.slice(0, 8)}.`;
    $("#agent-run-btn").disabled = true;
    watchRun(data.run_id, $("#agent-run-status"), $("#agent-run-btn"), run.agent_name);
  } catch (err) {
    status.textContent = `Error: ${err.message}`;
    status.classList.add("error");
  }
});

// "Download as PDF": open a print-only copy of the report (everything
// expanded) in a new window and let the browser's print dialog save it.
// No server work, no new dependencies. Three visible levels:
//   level 1 .p-req   numbered requirement, grey band
//   level 2 .p-step  step / agent, coloured left border
//   level 3 .p-err   one error, boxed, OPEN / FIXED / NOTE tag first
// Print-safe tones close to the on-screen tokens: red #b42318, green #15803d, amber #b45309.
const ERRORS_PRINT_CSS = `
  * { box-sizing: border-box; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
  html, body { background: #fff; color: #111; }
  body { font-family: "Segoe UI", Arial, Helvetica, sans-serif; font-size: 11pt; line-height: 1.4; margin: 16mm 14mm; }
  h1 { font-size: 18pt; margin: 0 0 4px; color: #111; }
  .meta { font-size: 10.5pt; color: #374151; margin: 0 0 14px; padding-bottom: 8px; border-bottom: 2px solid #374151; }
  .meta div { margin: 2px 0; }
  .p-open-count { color: #b42318; font-weight: bold; }
  .p-fixed-count { color: #15803d; font-weight: bold; }
  .p-status { font-weight: bold; padding: 0 6px; border-radius: 3px; color: #fff; background: #6b7280; }
  .p-status-failed { background: #b42318; }
  .p-status-complete { background: #15803d; }
  .p-status-review { background: #b45309; }
  .status { color: #4b5563; font-size: 10.5pt; margin: 2px 0; }
  .p-stop { margin: 0 0 12px; padding: 8px 10px; background: #fff4dc; border: 1px solid #d99a1a; border-left: 5px solid #b45309; color: #111; font-size: 11pt; break-inside: avoid; }
  .p-stop b { color: #b45309; }
  /* level 1: requirement */
  .p-req { margin: 18px 0 6px; padding: 6px 10px; background: #e5e7eb; border-left: 5px solid #374151; font-size: 13pt; font-weight: bold; color: #111; break-after: avoid; }
  .p-num { display: inline-block; min-width: 1.6em; color: #374151; }
  .req-card { margin: 4px 0 8px 16px; padding: 6px 10px; border: 1px solid #cbd5e1; background: #f8fafc; font-size: 10pt; color: #374151; }
  .req-card .req-body { max-height: none; overflow: visible; }
  .req-label { font-weight: bold; margin-right: 4px; color: #111; }
  .req-line { margin: 2px 0; }
  .req-card ul { margin: 2px 0 4px; padding-left: 18px; }
  .req-text { white-space: pre-wrap; overflow-wrap: anywhere; }
  /* level 2: step / agent */
  .p-step { margin: 10px 0 0 16px; padding: 2px 0 2px 10px; border-left: 4px solid #9ca3af; }
  .p-step.p-step-open { border-left-color: #b42318; }
  .p-step.p-step-clear { border-left-color: #15803d; }
  .p-step summary { font-weight: bold; font-size: 11.5pt; color: #111; list-style: none; break-after: avoid; }
  .p-step summary::-webkit-details-marker { display: none; }
  .p-step.zero summary { color: #4b5563; font-weight: bold; }
  .err-attempt { margin: 4px 0 0 10px; font-size: 10.5pt; color: #374151; }
  .err-attempt > ul { margin: 4px 0 6px; padding-left: 14px; list-style: none; }
  /* level 3: one error */
  .p-err { display: block; margin: 0 0 6px; padding: 5px 8px; border: 1px solid #cbd5e1; border-radius: 4px; background: #f8fafc; color: #111; white-space: pre-wrap; overflow-wrap: anywhere; word-break: break-word; break-inside: avoid; page-break-inside: avoid; }
  .p-err.p-open { border-color: #e4a3a3; background: #fdf2f2; }
  .p-err.p-fixed { border-color: #a3d3b3; background: #f1faf4; color: #4b5563; }
  .p-err.p-fixed .err-detail, .p-err.p-fixed .p-text { text-decoration: line-through; }
  .p-err.p-note { border-color: #cbd5e1; background: #f8fafc; color: #4b5563; font-style: italic; }
  .p-tag { display: inline-block; margin-right: 6px; padding: 0 6px; border-radius: 3px; font-size: 9pt; font-weight: bold; font-style: normal; color: #fff; background: #6b7280; vertical-align: 1px; text-decoration: none; }
  .p-tag.open { background: #b42318; }
  .p-tag.fixed { background: #15803d; }
  .err-tag { display: inline-block; padding: 0 5px; margin: 0 4px 0 0; border-radius: 3px; font-size: 9pt; font-weight: bold; text-decoration: none; }
  .err-tag.fixed { color: #15803d; border: 1px solid #15803d; }
  .err-tag.carried { color: #4b5563; border: 1px solid #9ca3af; font-weight: normal; }
  .err-code { display: inline-block; padding: 0 5px; border-radius: 3px; border: 1px solid #9ca3af; background: #fff; font-family: Consolas, "Courier New", monospace; font-size: 9.5pt; color: #111; }
  .err-loc { display: inline-block; padding: 0 5px; margin-left: 4px; border-radius: 3px; background: #b42318; color: #fff; font-family: Consolas, "Courier New", monospace; font-size: 9.5pt; }
  .err-detail { display: block; margin-top: 2px; }
  .err-explain { margin: 4px 0 6px 10px; padding: 5px 8px; border-left: 3px solid #9ca3af; background: #f8fafc; color: #111; white-space: pre-wrap; overflow-wrap: anywhere; break-inside: avoid; font-size: 10.5pt; }
  .err-explain ul { margin: 2px 0 4px; padding-left: 14px; list-style: none; }
  .err-ok { color: #15803d; font-weight: bold; }
  .err-badge { display: inline-block; min-width: 18px; padding: 0 6px; margin-left: 4px; border-radius: 9px; background: #b42318; color: #fff; font-size: 9.5pt; font-weight: bold; text-align: center; vertical-align: 1px; }
  .err-badge.zero { background: #15803d; }
  .req-toggle, button { display: none; }
  @page { margin: 12mm; }
`;

// Colour class for the overall status word (same meaning as the on-screen badges:
// red = failed / gave up, green = done, amber = done but needs a human look).
function printStatusClass(status) {
  const s = String(status || "").toLowerCase();
  if (s.includes("fail") || s.includes("crash") || s.includes("stop")) return "p-status-failed";
  if (s.includes("review")) return "p-status-review";
  if (s.includes("complete") || s === "done") return "p-status-complete";
  return "";
}

// Add the print-only classes and tags to a copy of the panel body. The
// on-screen panel is never touched.
function decorateErrorsCopy(copy) {
  // Level 1: number each requirement heading.
  copy.querySelectorAll(".err-req").forEach((el, i) => {
    el.classList.add("p-req");
    el.insertAdjacentHTML("afterbegin", `<span class="p-num">${i + 1}.</span> `);
  });
  // Level 2: colour each step by its open count (badge text "0" or class zero = clear).
  copy.querySelectorAll("details.err-step").forEach((d) => {
    d.classList.add("p-step");
    const badge = d.querySelector("summary .err-badge");
    const clear = d.classList.contains("zero") || (badge && badge.classList.contains("zero"));
    d.classList.add(clear ? "p-step-clear" : "p-step-open");
  });
  // Level 3: every error line becomes a box with an OPEN / FIXED / NOTE tag first.
  copy.querySelectorAll(".err-attempt li, .err-explain li").forEach((li) => {
    li.classList.add("p-err");
    let kind = "open", label = "OPEN";
    if (li.classList.contains("fixed")) { kind = "fixed"; label = "FIXED"; }
    else if (li.classList.contains("note")) { kind = "note"; label = "NOTE"; }
    li.classList.add(`p-${kind}`);
    const oldOpen = li.querySelector(".err-tag.open");   // "Still open" is now the OPEN tag
    if (oldOpen) oldOpen.remove();
    li.insertAdjacentHTML("afterbegin", `<span class="p-tag ${kind}">${label}</span>`);
  });
  // "Why it stopped" becomes an amber note box.
  copy.querySelectorAll(":scope > .status").forEach((el) => {
    const b = el.querySelector("b");
    if (b && b.textContent.startsWith("Why it stopped")) el.classList.add("p-stop");
  });
  return copy;
}

// "YYYY-MM-DD HH:MM" in the owner's local time from an epoch-seconds number or an
// ISO string; "" when missing or unreadable.
function localStamp(value) {
  if (value === null || value === undefined || value === "") return "";
  const d = new Date(typeof value === "number" ? value * 1000 : value);
  if (Number.isNaN(d.getTime())) return "";
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

// File name for the report: <design name>_<YYYY-MM-DD_HH-MM> (letters, digits,
// dash, underscore only, at most 60 chars of name), else errors-<runid8>.
function reportFileBase(runId, data) {
  const slug = String(data.requirement_name || "").trim().toLowerCase()
    .replace(/\s+/g, "_").replace(/[^a-z0-9_-]/g, "").replace(/_+/g, "_").replace(/^[_-]+|[_-]+$/g, "").slice(0, 60);
  const stamp = localStamp(data.started_at).replace(" ", "_").replace(":", "-");
  return slug && stamp ? `${slug}_${stamp}` : `errors-${runId.slice(0, 8)}`;
}

// The report as one HTML string (title block + decorated copy of the panel),
// shared by the PDF download and the print-window fallback.
function buildErrorsReport() {
  const { runId, run, data } = errCtx;
  const title = reportFileBase(runId, data);
  const startedText = localStamp(data.started_at);

  // Copy the panel body, open every folded or collapsed part, then add the print levels and tags.
  const copy = $("#agent-errors-body").cloneNode(true);
  copy.querySelectorAll("details").forEach((d) => d.setAttribute("open", ""));
  copy.querySelectorAll(".req-card.folded").forEach((c) => c.classList.remove("folded"));
  copy.querySelectorAll(".req-toggle").forEach((b) => b.remove());
  decorateErrorsCopy(copy);

  const now = new Date();
  const when = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")} ` +
    `${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}`;
  // Summary line with coloured counts and status, same facts as the on-screen line.
  const fixedTotal = data.fixed_total || 0;
  const reqStatus = (data.requirements[0] && data.requirements[0].status) || "";
  const overall = reqStatus || run.status || "";
  const summary =
    (data.total === 0 ? '<span class="p-fixed-count">No open errors</span>'
      : `<span class="p-open-count">${data.total} open error${data.total === 1 ? "" : "s"}</span>`) +
    (fixedTotal ? `, <span class="p-fixed-count">${fixedTotal} fixed</span>` : "") +
    (run.status === "running" ? " so far (still running)" : ` | run ${escapeHtml(run.status || "")}`) +
    (overall ? ` <span class="p-status ${printStatusClass(overall)}">${escapeHtml(overall)}</span>` : "");
  const body = `<h1>Errors for the FPGA engineer</h1>` +
    `<div class="meta">` +
    (data.requirement_name ? `<div><b>Requirement:</b> ${escapeHtml(data.requirement_name)}</div>` : "") +
    (startedText ? `<div><b>Run started:</b> ${escapeHtml(startedText)}</div>` : "") +
    `<div><b>Run:</b> ${escapeHtml(runId)}${run.agent_name ? ` (${escapeHtml(run.agent_name)})` : ""}</div>` +
    `<div><b>Summary:</b> ${summary}</div>` +
    `<div><b>Printed:</b> ${escapeHtml(when)}</div>` +
    `</div>` +
    (data.total === 0 && !copy.innerHTML.trim() ? '<p class="status">No open errors were recorded for this run.</p>' : "") +
    copy.innerHTML;
  return { title, body };
}

// Prefix every selector in ERRORS_PRINT_CSS with the hidden container's id so the
// report styles cannot leak onto the page while the PDF is being drawn.
function scopePrintCss(css, prefix) {
  return css.replace(/@page\s*\{[^}]*\}/g, "").replace(/([^{}]+)\{/g, (m, sel) => {
    const scoped = sel.split(",").map((s) => {
      s = s.trim();
      if (!s) return "";
      if (s === "html" || s === "body" || s === "html, body") return prefix;
      return `${prefix} ${s}`;
    }).filter(Boolean).join(", ");
    return `${scoped} {`;
  });
}

// Fallback when the PDF library is missing or fails: open the report in a new
// window and let the browser's print dialog save it.
function printErrorsReport() {
  const note = $("#agent-errors-pdf-status");
  if (!errCtx) { note.textContent = "Load a run first."; return; }
  const { title, body } = buildErrorsReport();
  const win = window.open("", "_blank");
  if (!win) {
    note.textContent = "Your browser blocked the print window. Allow popups for this page, then press the button again.";
    return;
  }
  win.document.open();
  win.document.write(`<!DOCTYPE html><html><head><meta charset="utf-8"><title>${escapeHtml(title)}</title>` +
    `<style>${ERRORS_PRINT_CSS}</style></head><body>${body}</body></html>`);
  win.document.close();
  win.document.title = title;
  // Short pause so the new window has laid the page out before the print dialog opens.
  setTimeout(() => { try { win.focus(); win.print(); } catch (_) { /* window closed early */ } }, 250);
}

// Main path: draw the report in a hidden box on this page and download it as
// errors-<runid8>.pdf with html2pdf.js (bundled in static/vendor, no internet needed).
const PDF_RENDER_ID = "agent-errors-pdf-render";
async function downloadErrorsPdf() {
  const note = $("#agent-errors-pdf-status");
  const btn = $("#agent-errors-pdf");
  note.textContent = "";
  if (!errCtx) { note.textContent = "Load a run first."; return; }
  if (typeof html2pdf !== "function") {
    note.textContent = "The PDF library did not load (static/vendor/html2pdf.bundle.min.js). Opening the print view instead.";
    printErrorsReport();
    return;
  }
  const { title, body } = buildErrorsReport();
  const oldLabel = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Building PDF…";

  // Off-screen wrapper holding the report box (A4 width minus the 10 mm margins)
  // with the report CSS scoped to it. Only the inner box is handed to html2pdf, so
  // its copy is not carried off-canvas by the wrapper's offset.
  const wrap = document.createElement("div");
  wrap.setAttribute("aria-hidden", "true");
  wrap.style.cssText = "position:absolute; left:-10000px; top:0; width:190mm; overflow:visible;";
  const box = document.createElement("div");
  box.id = PDF_RENDER_ID;
  box.style.cssText = "width:190mm; background:#fff;";
  box.innerHTML = `<style>${scopePrintCss(ERRORS_PRINT_CSS, "#" + PDF_RENDER_ID)}` +
    `#${PDF_RENDER_ID} { margin:0; padding:2px; width:190mm; }` +
    `#${PDF_RENDER_ID} .p-err, #${PDF_RENDER_ID} .err-explain, #${PDF_RENDER_ID} .p-stop, #${PDF_RENDER_ID} .p-req { page-break-inside: avoid; break-inside: avoid; }` +
    `#${PDF_RENDER_ID} .err-explain, #${PDF_RENDER_ID} .req-text, #${PDF_RENDER_ID} .req-line { word-break: break-word; }</style>` + body;
  wrap.appendChild(box);
  document.body.appendChild(wrap);
  try {
    await html2pdf().set({
      filename: `${title}.pdf`,
      margin: 10,
      image: { type: "jpeg", quality: 0.95 },
      html2canvas: { scale: 2, useCORS: true },
      jsPDF: { unit: "mm", format: "a4", orientation: "portrait" },
      pagebreak: { mode: ["avoid-all", "css", "legacy"] },
    }).from(box).save();
    note.textContent = "";
  } catch (err) {
    note.textContent = `Could not build the PDF (${err && err.message ? err.message : "unknown error"}). Opening the print view instead.`;
    printErrorsReport();
  } finally {
    wrap.remove();
    btn.textContent = oldLabel;
    btn.disabled = !errCtx;
  }
}

$("#agent-errors-pdf").addEventListener("click", downloadErrorsPdf);

// Clickable suggested answers: clicking copies the text into the answer box.
function fillAnswerOptions(suggestions) {
  const options = (suggestions || []).filter((s) => typeof s === "string" && s.trim());
  const optList = $("#agent-answer-options");
  optList.innerHTML = "";
  options.forEach((text) => {
    const li = document.createElement("li");
    li.textContent = text;
    li.title = "Click to put this in the answer box";
    li.addEventListener("click", () => {
      const box = $("#agent-answer");
      box.value = text;
      box.focus();
    });
    optList.appendChild(li);
  });
  $("#agent-answer-options-label").classList.toggle("hidden", !options.length);
}

let agentSession = null;

$("#agent-answer-btn").addEventListener("click", async () => {
  const status = $("#agent-answer-status");
  const answer = $("#agent-answer").value;
  status.classList.remove("error");
  if (!agentSession) { status.textContent = "No session waiting."; status.classList.add("error"); return; }
  if (!answer.trim()) { status.textContent = "Type an answer first."; status.classList.add("error"); return; }
  if (agentSession.live) {
    // The run is still going and waiting: hand it the answer, same timeline.
    $("#agent-answer-btn").disabled = true;
    try {
      const res = await fetch(`/api/agent-runs/${agentSession.runId}/answer`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ answer }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Request failed");
      agentSession = null;
      $("#agent-clarify").classList.add("hidden");
      $("#agent-run-status").textContent = "answer sent — the run continues...";
    } catch (err) {
      status.textContent = `Error: ${err.message}`;
      status.classList.add("error");
      $("#agent-answer-btn").disabled = false;
    }
    return;
  }
  status.textContent = "Resuming...";
  $("#agent-answer-btn").disabled = true;
  try {
    const res = await fetch(`/api/agents/${agentSession.agent}/resume`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: agentSession.sessionId, answer }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Request failed");
    $("#agent-clarify").classList.add("hidden");
    watchRun(data.run_id, $("#agent-run-status"), $("#agent-answer-btn"), agentSession.agent);
  } catch (err) {
    status.textContent = `Error: ${err.message}`;
    status.classList.add("error");
    $("#agent-answer-btn").disabled = false;
  }
});

// ── Example requirements (agent lab) ─────────────────────────────────
const EXAMPLE_SPECS = [
  {
    label: "Synchronous FIFO",
    text: `Design a synchronous FIFO in VHDL.
- DATA_WIDTH parameter, default 8
- DEPTH parameter, default 16
- Single clock domain, clk, active-high synchronous reset rst
- Inputs: wr_en, rd_en, din[DATA_WIDTH-1:0]
- Outputs: dout[DATA_WIDTH-1:0], full, empty
- Must not allow writes when full or reads when empty`,
  },
  {
    label: "UART Transmitter",
    text: `Design a UART transmitter entity.
- Inputs: clk (50 MHz), rst_n (active-low async reset), tx_start, tx_data[7:0]
- Output: tx_serial, tx_busy
- Configurable baud rate via BAUD_RATE parameter, default 115200
- Frame format: 1 start bit, 8 data bits, no parity, 1 stop bit
- tx_busy must be asserted for the full duration of a transmission
- Must ignore tx_start while a transmission is in progress`,
  },
  {
    label: "8-bit Up/Down Counter",
    text: `Design an 8-bit up/down counter.
- Inputs: clk, rst (active-high sync reset), en, up_down (1 = count up, 0 = count down)
- Output: count[7:0]
- Counter should saturate at 0xFF and 0x00 rather than wrapping around
- Only increments/decrements when en is asserted`,
  },
  {
    label: "SPI Master",
    text: `Design an SPI master controller, Mode 0 (CPOL=0, CPHA=0).
- Inputs: clk (100 MHz system clock), rst_n, start, data_in[7:0], miso
- Outputs: sclk, mosi, cs_n, data_out[7:0], done
- SCLK_DIV parameter to derive sclk frequency from system clk, default divide-by-4
- Single chip-select cs_n, active-low, asserted for the whole 8-bit transfer
- done pulses for one clk cycle when the 8-bit transfer completes`,
  },
];

// ── Observability tab ────────────────────────────────────────────────
// Two views. "Run trace": a tree of everything one run did (left) and the
// selected row's input / output / attributes (right). "All LLM calls": the
// flat log of every model call. Read-only; uses GET /api/agent-runs,
// /api/agent-runs/{id}, /api/agents and /api/traces only.

function obsSvg(d) {
  return `<svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
}
const OBS_ICONS = {
  run: obsSvg('<path d="M4 2.5v8a2 2 0 0 0 2 2h3M4 6h5"/><circle cx="11.5" cy="6" r="1.6"/><circle cx="11.5" cy="12.5" r="1.6"/>'),
  llm: obsSvg('<circle cx="8" cy="8" r="5.5"/><path d="M8 5v6M5.4 6.5l5.2 3M10.6 6.5l-5.2 3"/>'),
  step: obsSvg('<path d="M6.8 9.2a2.6 2.6 0 0 0 3.7 0l2-2a2.6 2.6 0 0 0-3.7-3.7l-.8.8"/><path d="M9.2 6.8a2.6 2.6 0 0 0-3.7 0l-2 2a2.6 2.6 0 0 0 3.7 3.7l.8-.8"/>'),
  tool: obsSvg('<path d="M10.2 2.2a3.3 3.3 0 0 0-3.9 4.4L2.4 10.5a1.5 1.5 0 0 0 2.1 2.1l3.9-3.9a3.3 3.3 0 0 0 4.4-3.9L10.7 6.9 9.1 5.3z"/>'),
  event: obsSvg('<circle cx="8" cy="8" r="2.5"/>'),
  user: obsSvg('<circle cx="8" cy="5.5" r="2.5"/><path d="M3 13.5a5 5 0 0 1 10 0"/>'),
  system: obsSvg('<path d="M3 4h10M3 8h10M3 12h6"/>'),
  reason: obsSvg('<path d="M6 12.5h4M6.5 14.5h3M5.2 10a4.2 4.2 0 1 1 5.6 0c-.5.5-.8 1-.8 1.5H6c0-.5-.3-1-.8-1.5z"/>'),
  clock: obsSvg('<circle cx="8" cy="9" r="5"/><path d="M8 6.5V9l1.6 1.2M6.5 2h3"/>'),
  copy: obsSvg('<rect x="5.5" y="5.5" width="8" height="8" rx="1.5"/><path d="M10.5 5.5v-2a1 1 0 0 0-1-1h-6a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2"/>'),
  token: obsSvg('<ellipse cx="8" cy="8" rx="5" ry="2.6"/>'),
  knowledge: KNOWLEDGE_ICON,   // a knowledge service look-up (same book as the timeline badge)
};
const OBS_ROLES = {
  system: ["System", "system"], human: ["User", "user"], user: ["User", "user"],
  ai: ["AI", "llm"], assistant: ["AI", "llm"], tool: ["Tool result", "tool"],
};
const OBS_EVENT_NAMES = {
  run_started: "run started", run_completed: "run finished", run_failed: "run failed", run_stopped: "run stopped",
  run_resumed: "run resumed", stop_requested: "stop requested", question: "question to you", answer: "your answer",
  state: "saved state", error: "error", progress: "progress", knowledge: KNOWLEDGE_LABEL,
};
const OBS_CLAMP_CHARS = 1500, OBS_CLAMP_LINES = 20;

let obsReady = false, obsRun = null, obsRoot = null, obsNodes = [], obsSelected = null, obsLoadSeq = 0;

function obsDur(ms) { return `${(Number(ms) / 1000).toFixed(2)}s`; }
function obsTok(n) {
  if (n < 1000) return String(n);
  return n < 1e6 ? `${(n / 1000).toFixed(2)}K` : `${(n / 1e6).toFixed(2)}M`;
}
function obsStamp(sec) {
  const d = new Date(sec * 1000), two = (v) => String(v).padStart(2, "0");
  return `${two(d.getMonth() + 1)}/${two(d.getDate())} ${d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}`;
}
function obsFullTime(sec) { return sec == null ? null : new Date(sec * 1000).toLocaleString(); }
function obsShortModel(model) { return String(model || "AI model").split("/").pop(); }
function obsOneLine(text) { return String(text || "").replace(/\s+/g, " ").trim().slice(0, 240); }
function obsValueText(v) {
  if (v == null) return "";
  return typeof v === "string" ? v : JSON.stringify(v, null, 2);
}
// Message content is a string, or a list of {type:"text", text} blocks.
function obsContentText(c) {
  if (c == null) return "";
  if (typeof c === "string") return c;
  if (Array.isArray(c) && c.length && c.every((b) => b && typeof b === "object" && typeof b.text === "string")) {
    return c.map((b) => b.text).join("\n");
  }
  return JSON.stringify(c, null, 2);
}
// The model's stated reasoning, when the saved answer carries one: a
// <think>…</think> prefix, or a JSON answer with a "reasoning"/"reason" text.
function obsSplitReasoning(text) {
  const think = /^\s*<think>([\s\S]*?)<\/think>\s*/.exec(text);
  if (think) return { reasoning: think[1].trim(), rest: text.slice(think[0].length) };
  const body = text.trim().replace(/^```(?:json)?\s*/, "").replace(/```\s*$/, "");
  if (body.startsWith("{")) {
    try {
      const obj = JSON.parse(body);
      const why = obj && (obj.reasoning || obj.reason);
      if (typeof why === "string" && why.trim()) return { reasoning: why.trim(), rest: text };
    } catch (_) { /* not JSON: no reasoning to show */ }
  }
  return { reasoning: "", rest: text };
}

// ── building the tree from one run's recorded events ──
// Events arrive ordered by step. `data.path` lists the names of the steps an
// event happened inside, so a row hangs under the latest step with that name
// one level up. A worker's own steps hang under the tool call that started it.
function obsBuildTree(run, listRow) {
  const mk = (kind, name, extra) => Object.assign({
    kind, name: String(name || kind), tag: "", durMs: null, status: null, tokIn: null, tokOut: null,
    ts: null, step: null, id: null, event: null, rec: null, path: null, children: [], parent: null,
  }, extra);
  const add = (parent, node) => { node.parent = parent; parent.children.push(node); return node; };
  const group = (list) => {
    const map = new Map();
    (list || []).forEach((c) => { if (!map.has(c.step)) map.set(c.step, []); map.get(c.step).push(c); });
    return map;
  };
  const take = (map, step, pred) => {
    const arr = map.get(step) || [];
    const i = pred ? arr.findIndex(pred) : 0;
    return i >= 0 && i < arr.length ? arr.splice(i, 1)[0] : null;
  };
  const final = run.final_result && typeof run.final_result === "object" ? run.final_result : {};
  const root = mk("run", run.agent_name || "run", {
    id: run.id, ts: run.started_at, status: run.status, run,
    tag: (listRow && listRow.requirement_title) || "",
    durMs: run.duration_ms != null ? run.duration_ms : null,
    agentStatus: final.status || null,
  });
  const llmRecs = group(run.llm_calls), toolRecs = group(run.tool_calls);
  const lastAt = [];            // lastAt[d] = latest step row at depth d
  const openTools = new Map();  // "step|tool" -> tool row waiting for its result
  const toolNodes = [];
  const knowledgeNodes = [];    // knowledge service look-ups, placed after the loop

  const parentFor = (path) => {
    if (!Array.isArray(path) || !path.length) return root;
    const direct = lastAt[path.length - 1];
    if (direct && direct.name === path[path.length - 1]) return direct;
    for (let d = Math.min(path.length, lastAt.length) - 1; d >= 0; d--) if (lastAt[d]) return lastAt[d];
    return root;
  };
  // Older runs were saved without `data.path`: there a row hangs under the
  // latest earlier step or tool call whose time span contains it.
  const spans = [];
  const spanParent = (t) => {
    while (spans.length) {
      const top = spans[spans.length - 1];
      if (t >= top.from - 0.002 && t <= top.to) return top.node;
      spans.pop();
    }
    return root;
  };
  // A step that ran inside a tool call (a worker's own step): the latest tool
  // row under the same parent that had already started when the step ended.
  const toolHost = (parent, endTs) => {
    for (let i = parent.children.length - 1; i >= 0; i--) {
      const c = parent.children[i];
      if (c.kind === "tool" && c.ts != null && c.ts <= endTs + 0.5) return c;
    }
    return parent;
  };
  const llmNode = (step, d, e, rec) => mk("llm", obsShortModel((d && d.model) || (rec && rec.model) || run.model), {
    id: (rec && rec.id) || (e && e.id), step, event: e, rec, path: d && d.path,
    ts: e ? e.timestamp : null, status: (e && e.status) || (rec && rec.status),
    durMs: e && e.duration_ms != null ? e.duration_ms : rec ? rec.latency_ms : null,
    tokIn: d && d.input_tokens != null ? d.input_tokens : rec ? rec.input_tokens : null,
    tokOut: d && d.output_tokens != null ? d.output_tokens : rec ? rec.output_tokens : null,
  });
  const toolNode = (step, name, d, e, rec) => mk("tool", name || "tool", {
    id: (rec && rec.id) || (e && e.id), step, event: e, rec, path: d && d.path,
    ts: e ? e.timestamp : null, status: rec ? rec.status : "running", durMs: rec ? rec.latency_ms : null,
  });

  for (const e of run.events || []) {
    const d = e.data && typeof e.data === "object" && !Array.isArray(e.data) ? e.data : {};
    const hasPath = Array.isArray(d.path);
    const path = hasPath ? d.path : [];
    const secs = (e.duration_ms || 0) / 1000;
    switch (e.event_type) {
      case "agent_step": {
        const node = mk("step", d.node || "step", {
          id: e.id, step: e.step, event: e, path, ts: e.timestamp, status: e.status, durMs: e.duration_ms,
        });
        if (!hasPath) {
          add(spanParent(e.timestamp - secs / 2), node);
          spans.push({ node, from: e.timestamp - secs, to: e.timestamp });
          break;
        }
        const parent = parentFor(path);
        add(parent === root ? root : toolHost(parent, e.timestamp), node);
        lastAt[path.length] = node;
        lastAt.length = path.length + 1;
        break;
      }
      case "llm_call":
        add(hasPath ? parentFor(path) : spanParent(e.timestamp - secs / 2), llmNode(e.step, d, e, take(llmRecs, e.step)));
        break;
      case "tool_call": {
        const rec = take(toolRecs, e.step, (c) => c.tool_name === d.tool) || take(toolRecs, e.step);
        const node = add(hasPath ? parentFor(path) : spanParent(e.timestamp), toolNode(e.step, d.tool, d, e, rec));
        node.args = d.input;
        if (!hasPath && rec && rec.latency_ms != null) {
          spans.push({ node, from: e.timestamp, to: e.timestamp + rec.latency_ms / 1000 });
        }
        openTools.set(`${e.step}|${d.tool}`, node);
        toolNodes.push(node);
        break;
      }
      case "tool_result": {
        const key = `${e.step}|${d.tool}`;
        let node = openTools.get(key);
        if (node) openTools.delete(key);
        else {
          node = add(parentFor(path), toolNode(e.step, d.tool, d, e, take(toolRecs, e.step)));
          toolNodes.push(node);
        }
        node.resultEvent = e;
        node.status = e.status || node.status;
        if (e.duration_ms != null) node.durMs = e.duration_ms;
        break;
      }
      case "knowledge": {   // placed in the tree below, once every step row exists
        const k = knowledgeSummary(e);
        knowledgeNodes.push(mk("knowledge", KNOWLEDGE_LABEL, {
          id: e.id, step: e.step, event: e, ts: e.timestamp, status: e.status, tag: k.brief,
          durMs: k.secs != null ? k.secs * 1000 : null,
        }));
        break;
      }
      case "agent_input": {
        const node = toolNodes.filter((t) => t.name === d.stage && t.step === e.step).pop() ||
          toolNodes.filter((t) => t.name === d.stage && t.workerInput === undefined).pop();
        if (node) { node.workerInput = d.input; break; }
      }
      // falls through: no matching tool row, keep it as its own row
      case "agent_output": {
        if (e.event_type === "agent_output") {
          const node = toolNodes.filter((t) => t.name === d.stage && t.workerOutput === undefined).pop();
          if (node) { node.workerOutput = d.output; node.workerStatus = e.status; break; }
        }
      }
      // falls through
      default: {
        const base = OBS_EVENT_NAMES[e.event_type] || String(e.event_type || "event").replace(/_/g, " ");
        add(root, mk("event", d.stage ? `${base} · ${d.stage}` : base, {
          id: e.id, step: e.step, event: e, ts: e.timestamp, status: e.status, durMs: e.duration_ms,
        }));
      }
    }
  }
  // A knowledge service look-up happens inside a step (the RTL, testbench or
  // test-vector worker's write step) but is saved without `data.path`: it goes under the shortest step
  // whose time span holds it, in time order (before that step's model call).
  // In a run still going that step's row is not saved yet: then under the
  // latest tool call still open, else under the run. The worker call it
  // happened in (a row that starts closed) says how many times it was asked.
  if (knowledgeNodes.length) {
    const stepNodes = [];
    const collect = (n) => n.children.forEach((c) => { if (c.kind === "step") stepNodes.push(c); collect(c); });
    collect(root);
    knowledgeNodes.forEach((k) => {
      let host = null;
      stepNodes.forEach((s) => {
        const ms = s.durMs || 0;
        if (k.ts <= s.ts && k.ts >= s.ts - ms / 1000 - 0.002 && (!host || ms < (host.durMs || 0))) host = s;
      });
      if (!host) host = toolNodes.filter((t) => !t.resultEvent && t.ts != null && t.ts <= k.ts).pop() || root;
      const at = host.children.findIndex((c) => c.ts != null && c.ts > k.ts);
      host.children.splice(at < 0 ? host.children.length : at, 0, k);
      k.parent = host;
      let call = host;
      while (call && call.kind !== "tool") call = call.parent;
      if (call) { call.asked = (call.asked || 0) + 1; call.tag = `${KNOWLEDGE_LABEL} asked ${call.asked} time${call.asked === 1 ? "" : "s"}`; }
    });
  }
  // Saved calls that have no matching event still get a row.
  [...llmRecs.values()].flat().sort((a, b) => a.step - b.step)
    .forEach((rec) => add(root, llmNode(rec.step, null, null, rec)));
  [...toolRecs.values()].flat().sort((a, b) => a.step - b.step)
    .forEach((rec) => { add(root, toolNode(rec.step, rec.tool_name, null, null, rec)).args = rec.input; });

  // A step whose only content is one model call is shown as that model call.
  let tokIn = 0, tokOut = 0, anyTok = false;
  const tidy = (node, depth) => {
    node.children = node.children.map((c) => {
      if (c.kind === "step" && c.children.length === 1 && c.children[0].kind === "llm") {
        const call = c.children[0];
        call.tag = c.name === "model" ? "" : c.name;
        call.stepEvent = c.event;
        call.parent = node;
        return call;
      }
      return c;
    });
    node.open = depth <= 1;
    node.hay = `${node.name} ${node.tag}`.toLowerCase();
    if (node.kind === "llm" && (node.tokIn != null || node.tokOut != null)) {
      anyTok = true; tokIn += node.tokIn || 0; tokOut += node.tokOut || 0;
    }
    node.children.forEach((c) => tidy(c, depth + 1));
  };
  tidy(root, 0);
  if (anyTok) { root.tokIn = tokIn; root.tokOut = tokOut; }
  return root;
}

function obsIsError(n) {
  const s = String(n.status || "").toLowerCase();
  return s === "error" || s === "failed" || (n.kind === "event" && n.event && ["error", "run_failed"].includes(n.event.event_type));
}
function obsPillHtml(n) {
  if (n.tokIn == null && n.tokOut == null) return "";
  const total = (n.tokIn || 0) + (n.tokOut || 0);
  const tip = `tokens: ${n.tokIn != null ? n.tokIn : "?"} sent to the model, ${n.tokOut != null ? n.tokOut : "?"} in its answer`;
  return `<span class="obs-pill" title="${escapeHtml(tip)}">${OBS_ICONS.token}${escapeHtml(obsTok(total))}</span>`;
}
function obsNodeHtml(n) {
  n.idx = obsNodes.push(n) - 1;
  const kids = n.children.length > 0;
  const durText = n.durMs != null ? obsDur(n.durMs)
    : n.kind === "run" ? (n.status === "running" ? "running" : "")
      : n.kind === "tool" && !n.resultEvent && !n.rec ? "no result" : "";
  const dur = durText
    ? `<span class="obs-dur${n.kind === "run" ? " obs-dur-run" : ""}">${n.kind === "run" ? OBS_ICONS.clock : ""}${escapeHtml(durText)}</span>` : "";
  const meta = dur + obsPillHtml(n);
  const twoLine = n.kind === "run" || n.kind === "llm";
  const name = `<span class="obs-name">${escapeHtml(n.name)}</span>`;
  const stamp = n.kind === "run" && n.ts != null ? `<span class="obs-stamp">${escapeHtml(obsStamp(n.ts))}</span>` : "";
  const tag = n.tag ? `<span class="obs-tag">${escapeHtml(n.tag)}</span>` : "";
  const state = n.kind === "run" && n.agentStatus ? `<span class="obs-state">${escapeHtml(n.agentStatus)}</span>` : "";
  const lines = twoLine
    ? `<span class="obs-line">${name}${stamp}${n.kind === "llm" ? tag : ""}</span>` +
      (n.kind === "run" && n.tag ? `<span class="obs-line obs-line-sub">${tag}</span>` : "") +
      `<span class="obs-line obs-line-meta">${meta}${state}</span>`
    : `<span class="obs-line">${name}${tag}${meta}</span>`;
  const title = `${n.name}${n.tag ? " · " + n.tag : ""}${n.status ? " · " + n.status : ""}`;
  return `<div class="obs-node${n.open ? "" : " closed"}" data-n="${n.idx}">` +
    `<div class="obs-row obs-k-${n.kind}${obsIsError(n) ? " obs-err" : ""}" data-n="${n.idx}" tabindex="0" title="${escapeHtml(title)}">` +
    `<span class="obs-ico obs-ico-${n.kind}">${OBS_ICONS[n.kind] || OBS_ICONS.event}</span>` +
    `<span class="obs-main">${lines}</span>` +
    (kids ? `<button type="button" class="obs-chev" title="Open or close this group (${n.children.length})" aria-label="Open or close this group">&#8250;</button>` : "") +
    `</div>` +
    (kids ? `<div class="obs-children">${n.children.map(obsNodeHtml).join("")}</div>` : "") +
    `</div>`;
}

function obsRenderTree() {
  const tree = $("#obs-tree");
  obsNodes = [];
  tree.innerHTML = obsRoot ? obsNodeHtml(obsRoot) : "";
  tree.querySelectorAll(".obs-node").forEach((el) => { obsNodes[Number(el.dataset.n)].el = el; });
  obsApplyFilter();
}

function obsApplyFilter() {
  const q = $("#obs-filter").value.trim().toLowerCase();
  const status = $("#obs-tree-status");
  $("#obs-tree").classList.toggle("obs-filtering", !!q);
  status.classList.remove("error");
  if (!obsRoot) return;
  let hits = 0;
  const visit = (n) => {
    let below = false;
    n.children.forEach((c) => { if (visit(c)) below = true; });
    const self = !q || n.hay.includes(q);
    if (self) hits++;
    n.el.classList.toggle("hidden", !(self || below));
    n.el.firstElementChild.classList.toggle("obs-dim", !!q && !self);
    return self || below;
  };
  visit(obsRoot);
  status.textContent = q ? `${hits} of ${obsNodes.length} rows match` : `${obsNodes.length} rows`;
}

function obsSetOpen(n, open) {
  n.open = open;
  if (n.el) n.el.classList.toggle("closed", !open);
}
function obsSelect(n) {
  if (obsSelected && obsSelected.el) obsSelected.el.firstElementChild.classList.remove("selected");
  obsSelected = n;
  n.el.firstElementChild.classList.add("selected");
  obsRenderDetail($("#obs-detail"), n);
}

// ── right pane ──
function obsCopyBtn(getText, label, title) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "obs-copy";
  btn.title = title || "Copy";
  btn.innerHTML = (label ? `<span>${escapeHtml(label)}</span>` : "") + OBS_ICONS.copy;
  btn.addEventListener("click", async (ev) => {
    ev.preventDefault();
    ev.stopPropagation();
    const ok = await copyText(String(getText()));
    btn.classList.add(ok ? "copied" : "copy-failed");
    setTimeout(() => btn.classList.remove("copied", "copy-failed"), 1200);
  });
  return btn;
}
function obsNote(text) {
  const p = document.createElement("p");
  p.className = "obs-note";
  p.textContent = text;
  return p;
}
// Text shown exactly as saved (never as HTML). Long text is cut to a few
// lines with a "Show all" switch.
function obsTextBlock(text) {
  const wrap = document.createElement("div");
  const pre = document.createElement("pre");
  pre.className = "obs-text";
  pre.textContent = text;
  wrap.appendChild(pre);
  const lines = text.length > OBS_CLAMP_CHARS ? OBS_CLAMP_LINES + 1 : text.split("\n").length;
  if (lines > OBS_CLAMP_LINES) {
    pre.classList.add("obs-clamp");
    const more = document.createElement("button");
    more.type = "button";
    more.className = "obs-more";
    const label = () => {
      more.textContent = pre.classList.contains("obs-clamp")
        ? `Show all (${text.length.toLocaleString()} characters)` : "Show less";
    };
    more.addEventListener("click", () => { pre.classList.toggle("obs-clamp"); label(); });
    label();
    wrap.appendChild(more);
  }
  return wrap;
}
// One collapsible card: icon, role name, a one-line preview while closed, a
// copy button. The body is only built the first time the card is opened.
function obsCard(label, kind, text, open, fill, preview) {
  const det = document.createElement("details");
  det.className = "obs-card";
  const sum = document.createElement("summary");
  sum.innerHTML = `<span class="obs-ico obs-ico-${kind}">${OBS_ICONS[kind] || OBS_ICONS.event}</span>` +
    `<span class="obs-role">${escapeHtml(label)}</span>` +
    `<span class="obs-preview">${escapeHtml(preview || obsOneLine(text))}</span>`;
  sum.appendChild(obsCopyBtn(() => text, "", `Copy ${label}`));
  const body = document.createElement("div");
  body.className = "obs-card-body";
  det.appendChild(sum);
  det.appendChild(body);
  let built = false;
  const build = () => {
    if (built) return;
    built = true;
    if (fill) fill(body);
    else body.appendChild(text ? obsTextBlock(text) : obsNote("(empty)"));
  };
  det.addEventListener("toggle", () => { if (det.open) build(); });
  if (open) { det.open = true; build(); }
  return det;
}
function obsKvEl(pairs) {
  const box = document.createElement("div");
  box.className = "obs-kv";
  pairs.forEach(([key, value]) => {
    const k = document.createElement("div");
    k.className = "obs-kv-key";
    k.textContent = key;
    const v = document.createElement("div");
    v.className = "obs-kv-val";
    const text = obsValueText(value);
    if (text.length > 120 || text.includes("\n")) v.appendChild(obsTextBlock(text));
    else v.textContent = text === "" ? "(empty)" : text;
    box.appendChild(k);
    box.appendChild(v);
  });
  return box;
}
function obsToolCallEl(tc) {
  const fn = tc && tc.function && typeof tc.function === "object" ? tc.function : {};
  let args = tc && (tc.args !== undefined ? tc.args : tc.arguments !== undefined ? tc.arguments : fn.arguments);
  if (typeof args === "string") { try { args = JSON.parse(args); } catch (_) { /* keep the text */ } }
  const box = document.createElement("div");
  box.className = "obs-call";
  const head = document.createElement("div");
  head.className = "obs-call-head";
  head.innerHTML = `<span class="obs-ico obs-ico-tool">${OBS_ICONS.tool}</span><span class="obs-role">${escapeHtml((tc && tc.name) || fn.name || "tool")}</span>`;
  box.appendChild(head);
  const pairs = args && typeof args === "object" && !Array.isArray(args) ? Object.entries(args)
    : args == null || args === "" ? [] : [["input", args]];
  box.appendChild(pairs.length ? obsKvEl(pairs) : obsNote("(no inputs)"));
  return box;
}
function obsMessageCard(m, open) {
  if (!m || typeof m !== "object") return obsCard("Message", "event", obsValueText(m), open);
  const role = String(m.role || "message").toLowerCase();
  const [label, kind] = OBS_ROLES[role] || [role, "event"];
  const text = obsContentText(m.content);
  const calls = Array.isArray(m.tool_calls) ? m.tool_calls : [];
  const callNames = calls.map((tc) => (tc && tc.name) || "tool").join(", ");
  const copy = text || (calls.length ? JSON.stringify(calls, null, 2) : "");
  return obsCard(label, kind, copy, open, (body) => {
    if (text) body.appendChild(obsTextBlock(text));
    calls.forEach((tc) => body.appendChild(obsToolCallEl(tc)));
    if (!text && !calls.length) body.appendChild(obsNote("(empty)"));
  }, text ? "" : callNames ? `calls ${callNames}` : "");
}
function obsAiOutputCard(out) {
  const text = obsContentText(out.content);
  const calls = Array.isArray(out.tool_calls) ? out.tool_calls : [];
  const { reasoning, rest } = obsSplitReasoning(text);
  const copy = text || (calls.length ? JSON.stringify(calls, null, 2) : "");
  return obsCard("AI", "llm", copy, true, (body) => {
    if (reasoning) {
      const box = document.createElement("div");
      box.className = "obs-call";
      box.innerHTML = `<div class="obs-call-head"><span class="obs-ico obs-ico-reason">${OBS_ICONS.reason}</span><span class="obs-role">Reasoning</span></div>`;
      const p = document.createElement("div");
      p.className = "obs-reasoning";
      p.textContent = reasoning;
      box.appendChild(p);
      body.appendChild(box);
    }
    if (rest.trim()) body.appendChild(obsTextBlock(rest));
    calls.forEach((tc) => body.appendChild(obsToolCallEl(tc)));
    if (!text && !calls.length) body.appendChild(obsNote("(the model returned no text and asked for no tool)"));
  });
}
function obsErrorCard(text) {
  const card = obsCard("Error", "event", text, true);
  card.classList.add("obs-card-err");
  return card;
}

// What goes under Input / Output / Attributes for one row.
function obsSections(n) {
  const input = [], output = [], attrs = [];
  const e = n.event || {}, d = e.data && typeof e.data === "object" ? e.data : {}, rec = n.rec;
  const path = Array.isArray(n.path) && n.path.length ? n.path.join(" > ") : null;
  if (n.kind === "run") {
    const run = n.run, fr = run.final_result;
    const inp = run.input && typeof run.input === "object" ? run.input : null;
    const req = inp && (inp.requirement_text || inp.spec_text);
    if (typeof req === "string") input.push(obsCard("Requirement", "user", req, true));
    if (run.input != null) input.push(obsCard("Full input", "event", obsValueText(run.input), typeof req !== "string"));
    if (run.error) output.push(obsErrorCard(String(run.error)));
    if (fr != null) output.push(obsCard("Final result", "run", obsValueText(fr), true));
    attrs.push(["Run ID", run.id], ["Agent", run.agent_name], ["Version", run.agent_version], ["Model", run.model],
      ["Requirement", n.tag || null], ["Run status", run.status], ["Agent result", n.agentStatus],
      ["Why it stopped", fr && typeof fr === "object" ? fr.stop_reason : null],
      ["Started", obsFullTime(run.started_at)], ["Finished", obsFullTime(run.completed_at)],
      ["Duration", n.durMs != null ? obsDur(n.durMs) : null],
      ["LLM calls", (run.llm_calls || []).length], ["Tool calls", (run.tool_calls || []).length],
      ["Recorded events", (run.events || []).length],
      ["Tokens sent to the model", n.tokIn], ["Tokens in the answers", n.tokOut]);
  } else if (n.kind === "llm") {
    const msgs = rec && Array.isArray(rec.input) ? rec.input : null;
    if (msgs) {
      // System prompts start closed; in a long conversation only the last 3 start open.
      msgs.forEach((m, i) => {
        const role = String((m && m.role) || "").toLowerCase();
        input.push(obsMessageCard(m, role !== "system" && (msgs.length <= 6 || i >= msgs.length - 3)));
      });
    } else if (rec && rec.input != null) input.push(obsCard("Input", "event", obsValueText(rec.input), true));
    const err = (rec && rec.error) || d.error || d.llm_error;
    if (err) output.push(obsErrorCard(String(err)));
    const out = rec ? rec.output : null;
    if (out && typeof out === "object" && !Array.isArray(out)) output.push(obsAiOutputCard(out));
    else if (out != null && out !== "") output.push(obsAiOutputCard({ content: obsValueText(out) }));
    else if (d.output_preview) output.push(obsCard("AI (preview only)", "llm", String(d.output_preview), true));
    attrs.push(["Call ID", n.id], ["Step name", n.tag || (n.stepEvent ? "model" : null)],
      ["Model", (rec && rec.model) || d.model], ["Source", n.source], ["Status", n.status],
      ["Duration", n.durMs != null ? obsDur(n.durMs) : null],
      ["Tokens sent to the model", n.tokIn], ["Tokens in the answer", n.tokOut],
      ["Messages sent", msgs ? msgs.length : d.messages], ["Tools it asked for", Array.isArray(d.tool_calls) && d.tool_calls.length ? d.tool_calls.join(", ") : null],
      ["Prompt version", rec && rec.prompt_version], ["Step number", n.step], ["Finished at", obsFullTime(n.ts)],
      ["Inside", path]);
    (n.extraAttrs || []).forEach((pair) => attrs.push(pair));
  } else if (n.kind === "tool") {
    const args = rec && rec.input != null ? rec.input : n.args;
    if (args && typeof args === "object" && !Array.isArray(args) && Object.keys(args).length) {
      input.push(obsCard("Inputs given to the tool", "tool", JSON.stringify(args, null, 2), true,
        (body) => body.appendChild(obsKvEl(Object.entries(args)))));
    } else if (args != null && typeof args !== "object") input.push(obsCard("Inputs given to the tool", "tool", obsValueText(args), true));
    if (n.workerInput !== undefined) {
      const given = Array.isArray(n.workerInput) ? n.workerInput : [n.workerInput];
      given.forEach((item, i) => input.push(obsCard(
        given.length > 1 ? `What the AI worker was given (${i + 1} of ${given.length})` : "What the AI worker was given",
        "user", obsValueText(item), true)));
    }
    if (rec && rec.error) output.push(obsErrorCard(String(rec.error)));
    const rd = n.resultEvent && n.resultEvent.data && typeof n.resultEvent.data === "object" ? n.resultEvent.data : {};
    const out = rec && rec.output != null ? obsContentText(rec.output) : rd.output_preview != null ? String(rd.output_preview) : "";
    if (out) output.push(obsCard("Tool result", "tool", out, true));
    if (n.workerOutput !== undefined) output.push(obsCard("What the AI worker returned", "run", obsValueText(n.workerOutput), true));
    attrs.push(["Call ID", n.id], ["Tool", n.name], ["Status", n.status], ["Worker result", n.workerStatus],
      ["Duration", n.durMs != null ? obsDur(n.durMs) : null], ["Step number", n.step],
      ["Started at", obsFullTime(n.ts)], ["Inside", path], ["Steps inside", n.children.length || null]);
  } else if (n.kind === "step") {
    attrs.push(["Event ID", n.id], ["Step name", n.name], ["Status", n.status],
      ["Duration", n.durMs != null ? obsDur(n.durMs) : null], ["Step number", n.step],
      ["Finished at", obsFullTime(n.ts)], ["Inside", path], ["Rows inside", n.children.length || null]);
  } else if (n.kind === "knowledge") {
    // Input: what the RTL, testbench or test-vector worker asked. Output: what the knowledge
    // service sent back, one heading per kind, every item a closed card (long texts).
    const k = knowledgeSummary(e), found = knowledgeFound(e), w = knowledgeWorker(e);
    if (k.question) input.push(obsCard(`Question the ${w.file} worker asked`, "knowledge", k.question, true));
    if (d.sent_chars != null) input.push(obsNote(`${Number(d.sent_chars).toLocaleString()} characters were sent in all: the question line plus ` +
      `the ${w.file} worker's state (${w.state}).`));
    if (k.failed) output.push(obsErrorCard(`Not used: ${d.error || "no answer"}\nThe ${w.file} was written without the knowledge service.`));
    else output.push(obsNote(found.length
      ? `Everything below came from the knowledge service — not from the AI model and not from the rule files. It was added to what the AI model was given for this ${w.file} write.`
      : `Nothing found: the service answered, but had nothing for this ${w.file} write.`));
    const groups = found.length ? knowledgeGroups(found) : [];
    groups.forEach(([heading, items]) => {
      const h = obsNote(`${heading} (${items.length})${items.length ? "" : " — none"}`);
      h.classList.add("obs-know-head");
      output.push(h);
      items.forEach((f) => {
        const card = obsCard(knowledgeItemTitle(f), "knowledge", String(f.text ?? ""), false);
        card.classList.add("obs-card-know");
        output.push(card);
      });
    });
    attrs.push(["Event ID", n.id], ["Came from", KNOWLEDGE_LABEL], ["Stage", d.stage], ["Round", d.round], ["Status", n.status],
      ["Characters sent", d.sent_chars], ["Time taken", n.durMs != null ? obsDur(n.durMs) : null],
      ...groups.map(([heading, items]) => [heading, items.length]),
      ["Step number", n.step], ["Time", obsFullTime(n.ts)]);
  } else {
    const type = e.event_type;
    if (type === "state") {
      if (d.before != null) input.push(obsCard("Saved state before", "event", obsValueText(d.before), true));
      if (d.after != null) output.push(obsCard("Saved state after", "event", obsValueText(d.after), true));
    } else if (type === "question") {
      output.push(obsCard("Question from the AI", "llm", String(d.question || ""), true));
      if (Array.isArray(d.suggestions) && d.suggestions.length) {
        output.push(obsCard("Suggested answers", "event", d.suggestions.map((s) => `- ${obsValueText(s)}`).join("\n"), true));
      }
    } else if (type === "answer") {
      input.push(obsCard("Your answer", "user", String(d.answer || ""), true));
    } else if (type === "error" || type === "run_failed") {
      output.push(obsErrorCard(obsValueText(d.error || d.llm_error || e.data)));
    } else if (e.data != null && !(typeof e.data === "object" && !Object.keys(e.data).length)) {
      output.push(obsCard("Recorded details", "event", obsValueText(e.data), true));
    }
    attrs.push(["Event ID", n.id], ["Event type", type], ["Stage", d.stage], ["Status", n.status],
      ["Duration", n.durMs != null ? obsDur(n.durMs) : null], ["Step number", n.step], ["Time", obsFullTime(n.ts)]);
  }
  return { input, output, attrs: attrs.filter(([, v]) => v != null && v !== "") };
}

function obsRenderDetail(container, n) {
  container.innerHTML = "";
  const { input, output, attrs } = obsSections(n);

  const head = document.createElement("div");
  head.className = "obs-detail-head";
  head.innerHTML = `<span class="obs-ico obs-ico-${n.kind} obs-ico-lg">${OBS_ICONS[n.kind] || OBS_ICONS.event}</span>` +
    `<span class="obs-detail-name">${escapeHtml(n.name)}</span>` +
    (n.tag ? `<span class="obs-tag">${escapeHtml(n.tag)}</span>` : "") +
    (n.durMs != null ? `<span class="obs-dur">${escapeHtml(obsDur(n.durMs))}</span>` : "") + obsPillHtml(n);
  if (n.id) head.appendChild(obsCopyBtn(() => n.id, "ID", `Copy this row's ID (${n.id})`));
  if (n.kind === "run") {
    const open = document.createElement("button");
    open.type = "button";
    open.className = "obs-mini";
    open.textContent = "Open in Agents tab";
    open.title = "Show this run in the Agents tab (timeline, errors, generated files)";
    open.addEventListener("click", async () => {
      $('header .tab-btn[data-tab="agents"]').click();
      await showAgentRun(n.id);
      showAgentsView("run");
    });
    head.appendChild(open);
  }
  container.appendChild(head);

  const tabs = document.createElement("div");
  tabs.className = "obs-tabs";
  const body = document.createElement("div");
  body.className = "obs-detail-body";
  const section = (title, items, emptyText) => {
    const det = document.createElement("details");
    det.className = "obs-sec";
    det.open = true;
    const sum = document.createElement("summary");
    sum.textContent = title;
    det.appendChild(sum);
    if (items.length) items.forEach((el) => det.appendChild(el));
    else det.appendChild(obsNote(emptyText));
    body.appendChild(det);
    const tab = document.createElement("button");
    tab.type = "button";
    tab.className = "obs-tab";
    tab.textContent = title;
    tab.addEventListener("click", () => {
      tabs.querySelectorAll(".obs-tab").forEach((b) => b.classList.toggle("active", b === tab));
      det.open = true;
      det.scrollIntoView({ behavior: "smooth", block: "start" });
    });
    tabs.appendChild(tab);
  };
  section("Input", input, "Nothing was recorded as input for this row.");
  section("Output", output, "Nothing was recorded as output for this row.");
  section("Attributes", attrs.length ? [obsKvEl(attrs)] : [], "No other details were recorded.");
  tabs.firstElementChild.classList.add("active");
  container.appendChild(tabs);
  container.appendChild(body);
  container.scrollTop = 0;
}

// ── run picker ──
function obsRunLabel(r) {
  const title = r.requirement_title ? ` · ${String(r.requirement_title).replace(/^#+\s*/, "").slice(0, 60)}` : "";
  return `${obsStamp(r.started_at)} · ${r.agent_name}${title} · ${r.agent_status || r.status}`;
}
function obsClear(message, isError) {
  obsRun = null; obsRoot = null; obsSelected = null; obsNodes = [];
  $("#obs-tree").innerHTML = "";
  $("#obs-detail").innerHTML = "";
  const status = $("#obs-tree-status");
  status.textContent = message;
  status.classList.toggle("error", !!isError);
}
let obsRunRows = [];
async function loadObsRuns(reloadRun) {
  const sel = $("#obs-run-select");
  const agent = $("#obs-agent-filter").value;
  try {
    const res = await fetch(`/api/agent-runs?limit=100${agent ? "&agent_name=" + encodeURIComponent(agent) : ""}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    obsRunRows = await res.json();
  } catch (err) {
    obsClear(`Could not load the run list: ${err.message}`, true);
    return;
  }
  sel.innerHTML = obsRunRows.map((r) => `<option value="${escapeHtml(r.id)}">${escapeHtml(obsRunLabel(r))}</option>`).join("");
  if (!obsRunRows.length) { obsClear("No runs recorded yet."); return; }
  const keep = obsRun && obsRunRows.some((r) => r.id === obsRun.id) ? obsRun.id : obsRunRows[0].id;
  sel.value = keep;
  if (reloadRun || !obsRun || obsRun.id !== keep) await loadObsRun(keep);
}
async function loadObsRun(runId) {
  const seq = ++obsLoadSeq;
  const status = $("#obs-tree-status");
  status.classList.remove("error");
  status.textContent = "Loading the run…";
  let run;
  try {
    const res = await fetch(`/api/agent-runs/${encodeURIComponent(runId)}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    run = await res.json();
  } catch (err) {
    if (seq === obsLoadSeq) obsClear(`Could not load this run: ${err.message}`, true);
    return;
  }
  if (seq !== obsLoadSeq) return;
  obsRun = run;
  obsSelected = null;
  obsRoot = obsBuildTree(run, obsRunRows.find((r) => r.id === runId));
  obsRenderTree();
  obsSelect(obsRoot);
  $("#obs-tree").scrollTop = 0;
}
async function initObsTab() {
  if (!obsReady) {
    obsReady = true;
    try {
      const agents = await (await fetch("/api/agents")).json();
      const sel = $("#obs-agent-filter");
      agents.forEach((a) => {
        const opt = document.createElement("option");
        opt.value = a.name;
        opt.textContent = a.name;
        sel.appendChild(opt);
      });
    } catch (_) { /* the agent filter just stays on "All agents" */ }
  }
  if ($("#obs-view-calls").classList.contains("active")) loadTraces();
  else loadObsRuns(false);
}

$("#obs-agent-filter").addEventListener("change", () => loadObsRuns(false));
$("#obs-run-select").addEventListener("change", (ev) => loadObsRun(ev.target.value));
$("#obs-refresh-btn").addEventListener("click", () => loadObsRuns(true));
$("#obs-filter").addEventListener("input", obsApplyFilter);
$("#obs-expand-all").addEventListener("click", () => obsNodes.forEach((n) => obsSetOpen(n, true)));
$("#obs-collapse-all").addEventListener("click", () => obsNodes.forEach((n) => obsSetOpen(n, n === obsRoot)));
$("#obs-tree").addEventListener("click", (ev) => {
  const row = ev.target.closest(".obs-row");
  if (!row) return;
  const n = obsNodes[Number(row.dataset.n)];
  if (!n) return;
  if (ev.target.closest(".obs-chev")) obsSetOpen(n, !n.open);
  else obsSelect(n);
});
$("#obs-tree").addEventListener("dblclick", (ev) => {
  const row = ev.target.closest(".obs-row");
  const n = row && obsNodes[Number(row.dataset.n)];
  if (n && n.children.length && !ev.target.closest(".obs-chev")) obsSetOpen(n, !n.open);
});
$("#obs-tree").addEventListener("keydown", (ev) => {
  const row = ev.target.closest(".obs-row");
  const n = row && obsNodes[Number(row.dataset.n)];
  if (!n || ev.target.closest(".obs-chev")) return;
  if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); obsSelect(n); }
  else if (ev.key === "ArrowRight" && n.children.length) obsSetOpen(n, true);
  else if (ev.key === "ArrowLeft" && n.children.length) obsSetOpen(n, false);
});
$all(".obs-switch .tab-btn").forEach((btn) => btn.addEventListener("click", () => {
  $all(".obs-switch .tab-btn").forEach((b) => b.classList.toggle("active", b === btn));
  $all("#tab-observability .obs-view").forEach((v) => v.classList.toggle("active", v.id === `obs-view-${btn.dataset.obsView}`));
  if (btn.dataset.obsView === "calls") loadTraces();
  else if (!obsRun) loadObsRuns(false);
}));

// ── "All LLM calls" view: the flat log of every model call ──
$("#refresh-traces-btn").addEventListener("click", loadTraces);
$("#close-detail-btn").addEventListener("click", () => {
  $("#trace-detail").classList.add("hidden");
});

async function loadTraces() {
  const tbody = $("#traces-tbody");
  const res = await fetch("/api/traces?limit=100");
  if (!res.ok) return;
  const traces = await res.json();

  tbody.innerHTML = "";
  for (const t of traces) {
    const tr = document.createElement("tr");
    tr.dataset.id = t.id;

    const time = new Date(t.created_at * 1000).toLocaleTimeString();
    const duration = t.duration_ms != null ? t.duration_ms.toFixed(0) : "-";
    const statusHtml = t.error
      ? `<span class="badge-error">error</span>`
      : `<span class="badge-ok">ok</span>`;
    const preview = escapeHtml((t.output_text || t.error || "").slice(0, 80));

    tr.innerHTML = `
      <td>${escapeHtml(time)}</td>
      <td>${escapeHtml(t.source || "")}</td>
      <td>${escapeHtml(t.model || "")}</td>
      <td>${duration}</td>
      <td>${statusHtml}</td>
      <td>${preview}</td>
    `;
    tr.addEventListener("click", () => {
      $all("#traces-tbody tr").forEach((row) => row.classList.toggle("selected", row === tr));
      showTraceDetail(t.id);
    });
    tbody.appendChild(tr);
  }
}

async function showTraceDetail(id) {
  const res = await fetch(`/api/traces/${id}`);
  if (!res.ok) return;
  const t = await res.json();
  const usage = t.usage && typeof t.usage === "object" ? t.usage : {};
  const pick = (...keys) => { for (const k of keys) if (usage[k] != null) return usage[k]; return null; };
  // The same detail view as a model-call row in the run tree.
  const node = {
    kind: "llm", name: obsShortModel(t.model), tag: t.source || "", id: t.id, source: t.source,
    durMs: t.duration_ms, status: t.error ? "error" : "ok", ts: t.created_at, step: null, path: null,
    tokIn: pick("prompt_tokens", "input_tokens"), tokOut: pick("completion_tokens", "output_tokens"),
    children: [], event: null,
    rec: { id: t.id, model: t.model, input: t.input_messages || [], error: t.error,
      output: t.error && !t.output_text ? null : { role: "ai", content: t.output_text || "" } },
    extraAttrs: t.usage ? [["Usage (as reported by the model service)", t.usage]] : [],
  };
  obsRenderDetail($("#trace-detail-body"), node);
  const panel = $("#trace-detail");
  panel.classList.remove("hidden");
  panel.scrollIntoView({ behavior: "smooth", block: "start" });
}

// Agents is the default tab.
initAgentsTab();
