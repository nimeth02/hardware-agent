# observability/storage.py — SQLite persistence for LLM call traces
#
# One flat table, newest-first reads. SQLite (stdlib) keeps this dependency-free
# and durable across restarts without needing a real database server.

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from pathlib import Path

from observability.run_store import connect, never_stops_the_run

DB_PATH = Path(__file__).resolve().parent / "traces.db"


def _connect():
    """Opens with a 30 s wait and always closes, also after a failed save
    (see run_store.connect)."""
    return connect(DB_PATH)


def init_db() -> None:
    with _connect() as conn:
        _create_tables(conn)


def _create_tables(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS traces (
            id TEXT PRIMARY KEY,
            created_at REAL NOT NULL,
            source TEXT,
            model TEXT,
            input_messages TEXT,
            output_text TEXT,
            duration_ms REAL,
            usage TEXT,
            error TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS steps (
            id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL,
            step TEXT NOT NULL,
            status TEXT NOT NULL,
            started_at REAL NOT NULL,
            duration_ms REAL,
            error TEXT
        )
        """
    )


init_db()


@never_stops_the_run
def save_trace(trace: dict) -> str:
    trace_id = str(uuid.uuid4())
    with _connect() as conn:
        _insert_trace(conn, trace_id, trace)
    return trace_id


def _insert_trace(conn: sqlite3.Connection, trace_id: str, trace: dict) -> None:
    conn.execute(
        """
        INSERT INTO traces
            (id, created_at, source, model, input_messages, output_text, duration_ms, usage, error)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            trace_id,
            time.time(),
            trace.get("source"),
            trace.get("model"),
            json.dumps(trace.get("input_messages") or []),
            trace.get("output_text"),
            trace.get("duration_ms"),
            json.dumps(trace.get("usage")) if trace.get("usage") else None,
            trace.get("error"),
        ),
    )


def _row_to_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["input_messages"] = json.loads(d["input_messages"]) if d["input_messages"] else []
    d["usage"] = json.loads(d["usage"]) if d["usage"] else None
    return d


def list_traces(limit: int = 100) -> list[dict]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM traces ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
    return [_row_to_dict(r) for r in rows]


def get_trace(trace_id: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM traces WHERE id = ?", (trace_id,)).fetchone()
    return _row_to_dict(row) if row else None


@never_stops_the_run
def save_steps(steps: list[dict]) -> None:
    with _connect() as conn:
        _insert_steps(conn, steps)


def _insert_steps(conn: sqlite3.Connection, steps: list[dict]) -> None:
    conn.executemany(
        """
        INSERT INTO steps (id, run_id, step, status, started_at, duration_ms, error)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                str(uuid.uuid4()),
                s["run_id"],
                s["step"],
                s["status"],
                s["started_at"],
                s.get("duration_ms"),
                s.get("error"),
            )
            for s in steps
        ],
    )


def list_steps(run_id: str) -> list[dict]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM steps WHERE run_id = ? ORDER BY started_at", (run_id,)
        ).fetchall()
    return [dict(r) for r in rows]
