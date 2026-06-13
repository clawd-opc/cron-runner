"""cron-runner — painless cron with YAML config, SQLite logs, and auto-retry.

Zero dependencies. PyYAML is optional — falls back to JSON.
"""

from .runner import CronRunner
from .config import load_config

__all__ = ["CronRunner", "load_config"]
__version__ = "0.1.0"
