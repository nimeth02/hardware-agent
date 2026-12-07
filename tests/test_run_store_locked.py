"""A locked traces.db must never end a run. 2026-12-02 run b8139c36:
another program held the file, the RTL worker's notes failed to save, the
run died at step 78, the half-finished save kept the file locked, and the
page showed "running" for good. No LLM, no MCP."""

from __future__ import annotations

import sqlite3

import pytest

from observability import run_store as rs
from observability.agent_run import EventType, emit_event, observe_run
from observability.run_store import AgentRunStore


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(rs, "BUSY_TIMEOUT_SECONDS", 0.2)   # give up fast in tests
    return AgentRunStore(tmp_path / "runs.db")


def _hold_write_lock(path) -> sqlite3.Connection:
    other = sqlite3.connect(path, timeout=0, isolation_level=None)
    other.execute("BEGIN EXCLUSIVE")
    return other


def _release(conn: sqlite3.Connection) -> None:
    conn.execute("ROLLBACK")
    conn.close()


def test_failed_save_is_logged_not_raised(store, caplog):
    store.create_run("r1", "orchestrator", None, None, {})
    other = _hold_write_lock(store.db_path)
    try:
        store.add_event("r1", EventType.KNOWLEDGE, 1, None, "ok", {"n": 1})
        store.add_llm_call("r1", 2, "m", None, [], {}, 1, 1, 1.0, "ok", None)
        store.add_tool_call("r1", 3, "run_xelab", {}, "out", 1.0, "ok", None)
        store.finish_run("r1", "completed", None, None)
    finally:
        _release(other)
    assert "run record not saved (add_event)" in caplog.text
    store.add_event("r1", EventType.KNOWLEDGE, 4, None, "ok", {"n": 4})   # saving works again
    assert [e["step"] for e in store.get_run("r1")["events"]] == [4]


def test_failed_save_leaves_the_file_unlocked(store):
    """The b8139c36 lock: a save whose last step failed (a reader was still
    busy with the file) stayed open and blocked everyone after it."""
    store.create_run("r1", "orchestrator", None, None, {})
    reader = sqlite3.connect(store.db_path, isolation_level=None)
    reader.execute("BEGIN")
    reader.execute("SELECT COUNT(*) FROM agent_events").fetchone()   # keeps a read lock open
    store.add_event("r1", EventType.KNOWLEDGE, 1, None, "ok", {})    # cannot finish its save
    reader.execute("COMMIT")
    reader.close()
    check = sqlite3.connect(store.db_path, timeout=0, isolation_level=None)
    check.execute("BEGIN EXCLUSIVE")   # "database is locked" here if the failed save were still open
    check.execute("ROLLBACK")
    check.close()


def test_run_carries_on_and_finishes_when_a_note_cannot_be_saved(store):
    with observe_run("orchestrator", {}, store=store) as handle:
        other = _hold_write_lock(store.db_path)
        try:
            emit_event(EventType.KNOWLEDGE, "ok", {"question": "fix this"})   # agent code saving a note
        finally:
            _release(other)
        handle.set_result({"status": "COMPLETE"})
    assert store.get_run(handle.run_id)["status"] == "completed"


def test_run_that_cannot_be_created_is_not_started(store):
    other = _hold_write_lock(store.db_path)
    try:
        with pytest.raises(sqlite3.OperationalError):
            store.create_run("r2", "orchestrator", None, None, {})
    finally:
        _release(other)
