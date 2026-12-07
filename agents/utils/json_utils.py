# agents/utils/json_utils.py — tolerant JSON extraction from LLM chat responses

from __future__ import annotations

import json


def extract_json(text: str) -> dict:
    """
    Parse a JSON object out of an LLM response.

    Tolerates a ```json ... ``` fence around the object, and falls back to
    slicing between the first "{" and last "}" if the model added
    leading/trailing prose despite instructions to return only JSON.

    When the prose itself holds a "{" (run 6948bf08, 2026-11-30: five RTL
    replies explained the fix first and gave the complete answer last; all
    five were thrown away), that slice is not JSON either: every "{" is then
    tried as the start of an object and the longest one that parses is kept.
    """
    stripped = text.strip()

    if stripped.startswith("```"):
        lines = stripped.splitlines()[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        stripped = "\n".join(lines).strip()

    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        start, end = stripped.find("{"), stripped.rfind("}")
        if start != -1 and end != -1 and end > start:
            try:
                return json.loads(stripped[start : end + 1])
            except json.JSONDecodeError:
                pass
        found = _longest_object(stripped)
        if found is None:
            raise
        return found


def _longest_object(text: str) -> dict | None:
    """The longest JSON object that starts at some "{" of the text, or None.
    The answer is longer than any object nested in it or quoted in the prose."""
    decoder = json.JSONDecoder()
    best, best_size = None, 0
    at = text.find("{")
    while at != -1:
        try:
            value, end = decoder.raw_decode(text, at)
        except json.JSONDecodeError:
            at = text.find("{", at + 1)
            continue
        if isinstance(value, dict) and end - at > best_size:
            best, best_size = value, end - at
        at = text.find("{", end)        # nothing inside a parsed object can be longer than it
    return best
