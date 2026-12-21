"""Identify a source checkout or read the version embedded by build_exe.bat."""
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import sys


def revision():
    root = Path(__file__).resolve().parents[3]
    if (root / ".git").exists():
        try:
            return subprocess.check_output(
                ["git", "describe", "--tags", "--always", "--dirty", "--abbrev=10"],
                cwd=root, stderr=subprocess.DEVNULL, text=True, timeout=3,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            ).strip()
        except (OSError, subprocess.SubprocessError, UnicodeError):
            pass
    return "unversioned"


def version():
    if getattr(sys, "frozen", False):
        try:
            return Path(__file__).with_name("build-version.txt").read_text(encoding="utf-8").strip()
        except OSError:
            return "Unknown build"
    return f"Source ({revision()})"


if __name__ == "__main__":
    destination = Path(sys.argv[1])
    destination.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y.%m.%d.%H%M%S UTC")
    destination.write_text(f"{stamp} ({revision()})", encoding="utf-8")
