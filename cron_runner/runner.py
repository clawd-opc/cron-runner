"""CronRunner — schedule-aware task runner with auto-retry and SQLite logging.

Usage:
    from cron_runner import CronRunner

    runner = CronRunner("tasks.yaml")
    runner.start()        # blocks, runs tasks on their cron schedules
    runner.run_once()     # run all enabled tasks once (for testing)

    # CLI:
    runner.list_tasks()
    runner.show_log("backup-db")
    runner.run_one("backup-db")
"""

import os
import signal
import subprocess
import time
import threading
from datetime import datetime, timezone

from .config import load_config
from .store import RunStore


def _cron_matches(schedule: str, now: datetime) -> bool:
    """Check if a cron expression matches the current time.

    Supports standard 5-field cron: minute hour dom month dow
    Also accepts "*" (run every check), "@every Ns/Nm/Nh" (interval),
    and empty/None (manual-only, no schedule).
    """
    if not schedule or schedule.strip() == "":
        return False  # manual-only task

    s = schedule.strip()

    # @every interval shorthand
    if s.startswith("@every"):
        return False  # handled separately by the scheduler, not per-tick matching

    # Standard cron: 5 fields
    fields = s.split()
    if len(fields) != 5:
        return False

    try:
        minute, hour, dom, month, dow = fields
        return (
            _field_match(minute, now.minute)
            and _field_match(hour, now.hour)
            and _field_match(dom, now.day)
            and _field_match(month, now.month)
            and _field_match(dow, now.isoweekday() % 7)  # Sunday=0
        )
    except (ValueError, IndexError):
        return False


def _field_match(pattern: str, value: int) -> bool:
    """Match a single cron field pattern against a value."""
    if pattern == "*":
        return True
    for part in pattern.split(","):
        part = part.strip()
        if "-" in part:
            lo, hi = part.split("-", 1)
            if int(lo) <= value <= int(hi):
                return True
        elif part == str(value):
            return True
    return False


def _parse_every(spec: str) -> float:
    """Parse @every Ns/Nm/Nh into seconds."""
    import re
    m = re.match(r"@every\s+(\d+)\s*(s|m|h)", spec.strip())
    if not m:
        return 0
    n = int(m.group(1))
    unit = m.group(2)
    if unit == "s":
        return n
    elif unit == "m":
        return n * 60
    elif unit == "h":
        return n * 3600
    return 0


class CronRunner:
    """Schedule tasks defined in a YAML/JSON config, log every run to SQLite."""

    def __init__(self, config_path, db_path=None):
        self.config_path = config_path
        self.store = RunStore(db_path)
        self.store.init()
        self._reload_config()
        self._running = False
        self._lock = threading.Lock()
        self._threads = []

    def _reload_config(self):
        raw = load_config(self.config_path)
        self.tasks = raw["tasks"]

    # ========================= public API =========================

    def list_tasks(self):
        """Return a list of task dicts (name, schedule, enabled)."""
        results = []
        for t in self.tasks:
            last = self.store.recent(task=t["name"], limit=1)
            results.append({
                "name": t["name"],
                "schedule": t.get("schedule") or "manual",
                "enabled": t["enabled"],
                "retries": t["retries"],
                "last_run": last[0]["started"] if last else None,
                "last_status": last[0]["status"] if last else None,
            })
        return results

    def show_log(self, task=None, limit=20):
        """Return recent run logs."""
        return self.store.recent(task=task, limit=limit)

    def stats(self, task=None):
        """Return ok/failed counts."""
        return self.store.stats(task=task)

    def run_once(self):
        """Run all enabled tasks once (no schedule check). Good for testing."""
        for task in self.tasks:
            if task["enabled"]:
                self._execute_task(task)
        return self.store.recent(limit=len(self.tasks))

    def run_one(self, task_name):
        """Run a single task by name."""
        for task in self.tasks:
            if task["name"] == task_name:
                self._execute_task(task)
                return self.store.recent(task=task_name, limit=1)[0]
        raise ValueError(f"Task not found: {task_name}")

    def start(self, tick_seconds=30):
        """Start the scheduler loop. Blocks until stop() is called or SIGTERM/SIGINT.

        Reloads config on every tick so you can add/change tasks without restarting.
        """
        self._running = True
        signal.signal(signal.SIGTERM, self._handle_signal)
        signal.signal(signal.SIGINT, self._handle_signal)

        # Track @every intervals
        last_every = {}

        print(f"cron-runner started ({len(self.tasks)} tasks, tick={tick_seconds}s)")
        print("Press Ctrl+C to stop.")

        while self._running:
            try:
                self._reload_config()
                now = datetime.now()

                for task in self.tasks:
                    if not task["enabled"]:
                        continue

                    schedule = task.get("schedule", "")
                    should_run = False

                    if schedule.startswith("@every"):
                        interval = _parse_every(schedule)
                        if interval > 0:
                            key = task["name"]
                            if key not in last_every or (time.time() - last_every[key]) >= interval:
                                should_run = True
                                last_every[key] = time.time()
                    elif _cron_matches(schedule, now):
                        should_run = True

                    if should_run:
                        t = threading.Thread(
                            target=self._execute_task, args=(task,), daemon=True
                        )
                        t.start()
                        self._threads.append(t)

            except Exception as e:
                print(f"[cron-runner] error in scheduler loop: {e}")

            time.sleep(tick_seconds)

        print("cron-runner stopped.")

    def stop(self):
        """Stop the scheduler loop."""
        self._running = False

    # ========================= internal =========================

    def _handle_signal(self, signum, frame):
        print(f"\nReceived signal {signum}, shutting down...")
        self._running = False

    def _execute_task(self, task):
        """Execute a task with retry logic. All runs logged to SQLite."""
        run_id = None
        max_attempts = task["retries"] + 1

        for attempt in range(1, max_attempts + 1):
            row_id = self.store.start_run(task["name"], attempt=attempt, run_id=run_id)
            if attempt == 1:
                # Capture the run_id from the first attempt for grouping
                row = self.store.conn.execute(
                    "SELECT run_id FROM runs WHERE id=?", (row_id,)
                ).fetchone()
                run_id = row["run_id"]

            ts = datetime.now(timezone.utc).strftime("%H:%M:%S")
            print(f"[{ts}] {task['name']} (attempt {attempt}/{max_attempts})")

            try:
                proc = subprocess.run(
                    task["command"],
                    shell=True,
                    capture_output=True,
                    text=True,
                    timeout=task["timeout"],
                )
                output = proc.stdout.strip() + "\n" + proc.stderr.strip()
                output = output.strip()

                if proc.returncode == 0:
                    self.store.finish_run(row_id, "ok", 0, output)
                    return  # success, no retry needed
                else:
                    self.store.finish_run(row_id, "failed", proc.returncode, output)
                    if attempt < max_attempts:
                        time.sleep(2 ** attempt)  # exponential backoff: 2s, 4s, 8s...

            except subprocess.TimeoutExpired as e:
                output = e.stdout or "" + "\n" + (e.stderr or "")
                output = output.strip() or f"timed out after {task['timeout']}s"
                self.store.finish_run(row_id, "timeout", -1, output)
                if attempt < max_attempts:
                    time.sleep(2 ** attempt)

            except Exception as e:
                self.store.finish_run(row_id, "failed", -2, str(e))
                if attempt < max_attempts:
                    time.sleep(2 ** attempt)

    def close(self):
        """Close the database connection."""
        self.stop()
        self.store.close()
