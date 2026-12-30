"""Create karaoke from a recording with an optional external backing track."""
from bisect import bisect_right
from dataclasses import dataclass, replace
import hashlib
import json
from pathlib import Path
import re
import shutil
import wave
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit
from typing import Callable

from karaoke_app.infrastructure import components, youtube_tools
from karaoke_app.core.config import AppConfig
from karaoke_app.infrastructure.transcript import read_project, project_data
from karaoke_app.core.helpers import build_lrc, ensure_dir, read_json, sanitize_name, transcript_to_lines, write_json
from .youtube_details import save_details
from .generation_job import checkpoint, clean_interrupted, staging as job_staging
from .pipeline import AUDIO_EXTS, LogFn, PipelineError, _run, generate_karaoke, get_app_dir, publish_project


def analyze_beats(audio: Path):
    python = components.audio_runtime(get_app_dir())
    if not python.is_file():
        raise PipelineError("Install the CPU runtime to analyze beats.")
    with TemporaryDirectory() as work:
        output = Path(work) / "beats.json"
        messages = []
        try:
            _run([python, Path(__file__).with_name("align_runner.py"), "--beats", audio, output], messages.append)
        except PipelineError as exc:
            raise PipelineError(messages[-1] if messages else "Beat analysis failed.") from exc
        data = read_json(output)
    if not data:
        raise PipelineError("No steady beat detected in this recording.")
    return data["bpm"], data["beats"]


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


SIGN_IN_MESSAGE = ("YouTube requires sign-in. Cached files remain available. "
                   "Use a local video or try refreshing later.")


def requires_sign_in(line):
    return "sign in" in line.lower() or "not a bot" in line.lower()


def _youtube_command(python: Path, *, analyze=False, thumbnail=True):
    launcher = youtube_tools.launcher(python)
    engine, path = youtube_tools.javascript()
    if components.config.PORTABLE:
        launcher.extend(["--no-cache-dir", "--ffmpeg-location", components.MEDIA.folder])
    if engine:
        launcher.extend(["--js-runtimes", f"{engine}:{path}"])
    cmd = [*launcher, "--ignore-config", "--no-playlist", "--no-progress",
           "--socket-timeout", "20", "--retries", "2",
           "--write-info-json", "-o", "infojson:source.%(ext)s",
           "-o", "download.%(ext)s"]
    if analyze:
        # Validate duration and live status in extract() so the UI can explain a rejection.
        cmd.append("--skip-download")
    else:
        cmd.extend(["--match-filter", "!is_live & duration <= 600"])
    if thumbnail:
        cmd.extend(["--write-thumbnail", "-o", "thumbnail:cover.%(ext)s"])
    if not components.config.PORTABLE and shutil.which("node"):
        cmd.extend(["--js-runtimes", "node"])
    return cmd


def _download(url: str, python: Path, temp: Path, log: LogFn, *, video: bool = False, height=1080) -> Path:
    kind = "video" if video else "audio"
    log(f"Downloading {kind} from YouTube...")
    limit = f"[height<={int(height)}]"
    selection = (f"bestvideo{limit}[ext=mp4]/bestvideo{limit}/best{limit}" if video else "bestaudio/best")
    cmd = [*_youtube_command(python), "-f", selection]
    blocked = False

    def report(line):
        nonlocal blocked
        if line.startswith("ERROR:") and requires_sign_in(line):
            blocked = True
            log(SIGN_IN_MESSAGE)
        else:
            log(line)

    try:
        _run([*cmd, "--", url], report, cwd=str(temp))
    except PipelineError as exc:
        if blocked:
            raise PipelineError(SIGN_IN_MESSAGE) from exc
        raise PipelineError(f"YouTube download failed for {url}. Check the link or choose a local file.") from exc
    files = list(temp.glob("download.*"))
    if len(files) != 1:
        raise PipelineError("No download. Choose a single video up to 10 minutes long.")
    source = files[0]
    if source.suffix in {".part", ".ytdl", ".tmp"} or not source.stat().st_size:
        raise PipelineError(f"Incomplete YouTube {kind} download.")
    return source


def _convert(source: Path, dest: Path, log: LogFn) -> None:
    _run([components.media_tool("ffmpeg"), "-nostdin", "-v", "error", "-i", source, "-vn", "-ac", "2",
          "-ar", "44100", "-c:a", "pcm_s16le", dest], log)


def _checksum(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            checkpoint()
            digest.update(chunk)
    return digest.hexdigest()


def _valid(path: Path, expected: str | None) -> bool:
    return bool(expected and path.is_file() and path.stat().st_size and _checksum(path) == expected)


def _cached_audio(url: str, python: Path, log: LogFn) -> Path:
    video_id = parse_qs(urlsplit(url).query)["v"][0]
    folder = ensure_dir(get_app_dir() / "downloads" / "youtube" / video_id)
    manifest = folder / "metadata.json"
    wav = folder / "audio.wav"
    try:
        meta = read_json(manifest)
    except (OSError, ValueError):
        meta = {}
    if not isinstance(meta, dict) or meta.get("video_id") != video_id:
        meta = {}
    if _valid(wav, meta.get("wav_sha256")):
        clean_interrupted(folder, log)
        log(f"YouTube cache hit: {video_id}")
        return wav

    # Stage on the cache volume. Publish the checksums last, after conversion succeeds.
    with job_staging(folder, ".pending-", log) as work:
        staging = Path(work)
        ext = meta.get("source_ext")
        source = None
        if isinstance(ext, str) and re.fullmatch(r"[a-zA-Z0-9]+", ext):
            candidate = folder / f"audio.{ext}"
            if _valid(candidate, meta.get("source_sha256")):
                log(f"Rebuilding WAV from cached audio: {video_id}")
                source = candidate
        if source is None:
            source = _download(url, python, staging, log)
        converted = staging / "audio.wav"
        _convert(source, converted, log)
        if not converted.is_file() or not converted.stat().st_size:
            raise PipelineError("Audio conversion returned an empty file.")
        ext = source.suffix[1:]
        meta = {"video_id": video_id, "url": url, "source_ext": ext,
                "source_sha256": _checksum(source), "wav_sha256": _checksum(converted)}
        write_json(staging / "metadata.json", meta)
        checkpoint()
        if source.parent == staging and ext.lower() != "wav":
            source.replace(folder / f"audio.{ext}")
        converted.replace(wav)
        (staging / "metadata.json").replace(manifest)
        save_details(staging, folder, log)
    log(f"Cached YouTube audio: {folder}")
    return wav


def prepare_audio(value: str, python: Path, dest: Path, log: LogFn) -> None:
    if "://" in value:
        cached = _cached_audio(youtube_url(value), python, log)
        checkpoint()
        shutil.copyfile(cached, dest)
    else:
        source = Path(value).resolve()
        if not source.is_file():
            raise PipelineError("Audio file not found.")
        _convert(source, dest, log)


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


def copy_maps(source: Path, target: Path) -> None:
    """Keep earlier mappings when an alternative is itself used as a reference."""
    while (source / "time_mapping.json").is_file():
        ensure_dir(target)
        for name in ("time_mapping.json", "alignment_report.json"):
            shutil.copyfile(source / name, target / name)
        source = source / "previous"
        target = target / "previous"


def remap(lines: list[dict], points: list[list[float]], duration: float, markers=()) -> None:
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
            for part in item.get("syllables", []):
                part["start"], part["end"] = convert(part["start"]), convert(part["end"])
    for marker in markers:
        marker["time"] = round(convert(marker["time"]), 3)


@dataclass(frozen=True)
class SongPair:
    original: str
    instrumental: str | None  # None selects Demucs. An empty external source is invalid.
    lyrics: Path | None
    language: str = "auto"
    synchronize: bool = True
    pasted_lyrics: str | None = None
    title: str = ""


def generate_pair(pair: SongPair, cfg: AppConfig, log: LogFn, progress: Callable[[int, str], None]) -> Path:
    for label, value in (("Original song", pair.original), ("Instrumental", pair.instrumental)):
        if value is None:
            continue
        if "://" in value:
            youtube_url(value)
        elif not Path(value).is_file():
            raise PipelineError(f"{label}: choose a file or paste a YouTube video URL.")
    lyrics = pair.pasted_lyrics
    if pair.lyrics is not None:
        if not pair.lyrics.is_file() or pair.lyrics.suffix.lower() != ".txt":
            raise PipelineError("Choose a UTF-8 lyrics file (.txt).")
        try:
            lyrics = pair.lyrics.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError as exc:
            raise PipelineError("Save the lyrics file as UTF-8 and try again.") from exc
    if lyrics is not None and not lyrics.strip():
        raise PipelineError("The lyrics file is empty.")
    if not re.fullmatch(r"auto|[a-z]{2,3}", pair.language):
        raise PipelineError("Choose Auto detect or enter a language code such as en or ru.")
    title = pair.title.strip() or (pair.lyrics.stem if pair.lyrics else "")
    if not title:
        title = (youtube_url(pair.original).split("v=")[-1] if "://" in pair.original
                 else Path(pair.original).stem)
    return generate_alternative(pair.original, pair.instrumental, replace(cfg, language=pair.language),
                                log, cfg.demucs_model, lyrics=lyrics, title=title,
                                synchronize=pair.synchronize, progress=progress)


def generate_alternative(reference: str, instrumental: str | None, cfg: AppConfig, log: LogFn, model: str,
                         *, lyrics: str | None = None, title: str = "", synchronize: bool = True,
                         progress: Callable[[int, str], None] | None = None) -> Path:
    def stage(percent: int, message: str) -> None:
        checkpoint()
        if progress:
            progress(percent, message)

    python = components.audio_runtime(get_app_dir())
    online = "://" in reference or "://" in (instrumental or "")
    needs_cpu = (instrumental is not None and synchronize) or (
        not components.config.PORTABLE and online and not youtube_tools.updated())
    if (needs_cpu and not python.is_file()) or not components.has_tool("ffmpeg"):
        raise PipelineError("Install the CPU runtime and add FFmpeg to PATH.")
    # A named job stages its own source so transcription cannot pick up an unrelated sidecar.
    ref = None if title else Path(reference).resolve()
    if ref is not None and not ref.is_file():
        raise PipelineError("Select the original song or karaoke.words.json.")
    root = ensure_dir(cfg.output_dir).resolve()
    with job_staging(root, ".alternative-", log) as work:
        temp = Path(work)
        project = temp / "project"
        if ref is None:
            stage(5, "Preparing original song")
            source_dir = ensure_dir(temp / "original")
            name = sanitize_name(title).strip(". ") or "Song"
            if "://" not in reference and Path(reference).suffix.lower() in AUDIO_EXTS:
                ref = source_dir / (name + Path(reference).suffix)
                shutil.copyfile(reference, ref)
            else:
                ref = source_dir / (name + ".wav")
                prepare_audio(reference, python, ref, log)
            if lyrics is not None:
                ref.with_suffix(".txt").write_text(lyrics, encoding="utf-8")
        if instrumental is not None:
            stage(20, "Preparing instrumental")
            audio = ensure_dir(project / "stems") / "instrumental.wav"
            prepare_audio(instrumental, python, audio, log)
        elif ref.suffix.lower() == ".json":
            raise PipelineError("Select an original recording to remove vocals.")
        if ref.suffix.lower() != ".json":
            stage(35, "Separating vocals and finding word timings")
            log("Generating reference timings from the original song...")
            original = generate_karaoke(ref, replace(cfg, output_dir=str(temp / "reference")), log, model,
                                        explicit_language=lyrics is not None,
                                        on_transcribe=lambda: stage(60, "Matching lyrics to the vocals"))
            ref = original / "transcript/karaoke.words.json"
        data = read_project(ref)
        if not data.get("lines"):
            raise PipelineError("Select a karaoke.words.json file containing timed lyrics.")
        original = ref.parent.parent
        if "://" in reference:
            data["reference_id"] = parse_qs(urlsplit(youtube_url(reference)).query)["v"][0]
        if instrumental is None:
            # Keep both Demucs stems and the original timings. No second performance to align.
            stage(95, "Saving lyrics and separated audio")
            write_json(ref, data)
            result = publish_project(original, root, original.name)
            log(f"Ready: {result}")
            return result
        transcript = ensure_dir(project / "transcript")
        if synchronize:
            stage(75, "Synchronizing instrumental tracks")
            alignment = ensure_dir(project / "alignment")
            backing = reference_audio(original, data)
            _run([python, Path(__file__).with_name("align_runner.py"), backing, audio, alignment], log)
            points = json.loads((alignment / "time_mapping.json").read_text(encoding="utf-8"))
            report = read_json(alignment / "alignment_report.json")
            remap(data["lines"], points, report["instrumental_seconds"], data.get("markers", ()))
        if data.get("markers"):
            with wave.open(str(audio), "rb") as track:
                duration = track.getnframes() / track.getframerate()
            # A shorter intro can collapse several markers onto the same millisecond.
            kept = {m["time"]: m for m in data["markers"] if 0 <= m["time"] < duration}
            if len(kept) != len(data["markers"]):
                log("Skipped duplicate or out-of-range section markers on the new backing track.")
            data["markers"] = list(kept.values())
        stage(95, "Saving lyrics and audio")
        alignment = project / "alignment"
        copy_maps(original / "alignment", alignment / "previous" if synchronize else alignment)
        data["audio"] = {"instrumental": audio.relative_to(project).as_posix()}
        vocals = next((original / "stems").rglob("vocals.wav"), None)
        if vocals:
            shutil.copyfile(vocals, project / "stems/vocals.wav")
            data["audio"]["vocals"] = "stems/vocals.wav"
        data.pop("instrumental_id", None)
        if "://" in instrumental:
            data["instrumental_id"] = parse_qs(urlsplit(youtube_url(instrumental)).query)["v"][0]
        write_json(transcript / "karaoke.words.json", project_data(data))
        lines = transcript_to_lines({"segments": data["lines"]})
        (transcript / "karaoke.lrc").write_text(build_lrc(lines), encoding="utf-8")
        name = original.name + " - Instrumental"
        result = publish_project(project, root, name)
    log(f"Ready: {result}. Check the timing against the new performance.")
    return result
