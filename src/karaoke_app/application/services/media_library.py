"""Browse cached recordings offline and explicitly fetch YouTube metadata or media."""
from dataclasses import dataclass
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from karaoke_app.core import config
from karaoke_app.infrastructure import components, storage
from karaoke_app.infrastructure.media import captions, instrumental, video, youtube_details
from karaoke_app.infrastructure.media.generation_job import checkpoint


@dataclass
class Recording:
    folder: Path
    info: dict
    cover: bytes
    entries: list

    @property
    def url(self):
        return "https://www.youtube.com/watch?v=" + self.folder.name

    @property
    def timestamp(self):
        return max(modified for entry in self.entries for path, _, modified, _ in entry.files
                   if path.suffix == ".json" and path.name != "info.json") / 1e9


def inventory():
    records = {}
    for entry in storage.youtube_entries():
        folder = entry.folder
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
    if not config.PORTABLE and not python.is_file():
        raise ValueError("Install the CPU runtime with yt-dlp first.")
    return python


def recording_url(value):
    try:
        return instrumental.youtube_url(value.strip())
    except (ValueError, instrumental.PipelineError) as exc:
        raise ValueError("Enter a valid YouTube video URL.") from exc


def analyze(value):
    url = recording_url(value)
    python = runtime()
    video_id = url.split("v=")[1]
    error = "yt-dlp returned no video details."
    for thumbnail in (True, False):
        checkpoint()
        with TemporaryDirectory() as temp:
            cmd = instrumental._youtube_command(python, analyze=True, thumbnail=thumbnail)

            def capture(line):
                nonlocal error
                if line.startswith("ERROR:"):
                    # Signed media links and request parameters must stay out of the UI.
                    error = re.sub(r"https?://\S+", "[URL]", line[6:].strip())[:300]

            try:
                instrumental._run([*cmd, "--", url], capture, cwd=temp)
            except instrumental.PipelineError:
                # A failed thumbnail request can still leave usable metadata.
                checkpoint()
            except OSError as exc:
                raise ValueError(f"Could not start yt-dlp. {exc}") from exc
            checkpoint()
            work = Path(temp)
            if (work / "source.info.json").is_file():
                return youtube_details.extract(work, video_id)
            if any(reason in error.lower() for reason in ("private video", "sign in", "video unavailable")):
                break
    raise ValueError(f"Could not analyze video. {error}")


def store(folder, info, cover):
    if (folder != config.APP_DIR / "downloads/youtube" / info["video_id"]
            or folder.resolve() != folder.absolute() or not folder.is_dir()):
        raise ValueError("Cache location changed. Refresh the library.")
    with TemporaryDirectory(dir=folder) as temp:
        youtube_details.publish(Path(temp), folder, info, cover)


def refresh(records, progress):
    failed = []
    for index, record in enumerate(records, 1):
        checkpoint()
        progress(f"Updating metadata {index} of {len(records)}")
        try:
            store(record.folder, *analyze(record.url))
        except (OSError, ValueError, RuntimeError) as exc:
            failed.append(f"{record.folder.name} ({exc})")
    result = f"Updated {len(records) - len(failed)} of {len(records)} recordings."
    return result + (f" Failed: {failed[0]}" if failed else "")


def preview(info, track):
    return captions.fetch(runtime(), info, track)


def cached_captions(entry):
    if not entry.kind.startswith("Subtitles") or entry not in storage.youtube_entries():
        raise ValueError("Refresh the library and select a subtitle track.")
    files = {path.suffix: path for path, size, *_ in entry.files if size <= 8000000}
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
