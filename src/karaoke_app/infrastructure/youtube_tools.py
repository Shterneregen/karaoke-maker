"""App-local yt-dlp updates and privacy-safe diagnostics."""
from collections import deque
from dataclasses import dataclass, replace
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import socket
import subprocess
from tempfile import TemporaryDirectory
from threading import Lock
from time import monotonic

import requests

from karaoke_app.core import config
from . import components, desktop, network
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


MINIMUM = {"deno": (2, 3, 0), "node": (22, 0, 0)}


@dataclass(frozen=True)
class JavaScript:
    engine: str
    path: Path | None
    detail: str
    managed: tuple = ()


def parse_version(engine, output):
    prefix = "deno " if engine == "deno" else "v"
    match = re.fullmatch(prefix + r"(\d{1,5}\.\d{1,5}\.\d{1,5})(?: \(.+\))?", output)
    return tuple(map(int, match[1].split("."))) if match else ()


@lru_cache(maxsize=24)
def _probe(engine, path, modified, size):
    return parse_version(engine, version([path]))


def javascript():
    managed = components.DENO.folder / "deno.exe"
    candidates = [("deno", managed)]
    if not config.PORTABLE:
        for engine in ("deno", "node"):
            path = shutil.which(engine + ".exe")
            if path:
                candidates.append((engine, Path(path)))
    problems = []
    for engine, path in candidates:
        try:
            if path == managed:
                components.check_folder(path.parent)
                if not path.is_file():
                    continue
                if linked(path):
                    raise ValueError("Linked executable")
            stat = path.stat()
            number = _probe(engine, path, stat.st_mtime_ns, stat.st_size)
        except (OSError, ValueError):
            number = ()
        label = "Managed Deno" if path == managed else "System " + ("Deno" if engine == "deno" else "Node.js")
        installed = ".".join(map(str, number)) or "unavailable"
        if number >= MINIMUM[engine]:
            return JavaScript(engine, path, f"{label} {installed}  |  {path}", number if path == managed else ())
        required = ".".join(map(str, MINIMUM[engine]))
        problems.append(f"{label} {installed} is incompatible. Required version {required} or newer.")
    return JavaScript("", None, " ".join(problems + ["No compatible JavaScript runtime. Install Deno."]))


def deno_version(package):
    return parse_version("deno", package.title.lower())


def verify_deno(path, package):
    expected = deno_version(package)
    if expected < MINIMUM["deno"] or parse_version("deno", version([path])) != expected:
        raise ValueError("Deno version verification failed. The previous installation is unchanged.")
    if javascript().managed > expected:
        raise ValueError("A newer Deno is installed. Check YouTube for updates.")


def latest_deno():
    with requests.get("https://api.github.com/repos/denoland/deno/releases/latest", timeout=10) as response:
        response.raise_for_status()
        data = response.json()
    tag = data["tag_name"]
    asset = next((a for a in data["assets"] if a["name"] == components.DENO_ASSET), {})
    digest = asset.get("digest") or ""
    if (not re.fullmatch(r"v\d{1,5}\.\d{1,5}\.\d{1,5}", tag)
            or not re.fullmatch(r"sha256:[a-f0-9]{64}", digest)
            or not 0 < asset["size"] <= 128 * 1024**2):
        raise ValueError("Invalid Deno release metadata")
    url = f"https://github.com/denoland/deno/releases/download/{tag}/{components.DENO_ASSET}"
    package = replace(components.DENO, title="Deno " + tag[1:], url=url, size=asset["size"], sha256=digest[7:])
    return package if deno_version(package) > deno_version(components.DENO) else components.DENO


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


def network_check(route=None):
    """Only probe public infrastructure. Never send a recording URL or follow redirects."""
    preview = route is not None
    route = route or network.current()
    lines = ["YouTube route  " + route.label()]
    targets = [("YouTube", "https://www.youtube.com/generate_204"),
               ("Thumbnails", "https://i.ytimg.com/robots.txt")]
    if route.enabled:
        try:
            route.validate()
            with socket.create_connection((route.host, route.port), timeout=route.timeout):
                lines.append("Proxy TCP connection established.")
        except ValueError as exc:
            return str(exc)
        except OSError:
            return "\n".join(lines + ["Proxy unreachable. Check the server and port. No direct retry."])
    if not preview:
        targets.append(("GitHub (system defaults)", "https://api.github.com/"))
    for label, url in targets:
        start = monotonic()
        try:
            selected = network.Route() if url == "https://api.github.com/" else route
            with network.get(url, selected, (4, 5)) as response:
                code = response.status_code
                status = f"HTTPS reachable (HTTP {code})"
                if 300 <= code < 400:
                    status += ". Unexpected redirect. Check network sign-in."
                elif code in (403, 429):
                    status += ". Access limited. Retry later."
                elif code >= 500:
                    status += ". Service error. Retry later."
        except requests.exceptions.SSLError:
            status = "TLS verification failed. Check the system clock and trusted certificates."
        except requests.exceptions.ProxyError:
            status = "Proxy connection failed. Check proxy settings."
        except requests.exceptions.InvalidSchema:
            status = "Proxy support unavailable. Repair the application installation."
        except requests.Timeout:
            status = "Connection timed out. Check network connectivity."
        except requests.RequestException as exc:
            cause = exc
            for _ in range(8):
                if not cause.__context__ or isinstance(cause, socket.gaierror):
                    break
                cause = cause.__context__
            if isinstance(cause, socket.gaierror):
                status = "DNS lookup failed. Check your DNS settings."
            elif selected.enabled:
                status = "Proxy request failed. Check protocol, authentication and DNS settings."
            else:
                status = "HTTPS connection failed. Check connectivity and firewall settings."
        line = f"{label}  {status}  ({(monotonic() - start) * 1000:.0f} ms)"
        lines.append(line)
        if not preview and not status.startswith("HTTPS reachable (HTTP 2"):
            record("Connectivity", line)
    return "\n".join(lines + ["These checks do not test access to a recording."])


def check():
    current = active_version()
    source = "app update" if updated() else "portable" if config.PORTABLE else "CPU Python"
    js = javascript()
    tools = [name for name in ("ffmpeg", "ffprobe") if not components.has_tool(name)]
    lines = [f"yt-dlp ({source})  {current or 'missing or failed to start'}",
             f"JavaScript  {js.detail}",
             "Missing " + ", ".join(tools) if tools else "FFmpeg and FFprobe found"]
    lines.append(network_check())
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
    try:
        deno = latest_deno()
        lines.append(f"Latest stable  {deno.title}")
    except (requests.RequestException, ValueError, TypeError, KeyError, AttributeError):
        deno = components.DENO
        lines.append(f"Deno update check unavailable. Bundled installer targets {deno.title}.")
    if js.managed >= deno_version(deno):
        deno = None
    return "\n".join(lines), release if release and release.available(current) else None, deno


BOT = "Bot verification required. Check the video in your browser. Pause requests and retry later or import local files."
LIMIT = "Rate limited. Pause requests and retry later. Avoid repeated analysis."
COOLDOWNS = {BOT: ("Bot verification required", 900), LIMIT: ("Rate limited", 300)}


# Higher priority wins across warnings and errors. Only fixed text goes into the UI and history.
CAUSES = (
    (("proxy authentication", "http error 407", "socks5", "proxyerror", "cannot connect to proxy",
      "failed to connect to proxy", "proxy connection", "tunnel connection failed"),
     "Proxy connection failed. Test the connection in Settings > Network."),
    (("not a bot", "unusual traffic", "automated queries", "verify you are human"), BOT),
    (("http error 429", "http 429", "too many requests", "rate limit", "rate-limit"), LIMIT),
    (("private video", "video is private"),
     "Video restricted. Private video. Check access with the owner or choose another recording."),
    (("age-restricted", "age restricted", "confirm your age", "members-only", "members only",
      "join this channel", "not available in your country", "blocked in your country", "copyright"),
     "Video restricted. Check viewing restrictions in your browser or choose another recording."),
    (("sign in", "sign-in required", "login required", "authentication required", "http error 401"),
     "Authentication required. YouTube requires sign-in. Check access in your browser. "
     "KaraokeMaker does not share browser sessions. Import local files if available."),
    (("javascript runtime", "js runtime", "challenge solving failed", "challenge solver",
      "signature extraction failed", "nsig extraction failed", "n challenge", "player challenge",
      "javascript challenge", "js challenge"),
     "JavaScript challenge failed. Open Settings > Components > Check YouTube. "
     "Check Deno or Node.js and update yt-dlp if available."),
    (("http error 403", "http 403", "403 forbidden"),
     "Access denied (HTTP 403). Refresh metadata once. If access is still denied, try later."),
    (("video unavailable", "video is unavailable", "video has been removed"),
     "Video unavailable. Check the link in your browser or choose another recording."),
    (("timed out", "timeout", "getaddrinfo", "connection", "network is unreachable", "name resolution"),
     "Could not reach YouTube. Check your connection and retry."),
    (("requested format", "no video formats"),
     "Requested format unavailable. Refresh metadata and choose another quality."),
    (("no module named", "ffmpeg not found", "ffprobe not found"),
     "Missing dependency. Check yt-dlp and FFmpeg in Settings > Components."),
)

START_ERROR = "Could not start yt-dlp. Check the installation in Settings > Components."
UNKNOWN = "yt-dlp failed. Check the link and run Check YouTube in Settings > Components."


class RequestPause:
    """One local cooldown for all yt-dlp workflows in this application session."""
    def __init__(self):
        self.lock = Lock()
        self.until = 0
        self.label = ""

    def start(self, label, seconds):
        with self.lock:
            until = monotonic() + seconds
            if until > self.until:
                self.until, self.label = until, label

    def message(self):
        with self.lock:
            seconds = math.ceil(self.until - monotonic())
            if seconds <= 0:
                return ""
            return (f"{self.label}. Online requests paused. Retry in {seconds // 60:02}:{seconds % 60:02}. "
                    "Cached and local files remain available.")


pause = RequestPause()


class RequestReport:
    def __init__(self, log=None):
        self.log = log
        self.private = False
        self.priority = len(CAUSES)
        self.reason = ""
        self.http = ""

    def __call__(self, line):
        if line.startswith(("ERROR:", "WARNING:", "ModuleNotFoundError:")) or ": No module named" in line:
            message = re.sub(r"https?://\S+", "", line.lower())
            code = re.search(r"\bhttp(?: error)?\s+([45]\d\d)\b", message)
            if code:
                self.http = code[1]
            for index, (markers, reason) in enumerate(CAUSES):
                if index >= self.priority:
                    break
                if any(marker in message for marker in markers):
                    self.priority, self.reason = index, reason
                    break
        elif self.log and not line.startswith("$ ") and not self.private:
            self.log(line)


def run(process, cmd, log, cwd):
    from .media.generation_job import GenerationCancelled
    from .media.pipeline import PipelineError

    action = ("Subtitles" if "--write-subs" in cmd or "--write-auto-subs" in cmd else
              "Analysis" if "--skip-download" in cmd else "Download")
    report = log if isinstance(log, RequestReport) else RequestReport(log)
    route = network.current()
    report.private = route.enabled
    if route.enabled:
        try:
            route.validate()
        except ValueError as exc:
            report.reason = str(exc)
            record(action, report.reason)
            raise PipelineError(report.reason) from None
    if waiting := pause.message():
        report.reason = waiting
        raise PipelineError(waiting)
    start = monotonic()
    try:
        process(cmd, report, cwd)
    except GenerationCancelled:
        record(action, "Cancelled")
        raise
    except Exception as exc:
        if isinstance(exc, OSError):
            report.reason = START_ERROR
        if report.reason in COOLDOWNS:
            pause.start(*COOLDOWNS[report.reason])
        launcher_type = "Python module" if "yt_dlp" in cmd else "standalone"
        details = [action, f"yt-dlp ({launcher_type})", route.label(), f"{monotonic() - start:.1f} s"]
        if "--js-runtimes" in cmd:
            runtime = str(cmd[cmd.index("--js-runtimes") + 1]).partition(":")[0]
            if runtime in MINIMUM:
                details.append(runtime)
        if report.http:
            details.append("HTTP " + report.http)
        exit_code = re.match(r"Command exited with code (-?\d+):", str(exc))
        if exit_code:
            details.append("exit " + exit_code[1])
        report.reason = (report.reason or UNKNOWN) + "  [" + " | ".join(details) + "]"
        record(action, report.reason)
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
