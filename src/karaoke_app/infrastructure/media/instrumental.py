"""Create a separate karaoke project using an alternative backing track."""
from bisect import bisect_right
from dataclasses import replace
import json
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

from karaoke_app.core.config import AppConfig
from karaoke_app.core.helpers import build_lrc, ensure_dir, read_json, transcript_to_lines, write_json
from .pipeline import LogFn, PipelineError, _run, generate_karaoke, get_app_dir, publish_project


def youtube_url(value: str) -> str:
    url = urlsplit(value)
    video = ""
    if url.hostname == "youtu.be":
        video = url.path.strip("/")
    elif url.hostname in {"youtube.com", "www.youtube.com", "music.youtube.com", "m.youtube.com"}:
        if url.path == "/watch":
            video = parse_qs(url.query).get("v", [""])[0]
        elif url.path.startswith(("/shorts/", "/embed/")):
            video = url.path.split("/")[2]
    if url.scheme not in {"http", "https"} or not re.fullmatch(r"[a-zA-Z0-9_-]{11}", video):
        raise PipelineError("Enter a YouTube video URL or choose a local audio file.")
    return "https://www.youtube.com/watch?v=" + video


def prepare_audio(value: str, python: Path, dest: Path, temp: Path, log: LogFn) -> None:
    if "://" in value:
        url = youtube_url(value)
        log("Downloading the instrumental from YouTube...")
        cmd = [python, "-m", "yt_dlp", "--ignore-config", "--no-playlist", "--no-progress",
               "--socket-timeout", "20", "--retries", "2", "--match-filter", "!is_live & duration <= 600",
               "-f", "bestaudio/best", "-o", "download.%(ext)s"]
        if shutil.which("node"):
            cmd.extend(["--js-runtimes", "node"])
        _run([*cmd, "--", url], log, cwd=str(temp))
        files = list(temp.glob("download.*"))
        if len(files) != 1:
            raise PipelineError("No audio downloaded. Choose a single video up to 10 minutes long.")
        source = files[0]
    else:
        source = Path(value).resolve()
        if not source.is_file():
            raise PipelineError("Instrumental file not found.")
    _run(["ffmpeg", "-nostdin", "-v", "error", "-i", source, "-vn", "-ac", "2",
          "-ar", "44100", "-c:a", "pcm_s16le", dest], log)


def reference_audio(project: Path, data: dict) -> Path:
    stored = Path(data.get("audio", {}).get("instrumental") or "")
    if not stored.is_absolute() and (project / stored).is_file():
        return project / stored
    for name in ("no_vocals.wav", "instrumental.wav"):
        local = next((project / "stems").rglob(name), None)
        if local:
            return local
    if stored.is_absolute() and stored.is_file():
        return stored
    raise PipelineError("The reference project has no instrumental track.")


def remap(lines: list[dict], points: list[list[float]], duration: float) -> None:
    source, target = zip(*points)

    def convert(t):
        i = bisect_right(source, t)
        if i == 0 or i == len(source):
            edge = 0 if i == 0 else -1
            result = target[edge] + t - source[edge]
        else:
            fraction = (t - source[i - 1]) / (source[i] - source[i - 1])
            result = target[i - 1] + fraction * (target[i] - target[i - 1])
        return max(0., min(duration, result))

    for line in lines:
        for item in [line, *line.get("words", [])]:
            item["start"], item["end"] = convert(item["start"]), convert(item["end"])
            if item["start"] >= item["end"]:
                raise PipelineError("A lyric falls outside the new recording. Check both versions.")


def generate_alternative(reference: str, instrumental: str, cfg: AppConfig, log: LogFn, model: str) -> Path:
    python = get_app_dir() / "runtimes/cpu/Scripts/python.exe"
    if not python.is_file() or not shutil.which("ffmpeg"):
        raise PipelineError("Install the CPU runtime and add FFmpeg to PATH.")
    ref = Path(reference).resolve()
    if not ref.is_file():
        raise PipelineError("Select the original song or karaoke.words.json.")
    root = ensure_dir(cfg.output_dir).resolve()
    with TemporaryDirectory(dir=root, prefix=".alternative-") as work:
        temp = Path(work)
        project = temp / "project"
        audio = ensure_dir(project / "stems") / "instrumental.wav"
        transcript = ensure_dir(project / "transcript")
        alignment = ensure_dir(project / "alignment")
        prepare_audio(instrumental, python, audio, temp, log)
        if ref.suffix.lower() != ".json":
            log("Generating reference timings from the original song...")
            original = generate_karaoke(ref, replace(cfg, output_dir=str(temp / "reference")), log, model)
            ref = original / "transcript/karaoke.words.json"
        data = read_json(ref)
        if not data.get("lines"):
            raise PipelineError("Select a karaoke.words.json file containing timed lyrics.")
        original = ref.parent.parent
        backing = reference_audio(original, data)
        _run([python, Path(__file__).with_name("align_runner.py"), backing, audio, alignment], log)
        points = json.loads((alignment / "time_mapping.json").read_text(encoding="utf-8"))
        report = read_json(alignment / "alignment_report.json")
        remap(data["lines"], points, report["instrumental_seconds"])
        data["audio"] = {"instrumental": audio.relative_to(project).as_posix()}
        write_json(transcript / "karaoke.words.json", data)
        lines = transcript_to_lines({"segments": data["lines"]})
        (transcript / "karaoke.lrc").write_text(build_lrc(lines), encoding="utf-8")
        name = original.name + " - Instrumental"
        result = publish_project(project, root, name)
    log(f"Ready: {result}. Check the timing against the new performance.")
    return result
