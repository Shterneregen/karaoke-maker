"""App-local yt-dlp updates and privacy-safe diagnostics."""
from collections import deque
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

import requests

from karaoke_app.core import config
from . import components, desktop
from .storage import linked


def record(action, outcome):
    if desktop.preferences().get("log_checks", True):
        desktop.record_event("YouTube " + action, outcome)


def executable():
    return config.APP_DIR / "tools" / "youtube-update" / "yt-dlp.exe"


def updated():
    path = executable()
    return path.is_file() and not any(linked(p) for p in (path, path.parent, path.parent.parent))


def launcher(python):
    if updated():
        return [executable()]
    if config.PORTABLE:
        return [components.YTDLP.folder / "yt-dlp.exe"]
    return [python, "-m", "yt_dlp"]


def javascript():
    if config.PORTABLE:
        return "deno", components.DENO.folder / "deno.exe"
    for name in ("deno", "node"):
        path = shutil.which(name + ".exe")
        if path:
            return name, Path(path)
    return None, None


def version(command):
    try:
        # Windows can take considerably longer on first launch of the standalone build.
        timeout = 60 if Path(command[0]).name == "yt-dlp.exe" else 12
        result = subprocess.run([*command, "--version"], capture_output=True, timeout=timeout,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if not result.returncode and result.stdout.strip():
            return result.stdout.decode("utf-8", "replace").strip().splitlines()[0][:90]
    except (OSError, subprocess.TimeoutExpired):
        pass
    return ""


def active_version():
    return version(launcher(components.runtime(config.APP_DIR, "cpu")) + ["--ignore-config"])


def numbers(tag):
    if re.fullmatch(r"[0-9]{4}\.[0-9]{1,2}\.[0-9]{1,2}(?:\.[0-9]+)?", tag):
        return tuple(map(int, tag.split(".")))
    return ()


@dataclass(frozen=True)
class Release:
    tag: str
    size: int
    digest: str

    def available(self, current):
        return not current or bool(numbers(current) and numbers(self.tag) > numbers(current))


def latest():
    with requests.get("https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest", timeout=10) as response:
        response.raise_for_status()
        data = response.json()
    tag = data["tag_name"]
    asset = next((a for a in data["assets"] if a["name"] == "yt-dlp.exe"), {})
    digest = asset.get("digest") or ""
    if (not numbers(tag) or not re.fullmatch(r"sha256:[a-f0-9]{64}", digest)
            or not 0 < asset["size"] <= 128 * 1024**2):
        raise ValueError("Invalid release metadata")
    return Release(tag, asset["size"], digest[7:])


class UpdateError(ValueError):
    """A fixed message safe to display and log."""


def install(release):
    try:
        _install(release)
    except Exception as exc:
        reason = "File access failed"
        if isinstance(exc, requests.RequestException):
            reason = "GitHub download failed"
        elif isinstance(exc, UpdateError):
            reason = str(exc)
        record("Update", reason)
        raise
    record("Update", "OK")


def _install(release):
    target = executable()
    if not numbers(release.tag) or not release.available(active_version()):
        raise UpdateError("Check again before updating.")
    for folder in (target.parent.parent, target.parent):
        folder.mkdir(exist_ok=True)
        if linked(folder):
            raise UpdateError("Unsafe update location.")
    url = f"https://github.com/yt-dlp/yt-dlp/releases/download/{release.tag}/yt-dlp.exe"
    with TemporaryDirectory(dir=target.parent) as temp:
        path = Path(temp) / target.name
        digest = hashlib.sha256()
        with requests.get(url, stream=True, timeout=20) as response, path.open("xb") as file:
            response.raise_for_status()
            for chunk in response.iter_content(256 * 1024):
                if file.tell() + len(chunk) > release.size:
                    raise UpdateError("Unexpected download size.")
                file.write(chunk)
                digest.update(chunk)
        if path.stat().st_size != release.size or digest.hexdigest() != release.digest:
            raise UpdateError("Download verification failed.")
        if version([path, "--ignore-config"]) != release.tag:
            raise UpdateError("Version check failed.")
        path.replace(target)


def check():
    current = active_version()
    source = "app update" if updated() else "portable" if config.PORTABLE else "CPU Python"
    engine, path = javascript()
    js = version([path]) if path else ""
    tools = [name for name in ("ffmpeg", "ffprobe") if not components.has_tool(name)]
    lines = [f"yt-dlp ({source})  {current or 'missing or failed to start'}",
             f"JavaScript  {engine or ''} {js or 'unavailable. Install Deno.'}",
             "Missing " + ", ".join(tools) if tools else "FFmpeg and FFprobe found"]
    try:
        with requests.get("https://www.youtube.com/generate_204", timeout=8, allow_redirects=False) as response:
            status = "reachable" if response.status_code == 204 else f"HTTP {response.status_code}"
    except requests.RequestException:
        status = "connection failed"
    if status != "reachable":
        record("Connectivity", status)
    lines.append(f"YouTube  {status}. This test does not check video access.")
    try:
        release = latest()
    except (requests.RequestException, ValueError, TypeError, KeyError, AttributeError):
        release = None
    if release:
        state = "update available" if release.available(current) else (
            "up to date" if numbers(current) else "unknown installed version")
        lines.append(f"Latest stable  {release.tag} ({state})")
    else:
        record("Release", "Could not verify GitHub release")
        lines.append("Could not verify the latest stable release on GitHub. Try again later.")
    return "\n".join(lines), release if release and release.available(current) else None


# Only predefined messages may enter the persistent history.
CAUSES = (
    ("sign in", "YouTube requires sign-in. Use local files or retry later."),
    ("not a bot", "YouTube requested verification."),
    ("private video", "Private video"),
    ("video unavailable", "Video unavailable"),
    ("http error 429", "Rate limited (HTTP 429)"),
    ("http error 403", "Access denied (HTTP 403)"),
    ("javascript", "JavaScript runtime or challenge failed"),
    ("challenge", "Player challenge failed"),
    ("timed out", "Connection timed out"),
    ("getaddrinfo", "DNS lookup failed"),
    ("connection", "Connection failed"),
    ("requested format", "Requested format unavailable"),
    ("no module named", "Python package missing"),
    ("ffmpeg", "FFmpeg failed or missing"),
)


def run(process, cmd, log, cwd):
    action = ("Subtitles" if "--write-subs" in cmd or "--write-auto-subs" in cmd else
              "Analysis" if "--skip-download" in cmd else "Download")
    reason = ""

    def capture(line):
        nonlocal reason
        if not line.startswith("$ "):
            message = line.lower()
            reason = next((label for key, label in CAUSES if key in message), reason)
        log(line)

    try:
        process(cmd, capture, cwd)
    except Exception as exc:
        outcome = reason or ("Could not start yt-dlp" if isinstance(exc, OSError) else "yt-dlp failed")
        record(action, outcome)
        raise
    record(action, "OK")


def history():
    entries = deque(maxlen=30)
    last_request = ""
    for name in ("diagnostics.previous.jsonl", "diagnostics.jsonl"):
        try:
            with (desktop.log_folder() / name).open(encoding="utf-8", errors="replace") as file:
                for line in file:
                    try:
                        event = json.loads(line)
                        if event["operation"].startswith("YouTube "):
                            action = event["operation"][8:]
                            entry = f"{event['time']}  {action}  {event['outcome']}"
                            entries.append(entry)
                            if action in ("Analysis", "Download", "Subtitles"):
                                last_request = entry
                    except (ValueError, KeyError, AttributeError, TypeError):
                        continue
        except OSError:
            pass
    return last_request, "\n".join(reversed(entries))
