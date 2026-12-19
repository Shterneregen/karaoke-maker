"""Local desktop preferences and size-limited diagnostic history."""
from datetime import datetime
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

from karaoke_app.core import config


_lock = Lock()
LOG_LIMIT = 1024 * 1024


def preferences_path():
    return config.CONFIG_PATH.with_name("ui_settings.json")


def preferences():
    try:
        values = json.loads(preferences_path().read_bytes())
        return values if isinstance(values, dict) else {}
    except (OSError, ValueError):
        return {}


def update_preferences(**changes):
    with _lock:
        path = preferences_path()
        values = preferences()
        values.update(changes)
        with NamedTemporaryFile(dir=path.parent, delete=False) as file:
            temp = Path(file.name)
        try:
            temp.write_text(json.dumps(values, ensure_ascii=False, indent=2), encoding="utf-8")
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def log_folder():
    return config.CONFIG_PATH.parent / "logs"


def record_event(operation, outcome, checks=()):
    """Store structured results only. Never copy raw commands, errors or settings."""
    entry = dict(time=datetime.now().astimezone().isoformat(timespec="seconds"),
                 operation=operation, outcome=outcome)
    if checks:
        entry["checks"] = []
        for check in checks:
            item = dict(component=check.name, status=check.status)
            if check.status == "OK" and check.name in ("GPU", "CPU runtime", "CUDA runtime", "Generation"):
                item["detail"] = check.detail
            elif check.status == "OK" and check.name in ("FFmpeg", "FFprobe"):
                item["version"] = check.detail.split()[0]
            elif check.name == "Alignment" and check.status in ("Cached", "Not cached"):
                item["language"] = check.detail.split()[0]
            elif check.status in ("Missing", "Error", "Unavailable"):
                causes = {"timeout": "timeout", "exceeded": "timeout", "missing": "missing dependency",
                          "install": "installation required", "unsupported": "unsupported",
                          "supported compute": "compute type", "unknown": "unknown model",
                          "driver": "GPU driver", "unavailable": "unavailable"}
                detail = check.detail.lower()
                item["reason"] = next((value for key, value in causes.items() if key in detail), "check failed")
            entry["checks"].append(item)
    try:
        with _lock:
            folder = log_folder()
            folder.mkdir(exist_ok=True)
            path = folder / "diagnostics.jsonl"
            if path.exists() and path.stat().st_size >= LOG_LIMIT:
                path.replace(folder / "diagnostics.previous.jsonl")
            with path.open("a", encoding="utf-8") as file:
                file.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return True
    except OSError:
        return False
