"""SQLite execution log — records every run with status, output, timing.

Schema:
  CREATE TABLE runs (
      id        INTEGER PRIMARY KEY AUTOINCREMENT,
      task      TEXT    NOT NULL,
      started   TEXT    NOT NULL,  -- ISO 8601
      finished  TEXT,              -- NULL if still running
      status    TEXT    NOT NULL,  -- 'running' | 'ok' | 'failed' | 'timeout' | 'killed'
      exit_code INTEGER,
      output    TEXT,              -- stdout + stderr
      attempt   INTEGER DEFAULT 1, -- retry counter for this run
      run_id    TEXT    NOT NULL   -- groups retries of the same trigger
  );

  CREATE INDEX idx_run_id ON runs(run_id);
  CREATE INDEX idx_task ON runs(task);
"""

import os
import sqlite3
import uuid
from datetime import datetime, timezone


class RunStore:
    """SQLite-backed execution log."""

    def __init__(self, db_path=None):
        if db_path is None:
            db_path = os.path.join(
                os.path.expanduser("~"), ".cron-runner", "runs.db"
            )
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self.db_path = db_path
        self._conn = None

    @property
    def conn(self):
        if self._conn is None:
            self._conn = sqlite3.connect(self.db_path)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL")
        return self._conn

    def init(self):
        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS runs (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                task      TEXT    NOT NULL,
                started   TEXT    NOT NULL,
                finished  TEXT,
                status    TEXT    NOT NULL DEFAULT 'running',
                exit_code INTEGER,
                output    TEXT    DEFAULT '',
                attempt   INTEGER DEFAULT 1,
                run_id    TEXT    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_task ON runs(task);
            CREATE INDEX IF NOT EXISTS idx_run_id ON runs(run_id);
        """)
        self.conn.commit()

    def start_run(self, task_name, attempt=1, run_id=None):
        """Begin a run; returns (row_id, run_id)."""
        if run_id is None:
            run_id = uuid.uuid4().hex[:12]
        now = datetime.now(timezone.utc).isoformat()
        cur = self.conn.execute(
            "INSERT INTO runs (task, started, status, attempt, run_id) VALUES (?,?,?,?,?)",
            (task_name, now, "running", attempt, run_id),
        )
        self.conn.commit()
        return cur.lastrowid, run_id

    def finish_run(self, row_id, status, exit_code, output=""):
        """Mark a run as completed, failed, or timed out."""
        now = datetime.now(timezone.utc).isoformat()
        output_clean = output[:5000]  # truncate very long output
        self.conn.execute(
            "UPDATE runs SET finished=?, status=?, exit_code=?, output=? WHERE id=?",
            (now, status, exit_code, output_clean, row_id),
        )
        self.conn.commit()

    def recent(self, task=None, limit=20):
        """Return recent runs, optionally filtered by task name."""
        if task:
            rows = self.conn.execute(
                "SELECT * FROM runs WHERE task=? ORDER BY id DESC LIMIT ?",
                (task, limit),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM runs ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def stats(self, task=None):
        """Return ok/failed/timeout counts, optionally filtered by task."""
        base = "SELECT status, COUNT(*) as cnt FROM runs"
        params = []
        if task:
            base += " WHERE task = ?"
            params.append(task)
        base += " GROUP BY status"
        rows = self.conn.execute(base, params).fetchall()
        return {r["status"]: r["cnt"] for r in rows}

    def close(self):
        if self._conn:
            self._conn.close()
            self._conn = None
