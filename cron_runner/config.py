"""Task configuration — reads YAML (preferred) or JSON, validates fields.

YAML format:

  tasks:
    - name: backup-db
      schedule: "0 2 * * *"
      command: pg_dump -U postgres mydb > /backups/db.sql
      retries: 3
      timeout: 300
      enabled: true

If PyYAML is not installed, falls back to JSON (same structure).
"""

import json
import os
from datetime import datetime, timezone


def load_config(path):
    """Load task config from YAML (preferred) or JSON.

    Returns a validated dict with a 'tasks' list.
    """
    if not os.path.exists(path):
        raise FileNotFoundError(f"Config file not found: {path}")

    with open(path, "r", encoding="utf-8") as f:
        raw = f.read()

    ext = os.path.splitext(path)[1].lower()

    if ext in (".yaml", ".yml"):
        data = _try_yaml(raw, path)
    elif ext == ".json":
        data = json.loads(raw)
    else:
        # Guess by content: YAML if PyYAML available, else treat as JSON
        data = _try_yaml(raw, path) if _has_yaml() else json.loads(raw)

    return _validate(data, path)


def _has_yaml():
    try:
        import yaml  # noqa: F401
        return True
    except ImportError:
        return False


def _try_yaml(raw, path):
    try:
        import yaml
        return yaml.safe_load(raw)
    except ImportError:
        raise RuntimeError(
            "YAML config detected but PyYAML is not installed. "
            "Install it with: pip install pyyaml\n"
            "Or convert your config to JSON."
        )
    except yaml.YAMLError as e:
        raise ValueError(f"Invalid YAML in {path}: {e}")


def _validate(data, path):
    if not isinstance(data, dict):
        raise ValueError(f"Config must be a dict, got {type(data).__name__}")

    tasks = data.get("tasks", [])
    if not isinstance(tasks, list):
        raise ValueError(f"'tasks' must be a list, got {type(tasks).__name__}")

    if not tasks:
        raise ValueError(f"No tasks defined in {path}")

    validated = []
    defaults = {
        "retries": 0,
        "timeout": 300,
        "enabled": True,
        "schedule": None,
    }

    for i, t in enumerate(tasks):
        if not isinstance(t, dict):
            raise ValueError(f"Task #{i+1} must be a dict")

        name = t.get("name", "").strip()
        command = t.get("command", "").strip()

        if not name:
            raise ValueError(f"Task #{i+1} is missing 'name'")
        if not command:
            raise ValueError(f"Task '{name}' is missing 'command'")

        entry = {
            "name": name,
            "command": command,
            "schedule": t.get("schedule", defaults["schedule"]),
            "retries": int(t.get("retries", defaults["retries"])),
            "timeout": int(t.get("timeout", defaults["timeout"])),
            "enabled": bool(t.get("enabled", defaults["enabled"])),
        }

        if entry["retries"] < 0:
            raise ValueError(f"Task '{name}': retries must be >= 0")
        if entry["timeout"] < 1:
            raise ValueError(f"Task '{name}': timeout must be >= 1")

        validated.append(entry)

    return {"tasks": validated, "source": path, "loaded_at": datetime.now(timezone.utc).isoformat()}
