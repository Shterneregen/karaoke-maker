"""Identify a source checkout or read the version embedded by build_exe.bat."""
from datetime import datetime, timezone
from pathlib import Path
import re
import subprocess
import sys


def semver():
    folder = Path(__file__).resolve().parent
    if not getattr(sys, "frozen", False):
        folder = folder.parents[2]
    value = (folder / "VERSION").read_text(encoding="ascii").strip()
    number = r"(?:0|[1-9][0-9]*)"
    identifier = rf"(?:{number}|[0-9A-Za-z-]*[A-Za-z-][0-9A-Za-z-]*)"
    pattern = (rf"{number}\.{number}\.{number}(?:-{identifier}(?:\.{identifier})*)?"
               r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?")
    if not re.fullmatch(pattern, value):
        raise ValueError(f"Invalid semantic version in VERSION: {value}")
    return value


def windows_resource(value):
    base = value.split("+")[0]
    numeric = tuple(map(int, base.split("-")[0].split("."))) + (0,)
    if max(numeric) > 65535:
        raise ValueError("Windows version fields must fit in 16 bits.")
    return f"""VSVersionInfo(
    ffi=FixedFileInfo(filevers={numeric}, prodvers={numeric}, mask=63,
                      flags={2 if "-" in base else 0}, OS=262148, fileType=1, subtype=0, date=(0, 0)),
    kids=[StringFileInfo([StringTable('040904b0', [
        StringStruct('ProductName', 'KaraokeMaker'),
        StringStruct('FileDescription', 'KaraokeMaker'),
        StringStruct('FileVersion', '{value}'),
        StringStruct('ProductVersion', '{value}'),
        StringStruct('OriginalFilename', 'KaraokeMaker.exe')])]),
        VarFileInfo([VarStruct('Translation', [1033, 1200])])])
"""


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
    destination.with_name("windows-version.txt").write_text(windows_resource(semver()), encoding="utf-8")
    stamp = datetime.now(timezone.utc).strftime("%Y.%m.%d.%H%M%S UTC")
    destination.write_text(f"{stamp} ({revision()})", encoding="utf-8")
