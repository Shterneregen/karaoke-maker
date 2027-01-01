"""Convert YouTube JSON3 events to plain text and SubRip."""
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from .. import youtube_tools
from . import instrumental
from .generation_job import checkpoint


def timestamp(ms):
    seconds, fraction = divmod(ms, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02},{fraction:03}"


def convert(data):
    cues = []
    for event in data.get("events", []):
        start = event.get("tStartMs")
        if not isinstance(start, int) or start < 0:
            continue
        raw = "".join(part.get("utf8", "") for part in event.get("segs") or [])
        text = "\n".join(line.strip() for line in raw.splitlines() if line.strip())
        length = event.get("dDurationMs") or 0
        if text and isinstance(length, int):
            cues.append((start, length, text))
    if not cues:
        raise ValueError("No readable subtitle cues were returned.")
    cues.sort(key=lambda cue: cue[0])
    blocks = []
    for i, (start, length, text) in enumerate(cues):
        following = cues[i + 1][0] if i + 1 < len(cues) else start + 2000
        end = start + length if length > 0 else max(start + 1, following)
        if i + 1 < len(cues) and following > start:
            end = min(end, following)
        blocks.append(f"{i + 1}\n{timestamp(start)} --> {timestamp(end)}\n{text}\n")
    return "".join(text + "\n" for _, _, text in cues), "\n".join(blocks)


def fetch(python, info, track):
    source, language = track
    keys = {"manual": "subtitles", "automatic": "automatic_captions"}
    if (source not in keys or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,39}", language)
            or language not in info.get(keys[source], [])):
        raise ValueError("Analyze the video and choose an available subtitle track.")
    url = instrumental.youtube_url("https://www.youtube.com/watch?v=" + info["video_id"])
    cmd = instrumental._youtube_command(python, analyze=True, thumbnail=False)
    cmd.extend(["--no-write-info-json", "--write-subs" if source == "manual" else "--write-auto-subs",
                "--sub-langs", language, "--sub-format", "json3", "--", url])
    with TemporaryDirectory() as temp:
        try:
            report = youtube_tools.RequestReport()
            instrumental._run(cmd, report, cwd=temp)
            checkpoint()
            path = Path(temp) / f"download.{language}.json3"
            if path.stat().st_size > 8_000_000:
                raise ValueError("Subtitle file is too large.")
            data = json.loads(path.read_bytes())
        except (instrumental.PipelineError, OSError, json.JSONDecodeError) as exc:
            checkpoint()
            if report.reason:
                raise ValueError(report.reason) from exc
            raise ValueError(f"Could not fetch {source} subtitles ({language}). Try another track or retry later.") from exc
        return convert(data)


def save(folder, track, result):
    if track[0] not in ("manual", "automatic") or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,39}", track[1]):
        raise ValueError("Invalid subtitle track.")
    stem = f"captions.{track[0]}.{track[1]}"
    with TemporaryDirectory(dir=folder) as temp:
        work = Path(temp)
        for ext, value in (("txt", result[0]), ("srt", result[1]), ("json", json.dumps({"video_id": folder.name}))):
            (work / f"{stem}.{ext}").write_text(value, encoding="utf-8")
        checkpoint()
        for ext in ("txt", "srt", "json"):
            path = work / f"{stem}.{ext}"
            path.replace(folder / path.name)
