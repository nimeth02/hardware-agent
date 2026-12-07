# services/knowledge_client.py — Client for the VHDL / FPGA knowledge service
#
# The knowledge service runs from the sibling project `Agentic Hardware RAG`
# (start it there with `python -m app.backend`). Send it a question, a coding
# task or a tool error message; it returns the original text it found in:
#   - reference documents (IEEE 1076-2000/2008, AMD user guides),
#   - code examples (the team's earlier designs),
#   - known errors (tool messages seen before, each with cause and fix).
# It does not write an answer: the caller reads the text and uses it.
#
# The question is forwarded to the service's model provider, so never put
# secrets in it.

from __future__ import annotations

import json
import os
from typing import Iterable, TypedDict

import httpx

import services.config  # noqa: F401 — importing it loads the repo .env into os.environ

DEFAULT_BASE_URL = "http://127.0.0.1:8001"
DEFAULT_TIMEOUT_SECONDS = 600.0   # a run makes up to 10 model calls
CONNECT_TIMEOUT_SECONDS = 10.0
MAX_QUESTION_CHARS = 60_000       # the service answers HTTP 422 above this (AskRequest in its app/backend/schemas.py)


class KnowledgeResult(TypedDict):
    sections_read: list[dict]   # {node_id, number, title, pages, text} from the reference documents
    examples_read: list[dict]   # {example, file, text} source files of earlier designs
    errors_read: list[dict]     # known errors; `text` holds the message, cause and fix
    sufficient: bool            # True when the service judges the text enough for the question
    missing: str                # what is still lacking when `sufficient` is False


class KnowledgeServiceError(RuntimeError):
    """The knowledge service could not give a result (down, failed, or stopped)."""


def knowledge_base_url() -> str:
    return (os.getenv("KNOWLEDGE_API_BASE") or DEFAULT_BASE_URL).strip().rstrip("/")


def knowledge_timeout() -> float:
    return float(os.getenv("KNOWLEDGE_TIMEOUT_SECONDS") or DEFAULT_TIMEOUT_SECONDS)


def _trim(result: dict) -> KnowledgeResult:
    # Drops `steps` (every prompt and reply of the run, most of the response)
    # and the bookkeeping fields; keeps only what a reader needs.
    return {
        "sections_read": result.get("sections_read") or [],
        "examples_read": result.get("examples_read") or [],
        "errors_read": result.get("errors_read") or [],
        "sufficient": bool(result.get("sufficient")),
        "missing": result.get("missing") or "",
    }


def _result_from_lines(lines: Iterable[str]) -> KnowledgeResult:
    """Read the service's line-by-line reply until the line that ends the run."""
    for line in lines:
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError as exc:
            raise KnowledgeServiceError(f"Knowledge service sent a line that is not JSON: {line[:200]}") from exc
        kind = event.get("event")
        if kind == "run_finished":
            return _trim(event.get("result") or {})
        if kind == "error":
            raise KnowledgeServiceError(f"Knowledge run failed: {event.get('detail')}")
        if kind == "run_stopped":
            raise KnowledgeServiceError("Knowledge run was stopped")
    raise KnowledgeServiceError("Knowledge service reply ended without a result")


def ask_knowledge(question: str, base_url: str | None = None, timeout: float | None = None) -> KnowledgeResult:
    """
    The knowledge service's text for one question. Blocks until the run ends
    (seconds to minutes). Keep one call to one topic. Say what is wanted in
    the first line; what follows may be the caller's state (spec, code, tool
    messages as printed, e.g. "[Synth 8-327] ..."). Every step of the service
    reads the whole text, so a long one makes the run slower.

    Raises ValueError for an empty or too-long question, and
    KnowledgeServiceError when the service is down, fails, or is stopped.
    """
    question = (question or "").strip()
    if not question:
        raise ValueError("The question is empty.")
    if len(question) > MAX_QUESTION_CHARS:
        raise ValueError(
            f"The question has {len(question)} characters; the limit is {MAX_QUESTION_CHARS}. "
            "Cut it before sending."
        )

    base = (base_url or knowledge_base_url()).rstrip("/")
    read_timeout = timeout if timeout is not None else knowledge_timeout()
    try:
        with httpx.stream(
            "POST",
            f"{base}/api/rag/ask",
            json={"question": question},
            timeout=httpx.Timeout(CONNECT_TIMEOUT_SECONDS, read=read_timeout),
        ) as response:
            response.raise_for_status()
            return _result_from_lines(response.iter_lines())
    except httpx.ConnectError as exc:
        raise KnowledgeServiceError(
            f"The knowledge service is not running at {base}. "
            "Start it from the 'Agentic Hardware RAG' folder with: python -m app.backend"
        ) from exc
    except httpx.TimeoutException as exc:
        raise KnowledgeServiceError(f"The knowledge service gave no result within {read_timeout:.0f} seconds.") from exc
    except httpx.HTTPError as exc:
        raise KnowledgeServiceError(f"The call to the knowledge service failed: {exc}") from exc


def knowledge_is_up(base_url: str | None = None) -> bool:
    """True when the knowledge service answers its health check."""
    base = (base_url or knowledge_base_url()).rstrip("/")
    try:
        response = httpx.get(f"{base}/api/health", timeout=5.0)
        return response.status_code == 200 and response.json().get("status") == "ok"
    except (httpx.HTTPError, ValueError):
        return False
