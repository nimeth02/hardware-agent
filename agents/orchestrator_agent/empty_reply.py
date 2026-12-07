# agents/orchestrator_agent/empty_reply.py — ask the manager AI again when it
# sends back nothing.
#
# Seen 5 times on 2026-11-25 (e.g. run 23810985, a 4-bit counter): the manager
# AI wrote to the provider's 131,072-token maximum and returned no text and no
# helper call. ask_manager then read "" as the final answer and the run crashed
# with "Expecting value", losing the finished spec / RTL / testbench.
#
# This rule wraps every manager AI call: an empty reply is thrown away and the
# same question is asked again, up to EMPTY_REPLY_RETRIES more times. The run's
# notebook and its tool-call count are not touched.

from __future__ import annotations

import logging

from langchain.agents.middleware import wrap_model_call
from langchain_core.messages import AIMessage

EMPTY_REPLY_RETRIES = 2        # extra asks after the first empty reply

log = logging.getLogger(__name__)


def reply_text(message: AIMessage) -> str:
    """The reply's text, whether the provider sent a string or a list of parts."""
    content = message.content
    if isinstance(content, str):
        return content
    return "".join(part.get("text", "") if isinstance(part, dict) else str(part) for part in content or [])


def is_empty_reply(response) -> bool:
    """True when the manager's reply has no text and asks for no helper."""
    messages = getattr(response, "result", None) or [response]
    reply = next((m for m in messages if isinstance(m, AIMessage)), None)
    return reply is not None and not reply.tool_calls and not reply_text(reply).strip()


@wrap_model_call
def ask_again_when_empty(request, handler):
    """Safety rule around every manager LLM call: an empty reply is asked
    again, at most EMPTY_REPLY_RETRIES times; the last reply is returned as is."""
    response = handler(request)
    for retry in range(1, EMPTY_REPLY_RETRIES + 1):
        if not is_empty_reply(response):
            break
        log.warning("manager AI sent back an empty reply; asking again (%d of %d)", retry, EMPTY_REPLY_RETRIES)
        response = handler(request)
    return response
