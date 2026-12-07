import json

import httpx
import pytest

from services import knowledge_client
from services.knowledge_client import (
    KnowledgeServiceError,
    _result_from_lines,
    ask_knowledge,
    knowledge_base_url,
    knowledge_is_up,
)


def _line(**event) -> str:
    return json.dumps(event)


def test_result_is_taken_from_the_last_line_and_steps_are_dropped():
    section = {"node_id": "n1", "number": "8.1", "title": "Wait statement", "pages": [120, 121], "text": "..."}
    lines = [
        _line(event="run_started"),
        _line(event="step_started", step="search"),
        "",
        _line(event="run_finished", result={
            "sections_read": [section], "examples_read": [], "errors_read": [],
            "sufficient": True, "missing": "",
            "steps": [{"prompt": "long"}], "llm_calls": 5, "took_ms": 9000,
        }),
    ]
    assert _result_from_lines(lines) == {
        "sections_read": [section], "examples_read": [], "errors_read": [],
        "sufficient": True, "missing": "",
    }


def test_missing_fields_become_empty_values():
    result = _result_from_lines([_line(event="run_finished", result={"sufficient": False, "missing": "no example"})])
    assert result == {"sections_read": [], "examples_read": [], "errors_read": [],
                      "sufficient": False, "missing": "no example"}


def test_error_line_raises_with_the_reason():
    with pytest.raises(KnowledgeServiceError, match="model provider refused"):
        _result_from_lines([_line(event="run_started"), _line(event="error", detail="model provider refused")])


def test_stopped_run_raises():
    with pytest.raises(KnowledgeServiceError, match="stopped"):
        _result_from_lines([_line(event="run_stopped")])


def test_reply_without_a_last_line_raises():
    with pytest.raises(KnowledgeServiceError, match="without a result"):
        _result_from_lines([_line(event="run_started"), _line(event="step_finished")])


def test_unreadable_line_raises():
    with pytest.raises(KnowledgeServiceError, match="not JSON"):
        _result_from_lines(["<html>502</html>"])


def test_empty_question_is_rejected_before_any_call(monkeypatch):
    monkeypatch.setattr(httpx, "stream", lambda *a, **k: pytest.fail("no call expected"))
    with pytest.raises(ValueError, match="empty"):
        ask_knowledge("   ")


def test_too_long_question_is_rejected_before_any_call(monkeypatch):
    monkeypatch.setattr(httpx, "stream", lambda *a, **k: pytest.fail("no call expected"))
    too_long = knowledge_client.MAX_QUESTION_CHARS + 1
    with pytest.raises(ValueError, match=f"{too_long} characters"):
        ask_knowledge("x" * too_long)


def test_service_not_running_says_how_to_start_it(monkeypatch):
    def refuse(*args, **kwargs):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(httpx, "stream", refuse)
    with pytest.raises(KnowledgeServiceError, match="python -m app.backend"):
        ask_knowledge("Can a process with a sensitivity list contain a wait statement?")


def test_question_is_posted_to_the_ask_route(monkeypatch):
    seen = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def raise_for_status(self):
            pass

        def iter_lines(self):
            return iter([_line(event="run_finished", result={"sufficient": True})])

    def fake_stream(method, url, json, timeout):
        seen.update(method=method, url=url, json=json, read=timeout.read)
        return FakeResponse()

    monkeypatch.setattr(httpx, "stream", fake_stream)
    result = ask_knowledge("  what is a signal?  ", base_url="http://host:9/", timeout=42)
    assert seen == {"method": "POST", "url": "http://host:9/api/rag/ask",
                    "json": {"question": "what is a signal?"}, "read": 42}
    assert result["sufficient"] is True


def test_address_comes_from_the_settings_file(monkeypatch):
    monkeypatch.setenv("KNOWLEDGE_API_BASE", "http://10.0.0.5:8001/")
    assert knowledge_base_url() == "http://10.0.0.5:8001"
    monkeypatch.delenv("KNOWLEDGE_API_BASE")
    assert knowledge_base_url() == knowledge_client.DEFAULT_BASE_URL


def test_health_check_is_false_when_the_service_is_down(monkeypatch):
    def refuse(*args, **kwargs):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(httpx, "get", refuse)
    assert knowledge_is_up() is False
