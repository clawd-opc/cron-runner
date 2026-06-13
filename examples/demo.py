#!/usr/bin/env python3
"""Demo: run tasks defined in tasks.yaml and see the SQLite execution log.

This demo creates 3 sample tasks, runs them once, and shows the log.

Usage:
    python3 examples/demo.py
"""

import os
import sys
import tempfile

# Add project root to path for demo use
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cron_runner import CronRunner

# Sample config: 3 tasks — one that works, one that fails, one with retry
SAMPLE_CONFIG = """
tasks:
  - name: hello-world
    schedule: "0 9 * * *"
    command: echo "Hello from cron-runner" && date

  - name: failing-task
    schedule: "* * * * *"
    command: exit 1
    retries: 2

  - name: slow-task
    schedule: "@every 1h"
    command: sleep 2 && echo "done"
    timeout: 5
"""


def main():
    # Write sample config to a temp file
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".yaml", delete=False, encoding="utf-8"
    ) as f:
        f.write(SAMPLE_CONFIG)
        config_path = f.name

    # Use a temp SQLite database
    db_path = os.path.join(tempfile.mkdtemp(), "demo.db")

    try:
        runner = CronRunner(config_path, db_path=db_path)

        print("=" * 64)
        print("  CRON-RUNNER DEMO")
        print("=" * 64)
        print()
        print("Tasks loaded:")
        for t in runner.list_tasks():
            print(f"  {t['name']:<20} schedule={t['schedule']:<12} retries={t['retries']}")
        print()

        print("Running all tasks once...")
        print("-" * 64)
        runner.run_once()
        print("-" * 64)
        print()

        print("Execution log:")
        for row in runner.show_log():
            status_icon = "✅" if row["status"] == "ok" else "❌" if row["status"] == "failed" else "⏱️"
            print(f"  {status_icon} {row['task']:<20} {row['status']:<8} "
                  f"attempt={row['attempt']} exit={row['exit_code']}")
        print()

        print("Stats:", runner.stats())
        print()

        runner.close()

    finally:
        os.unlink(config_path)


if __name__ == "__main__":
    main()
