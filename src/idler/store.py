from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from dataclasses import dataclass
from typing import Any

from .config import JobSpec

TERMINAL = ("done", "failed", "cancelled")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    state TEXT NOT NULL,
    spec TEXT NOT NULL,
    priority INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    not_before REAL NOT NULL,
    started_at REAL,
    finished_at REAL,
    attempts INTEGER NOT NULL DEFAULT 0,
    node TEXT,
    model TEXT,
    result TEXT,
    response TEXT,
    error TEXT,
    source TEXT
);
CREATE INDEX IF NOT EXISTS jobs_queue ON jobs (state, priority DESC, created_at);
CREATE TABLE IF NOT EXISTS schedules (
    id TEXT PRIMARY KEY,
    cron TEXT NOT NULL,
    spec TEXT NOT NULL,
    next_run REAL NOT NULL,
    source TEXT NOT NULL
);
"""


@dataclass
class Job:
    id: str
    state: str
    spec: JobSpec
    priority: int
    created_at: float
    not_before: float
    started_at: float | None
    finished_at: float | None
    attempts: int
    node: str | None
    model: str | None
    result: str | None
    response: Any
    error: str | None
    source: str | None

    def public(self, full: bool = False) -> dict[str, Any]:
        data = {
            "id": self.id,
            "state": self.state,
            "node": self.node,
            "model": self.model,
            "priority": self.priority,
            "attempts": self.attempts,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "result": self.result,
            "error": self.error,
            "source": self.source,
            "client": self.spec.client,
        }
        if full:
            data["spec"] = self.spec.model_dump(exclude_unset=True)
            data["response"] = self.response
        return data


@dataclass
class StoredSchedule:
    id: str
    cron: str
    spec: JobSpec
    next_run: float
    source: str

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "cron": self.cron,
            "next_run": self.next_run,
            "source": self.source,
            "job": self.spec.model_dump(exclude_unset=True),
        }


def _job(row: sqlite3.Row) -> Job:
    return Job(
        id=row["id"],
        state=row["state"],
        spec=JobSpec.model_validate_json(row["spec"]),
        priority=row["priority"],
        created_at=row["created_at"],
        not_before=row["not_before"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        attempts=row["attempts"],
        node=row["node"],
        model=row["model"],
        result=row["result"],
        response=json.loads(row["response"]) if row["response"] else None,
        error=row["error"],
        source=row["source"],
    )


def _schedule(row: sqlite3.Row) -> StoredSchedule:
    return StoredSchedule(
        id=row["id"],
        cron=row["cron"],
        spec=JobSpec.model_validate_json(row["spec"]),
        next_run=row["next_run"],
        source=row["source"],
    )


class Store:
    def __init__(self, path: str = ":memory:"):
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        if path != ":memory:":
            self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(_SCHEMA)

    def close(self) -> None:
        self._db.close()

    def _run(self, sql: str, args: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._db.execute(sql, args)

    def _all(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def add(self, spec: JobSpec, now: float, source: str | None = None) -> Job:
        job_id = uuid.uuid4().hex[:12]
        self._run(
            "INSERT INTO jobs (id, state, spec, priority, created_at, not_before, source)"
            " VALUES (?, 'queued', ?, ?, ?, ?, ?)",
            (job_id, spec.model_dump_json(exclude_unset=True), spec.priority, now, now, source),
        )
        return self.get(job_id)

    def get(self, job_id: str) -> Job | None:
        rows = self._all("SELECT * FROM jobs WHERE id = ?", (job_id,))
        return _job(rows[0]) if rows else None

    def list(self, state: str | None = None, limit: int = 50, client: str | None = None) -> list[Job]:
        where, args = [], []
        if state:
            where.append("state = ?")
            args.append(state)
        if client:
            where.append("json_extract(spec, '$.client') = ?")
            args.append(client)
        rows = self._all(
            "SELECT * FROM jobs" + (" WHERE " + " AND ".join(where) if where else "")
            + " ORDER BY created_at DESC LIMIT ?",
            (*args, limit),
        )
        return [_job(row) for row in rows]

    def queued(self, now: float) -> list[Job]:
        rows = self._all(
            "SELECT * FROM jobs WHERE state = 'queued' AND not_before <= ?"
            " ORDER BY priority DESC, created_at, rowid",
            (now,),
        )
        return [_job(row) for row in rows]

    def waiting(self) -> list[Job]:
        rows = self._all(
            "SELECT * FROM jobs WHERE state = 'queued' ORDER BY priority DESC, created_at, rowid"
        )
        return [_job(row) for row in rows]

    def finished_since(self, since: float, limit: int = 200) -> list[Job]:
        rows = self._all(
            "SELECT * FROM jobs WHERE state IN ('done', 'failed', 'cancelled') AND finished_at >= ?"
            " ORDER BY finished_at DESC LIMIT ?",
            (since, limit),
        )
        return [_job(row) for row in rows]

    def counts_since(self, since: float) -> dict[str, int]:
        rows = self._all(
            "SELECT state, COUNT(*) n FROM jobs WHERE state IN ('done', 'failed', 'cancelled')"
            " AND finished_at >= ? GROUP BY state",
            (since,),
        )
        return {row["state"]: row["n"] for row in rows}

    def counts(self) -> dict[str, int]:
        return {row["state"]: row["n"] for row in self._all("SELECT state, COUNT(*) n FROM jobs GROUP BY state")}

    def start(self, job_id: str, node: str, model: str, now: float) -> bool:
        cursor = self._run(
            "UPDATE jobs SET state = 'running', node = ?, model = ?, started_at = ?, attempts = attempts + 1,"
            " error = NULL WHERE id = ? AND state = 'queued'",
            (node, model, now, job_id),
        )
        return cursor.rowcount == 1

    def requeue(self, job_id: str, not_before: float, error: str | None = None, refund: bool = False) -> None:
        self._run(
            "UPDATE jobs SET state = 'queued', not_before = ?, error = ?, started_at = NULL,"
            " attempts = attempts - ? WHERE id = ? AND state = 'running'",
            (not_before, error, 1 if refund else 0, job_id),
        )

    def finish(
        self,
        job_id: str,
        state: str,
        now: float,
        result: str | None = None,
        response: Any = None,
        error: str | None = None,
    ) -> bool:
        cursor = self._run(
            "UPDATE jobs SET state = ?, finished_at = ?, result = ?, response = ?, error = ?"
            " WHERE id = ? AND state IN ('queued', 'running')",
            (state, now, result, json.dumps(response) if response is not None else None, error, job_id),
        )
        return cursor.rowcount == 1

    def recover(self, now: float) -> int:
        cursor = self._run(
            "UPDATE jobs SET state = 'queued', not_before = ?, started_at = NULL, attempts = attempts - 1"
            " WHERE state = 'running'",
            (now,),
        )
        return cursor.rowcount

    def add_schedule(self, cron: str, spec: JobSpec, next_run: float, source: str = "api") -> StoredSchedule:
        schedule_id = uuid.uuid4().hex[:12]
        self._run(
            "INSERT INTO schedules (id, cron, spec, next_run, source) VALUES (?, ?, ?, ?, ?)",
            (schedule_id, cron, spec.model_dump_json(exclude_unset=True), next_run, source),
        )
        return StoredSchedule(schedule_id, cron, spec, next_run, source)

    def schedules(self) -> list[StoredSchedule]:
        return [_schedule(row) for row in self._all("SELECT * FROM schedules ORDER BY next_run")]

    def due_schedules(self, now: float) -> list[StoredSchedule]:
        return [_schedule(row) for row in self._all("SELECT * FROM schedules WHERE next_run <= ?", (now,))]

    def set_next_run(self, schedule_id: str, next_run: float) -> None:
        self._run("UPDATE schedules SET next_run = ? WHERE id = ?", (next_run, schedule_id))

    def delete_schedule(self, schedule_id: str) -> bool:
        return self._run("DELETE FROM schedules WHERE id = ? AND source = 'api'", (schedule_id,)).rowcount == 1

    def clear_config_schedules(self) -> None:
        self._run("DELETE FROM schedules WHERE source = 'config'")
