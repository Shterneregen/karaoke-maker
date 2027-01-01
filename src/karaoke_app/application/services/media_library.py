"""Browse cached recordings offline and explicitly fetch YouTube metadata or media."""
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from karaoke_app.core import config
from karaoke_app.infrastructure import components, storage, youtube_tools
from karaoke_app.infrastructure.media import captions, instrumental, video, youtube_details, local_import
from karaoke_app.infrastructure.media.generation_job import checkpoint


@dataclass
class Recording:
    folder: Path
    info: dict
    cover: bytes
    entries: list

    @property
    def url(self):
        if self.folder.parent.name == "local":
            return ""
        return "https://www.youtube.com/watch?v=" + self.folder.name

    @property
    def timestamp(self):
        return max(modified for entry in self.entries for path, _, modified, _ in entry.files
                   if path.suffix == ".json" and (path.name != "info.json" or entry.kind == "Metadata")) / 1e9


def inventory(video_id=None):
    records = {}
    for entry in storage.library_entries():
        folder = entry.folder
        if video_id and folder.name != video_id:
            continue
        if folder not in records:
            image = folder / "thumbnail.img"
            cover = b""
            try:
                if not storage.linked(image) and image.stat().st_size <= 2000000:
                    cover = image.read_bytes()
            except OSError:
                pass
            records[folder] = Recording(folder, storage.youtube_info(folder), cover, [])
        records[folder].entries.append(entry)
    return sorted(records.values(), key=lambda item: item.timestamp, reverse=True)


def runtime():
    python = components.runtime(config.APP_DIR, "cpu")
    if not config.PORTABLE and not python.is_file() and not youtube_tools.updated():
        raise ValueError("Install the CPU runtime with yt-dlp first.")
    return python


def recording_url(value):
    try:
        return instrumental.youtube_url(value.strip())
    except (ValueError, instrumental.PipelineError) as exc:
        raise ValueError("Enter a valid YouTube video URL.") from exc


def cached_record(value):
    video_id = recording_url(value).split("v=")[1]
    return next(iter(inventory(video_id)), None)


def available(record):
    result = []
    for entry in record.entries if record else ():
        names = {path.name for path, size, *_ in entry.files if size}
        if entry.kind == "Audio":
            ready = "audio.wav" in names
        elif entry.kind == "Video":
            ready = "video.mp4" in names
        elif entry.kind == "Subtitles (local, und)":
            ready = "captions.local.und.txt" in names
        else:
            ready = all(any(name.endswith(ext) for name in names) for ext in (".txt", ".srt"))
        if ready:
            result.append(entry.kind)
    return result


class LookupFailed(ValueError):
    pass


def analyze(value, *, force=False):
    url = recording_url(value)
    if not force:
        record = cached_record(url)
        if record and record.info:
            return record.info, record.cover
    python = runtime()
    video_id = url.split("v=")[1]
    for thumbnail in (True, False):
        checkpoint()
        with TemporaryDirectory() as temp:
            cmd = instrumental._youtube_command(python, analyze=True, thumbnail=thumbnail)
            report = youtube_tools.RequestReport()
            try:
                instrumental._run([*cmd, "--", url], report, cwd=temp)
            except instrumental.PipelineError:
                # A failed thumbnail request can still leave usable metadata.
                checkpoint()
            except OSError as exc:
                raise ValueError(youtube_tools.START_ERROR) from exc
            checkpoint()
            work = Path(temp)
            if (work / "source.info.json").is_file():
                return youtube_details.extract(work, video_id)
            if report.reason:
                raise LookupFailed(report.reason)
    raise LookupFailed(youtube_tools.UNKNOWN)


def store(folder, info, cover):
    if (folder != config.APP_DIR / "downloads/youtube" / info["video_id"]
            or folder.resolve() != folder.absolute() or not folder.is_dir()):
        raise ValueError("Cache location changed. Refresh the library.")
    with TemporaryDirectory(dir=folder) as temp:
        youtube_details.publish(Path(temp), folder, info, cover)


def refresh_one(url):
    url = recording_url(url)
    if waiting := youtube_tools.pause.message():
        raise LookupFailed(waiting)
    record = cached_record(url)
    try:
        info, cover = analyze(url, force=True)
    except LookupFailed as exc:
        if record and record.info:
            raise
        checkpoint()
        video_id = url.split("v=")[1]
        try:
            info, cover = youtube_details.oembed(url, video_id)
        except (OSError, ValueError):
            raise exc from None
        checkpoint()
        folder = config.APP_DIR / "downloads/youtube" / video_id
        if folder.resolve() != folder.absolute():
            raise ValueError("Invalid cache folder.")
        folder.mkdir(parents=True, exist_ok=True)
        store(folder, info, cover)
        return dict(info, lookup_error=str(exc)), cover
    if record:
        if any(entry.kind == "Metadata" for entry in record.entries):
            info = dict(info, metadata_only=True)
        cover = cover or record.cover
        store(record.folder, info, cover)
    return info, cover


def refresh(records, progress):
    failed = []
    for index, record in enumerate(records, 1):
        checkpoint()
        if waiting := youtube_tools.pause.message():
            return f"Updated {index - 1 - len(failed)} of {len(records)} recordings. {waiting}"
        progress(f"Updating metadata {index} of {len(records)}")
        try:
            refresh_one(record.url)
        except (OSError, ValueError, RuntimeError) as exc:
            failed.append(f"{record.folder.name} ({exc})")
    result = f"Updated {len(records) - len(failed)} of {len(records)} recordings."
    return result + (f" Failed: {failed[0]}" if failed else "")


def preview(info, track):
    return captions.fetch(runtime(), info, track)


def attach(url, audio, clip, subtitles, extract_audio, progress):
    record = cached_record(url)
    if not record or record.folder != config.APP_DIR / "downloads/youtube" / record.folder.name:
        raise ValueError("Select an existing YouTube recording in Library.")
    return local_import.create(record.info.get("title", record.folder.name), audio, clip, subtitles,
                               extract_audio, progress, target=record.folder, url=record.url)


def import_video(url, filename):
    record = cached_record(url)
    if not record or record.folder.resolve() != config.APP_DIR.resolve() / "downloads/youtube" / record.folder.name:
        raise ValueError("Select an existing library recording.")
    source = Path(filename).resolve(strict=True)
    if not source.is_file():
        raise ValueError("Select a local video file.")
    video.import_clip(source, record.folder, record.url)
    return "Silent video imported. The original file is unchanged."


def cached_captions(entry):
    if not entry.kind.startswith("Subtitles") or entry not in storage.library_entries():
        raise ValueError("Refresh the library and select a subtitle track.")
    files = {path.suffix: path for path, size, *_ in entry.files if size <= 8000000}
    if ".txt" in files and ".srt" not in files and entry.kind == "Subtitles (local, und)":
        return files[".txt"].read_text(encoding="utf-8"), None
    if not {".txt", ".srt"} <= files.keys():
        raise ValueError("Missing or oversized subtitles. Download the track again.")
    return files[".txt"].read_text(encoding="utf-8"), files[".srt"].read_text(encoding="utf-8")


def download(info, cover, audio, height, progress, track=None, previewed=None):
    url = instrumental.youtube_url("https://www.youtube.com/watch?v=" + info["video_id"])
    if not audio and not height and not track:
        raise ValueError("Select audio, video or subtitles.")
    folder = config.APP_DIR / "downloads/youtube" / info["video_id"]
    if folder.resolve() != folder.absolute():
        raise ValueError("Invalid cache folder.")
    if audio:
        progress("Preparing audio...")
        instrumental._cached_audio(url, runtime(), lambda _: None)
    if height:
        checkpoint()
        progress("Preparing video...")
        video.cached_video(url, lambda _: None, height=height)
    if track:
        checkpoint()
        progress("Preparing subtitles...")
        if previewed and previewed[:2] == (info["video_id"], track):
            result = previewed[2]
        else:
            result = preview(info, track)
        folder.mkdir(parents=True, exist_ok=True)
        captions.save(folder, track, result)
    store(folder, info, cover)
    return "Ready in Media Library. Existing valid files were reused."
