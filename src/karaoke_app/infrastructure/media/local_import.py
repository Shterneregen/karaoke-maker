"""Publish a complete local recording only after every selected track succeeds."""
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from uuid import uuid4

from karaoke_app.core import config
from karaoke_app.core.helpers import write_json
from . import instrumental, video
from .generation_job import checkpoint


def import_text(source, folder):
    if source.stat().st_size > 8_000_000:
        raise ValueError("Choose subtitles smaller than 8 MB.")
    text = source.read_text(encoding="utf-8-sig").strip()
    if not text or "\x00" in text:
        raise ValueError("Choose a non-empty UTF-8 subtitle file.")
    ext = source.suffix.lower()
    if ext == ".srt":
        lines = []
        for block in re.split(r"\n[ \t]*\n+", text):
            cue = block.strip().splitlines()
            if cue and cue[0].strip().isdigit():
                cue.pop(0)
            stamp = r"\d{2,}:[0-5]\d:[0-5]\d,\d{3}"
            if len(cue) < 2 or not re.fullmatch(fr"{stamp}\s+-->\s+{stamp}.*", cue[0]):
                raise ValueError("Invalid SRT cue. Check the timestamps and text.")
            lines.extend(cue[1:])
        (folder / "captions.local.und.srt").write_text(text + "\n", encoding="utf-8")
        text = "\n".join(lines)
    elif ext != ".txt":
        raise ValueError("Choose UTF-8 TXT or SRT subtitles.")
    (folder / "captions.local.und.txt").write_text(text + "\n", encoding="utf-8")
    write_json(folder / "captions.local.und.json", {"video_id": folder.name})


def dropped_files(paths):
    tracks = {"audio": "", "video": "", "subtitles": ""}
    for path in map(Path, paths):
        ext = path.suffix.lower()
        if ext in {".mp3", ".wav", ".m4a", ".flac", ".aac", ".ogg", ".opus"}:
            kind = "audio"
        elif ext in {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}:
            kind = "video"
        elif ext in {".srt", ".txt"}:
            kind = "subtitles"
        else:
            raise ValueError("Drop an audio file, a video or UTF-8 TXT or SRT subtitles.")
        if tracks[kind]:
            raise ValueError(f"Drop only one {kind} file per recording.")
        tracks[kind] = str(path)
    return tracks


def publish_tracks(staged, target):
    paths = sorted(staged.iterdir(), key=lambda p: p.suffix == ".json")
    names = {path.name for path in paths}
    if "captions.local.und.txt" in names:
        names.add("captions.local.und.srt")
    if any((target / name).exists() or (target / name).is_symlink() for name in names):
        raise ValueError("Track already exists. Remove it in Library before attaching a replacement.")
    published = []
    try:
        for path in paths:
            published.append(path.rename(target / path.name))
    except OSError:
        for path in reversed(published):
            path.unlink(missing_ok=True)
        raise


def create(title, audio, clip, subtitles, extract_audio, progress, *, target=None, url=""):
    if not any((audio, clip, subtitles)):
        raise ValueError("Select audio, video or subtitles.")
    paths = []
    for value in (audio, clip, subtitles):
        path = Path(value).resolve(strict=True) if value else None
        if path and not path.is_file():
            raise ValueError("Choose local files.")
        paths.append(path)
    audio, clip, subtitles = paths
    title = title.strip() or (audio or clip or subtitles).stem
    root = config.APP_DIR / "downloads" / ("youtube" if target else "local")
    if root.resolve() != root.absolute():
        raise ValueError("Invalid local library folder.")
    root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=root) as temp:
        folder = Path(temp) / (target.name if target else uuid4().hex)
        folder.mkdir()
        duration = 0
        if subtitles:
            import_text(subtitles, folder)
        if clip:
            progress("Preparing silent video...")
            video.import_clip(clip, folder, url)
            duration = video._probe(folder / "video.mp4", "v:0")
            if extract_audio and not audio:
                audio = clip
        if audio:
            progress("Preparing audio...")
            duration = video._probe(audio, "a:0")
            if not 0 < duration <= 600:
                raise ValueError("Choose an audio track up to 10 minutes long.")
            wav = folder / "audio.wav"
            instrumental._convert(audio, wav, lambda _: None)
            write_json(folder / "metadata.json", {"video_id": folder.name, "wav_sha256": instrumental._checksum(wav)})
        if target:
            checkpoint()
            if target.parent != root or target.resolve(strict=True) != target.absolute():
                raise ValueError("Invalid recording folder.")
            publish_tracks(folder, target)
            return f"Attached local files to {title}."
        write_json(folder / "info.json", dict(video_id=folder.name, title=title[:500], channel="Local files",
                                               duration=round(duration), origin="local"))
        checkpoint()
        folder.rename(root / folder.name)
    return f"Imported {title}."
