# agents/rtl_agent/rtl_knowledge.py — tool: what the knowledge service
# (services/knowledge_client.py) has for the write the RTL agent is about to
# do: known errors with their cause and fix, files of earlier designs that do
# a similar job, and reference sections.
#
# Asked before EVERY write, the first one and every fix. The service is given
# the agent's state (dto.knowledge_input_dto: spec, current RTL, the problems
# found in it, the earlier attempts) under one line that says what is wanted.
#
# One look-up is one record:
#   {"question":   the line that says what is wanted (the first line sent),
#    "sent_chars": size of the whole text sent (that line + the state),
#    "found":      [{"kind": "known_error" | "example" | "reference", "number", "title", "pages", "text"}],
#    "seconds":    how long the service took,
#    "error":      why there is no answer (service down, failed, too slow), else None}
# The RTL agent keeps the record in its state ("knowledge"), adds
# knowledge_text(found) to the request it sends the generator, and records the
# record as a run event, so the UI can show what came from the service.

from __future__ import annotations

import json
import re
import time

from agents.rtl_agent.dto import knowledge_input_dto
from agents.utils.vhdl_version import resolve_vhdl_version
from services.knowledge_client import MAX_QUESTION_CHARS, KnowledgeServiceError, ask_knowledge

COMPILER_CODES = ("compile_error", "elaboration_error")
MAX_MESSAGE_CHARS = 2_000           # most of one compiler line that goes into the first line sent
MAX_KIND_CHARS = 26_000             # most of the text of ONE kind added to a request (3 kinds: 78,000 at most);
                                    # one example's spec.json + whole RTL file fit. Largest since 2026-12-03: the
                                    # preamble cfo estimator, 6,855 + 15,835 = ~22,700 (one job per clock tick made
                                    # its RTL longer; at 20,000 its scaling ticks were cut off)
KNOWLEDGE_TIMEOUT_SECONDS = 120.0   # longest silence from the service before the write goes on without it
STATE_HEADING = "STATE OF THE RTL AGENT (JSON):"
CUT_MARK = "\n[... cut: the state is longer than the service takes]"

# What is kept of the service's result, in this order: (kind, key in the result, heading).
KINDS = (
    ("known_error", "errors_read", "KNOWN ERROR"),       # they name the cause and the fix
    ("example", "examples_read", "EXAMPLE DESIGN"),      # files of earlier designs
    ("reference", "sections_read", "REFERENCE"),         # the VHDL standard, the Vivado user guides
)
HEADINGS = {kind: heading for kind, _, heading in KINDS}

# The message as the tool printed it: from "ERROR" up to what the linter
# appended ("  >> line N: <source line>", "  [a 12-bit value is given ...").
_MESSAGE_RE = re.compile(r"ERROR.*?(?=\s{2,}(?:>>|\[)|$)")


def compiler_message(lint_issues: list[dict] | None) -> str | None:
    """The first compiler error in the issues, as the tool printed it."""
    for issue in lint_issues or []:
        if issue.get("code") not in COMPILER_CODES:
            continue
        m = _MESSAGE_RE.search(str(issue.get("detail") or ""))
        if m:
            return m.group(0).strip()[:MAX_MESSAGE_CHARS]
    return None


def request_line(state: dict) -> str:
    """What the RTL agent is about to do, in one line. It is the first line
    sent (the service reads it as the question) and what the run event shows."""
    spec = state.get("spec") or {}
    design = f"VHDL-{resolve_vhdl_version(spec)} RTL of entity '{spec.get('entity_name')}'"
    issues = (state.get("lint") or {}).get("issues") or []
    if state.get("rtl") is not None and issues:
        message = compiler_message(issues)
        if message:
            return f"Fix this compiler error in the {design}: {message}"
        return f"Fix the {len(issues)} problem(s) the checks found in the {design} (\"lint\" in the state below)."
    if state.get("attempt", 1) > 1 and state.get("attempt_history"):
        return (f"Write the {design} again: the earlier attempt was not accepted "
                "(\"attempt_history\" in the state below).")
    return f"Write the synthesizable {design} from the specification (\"spec\" in the state below)."


def knowledge_request(state: dict, limit: int = MAX_QUESTION_CHARS) -> str:
    """The whole text sent: what is wanted, then the state as JSON, cut at the
    service's size limit (dto.knowledge_input_dto puts what matters most first)."""
    text = f"{request_line(state)}\n\n{STATE_HEADING}\n{json.dumps(knowledge_input_dto(state), indent=2, default=str)}"
    return text if len(text) <= limit else text[:limit - len(CUT_MARK)] + CUT_MARK


def _heading(entry: dict) -> str:
    name = " ".join(str(part) for part in (entry.get("number"), entry.get("title")) if part)
    return f"--- {HEADINGS[entry['kind']]}: {name}".rstrip()


def _item(kind: str, entry: dict, text: str) -> dict:
    """One entry of the service's result in the record's shape. An example
    file has no number or pages; its title is "<example> | <file>"."""
    if kind == "example":
        title = " | ".join(str(part) for part in (entry.get("example"), entry.get("file")) if part)
        return {"kind": kind, "number": None, "title": title, "pages": None, "text": text}
    return {"kind": kind, "number": entry.get("number"), "title": entry.get("title"),
            "pages": entry.get("pages"), "text": text}


def found_entries(result: dict, limit: int = MAX_KIND_CHARS) -> list[dict]:
    """What is kept of the service's result: known errors, then example files,
    then reference sections, each kind until `limit` characters of its own
    (a long example cannot push the reference text out, nor the other way)."""
    kept: list[dict] = []
    for kind, key, _ in KINDS:
        room = limit
        for entry in result.get(key) or []:
            text = str(entry.get("text") or "").strip()
            if not text:
                continue
            item = _item(kind, entry, text)
            size = len(_heading(item)) + 1 + len(text)
            if size > room:
                if room > 500:              # a short tail is not worth its heading
                    item["text"] = text[:room - len(_heading(item)) - 1].rstrip() + "\n[... cut]"
                    kept.append(item)
                break
            kept.append(item)
            room -= size
    return kept


def knowledge_text(found: list[dict] | None) -> str:
    """The kept entries as the one text that is added to the generator's request."""
    return "\n\n".join(f"{_heading(e)}\n{e['text']}" for e in found or [])


def knowledge_for(state: dict) -> dict:
    """One look-up record (see the top of this file) for the write the agent
    is about to do. A service that is down, fails or is too slow gives a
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
