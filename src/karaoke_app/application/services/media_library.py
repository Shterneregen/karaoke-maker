"""Browse cached recordings offline and explicitly fetch YouTube metadata or media."""
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from karaoke_app.core import config
from karaoke_app.infrastructure import components, storage
from karaoke_app.infrastructure.media import instrumental, video, youtube_details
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
                   if path.name in ("metadata.json", "video.json")) / 1e9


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
    with TemporaryDirectory() as temp:
        cmd = [*instrumental._youtube_command(runtime()), "--skip-download", "--", url]
        try:
            instrumental._run(cmd, lambda _: None, cwd=temp)
            checkpoint()
            return youtube_details.extract(Path(temp), url.split("v=")[1])
        except (OSError, instrumental.PipelineError) as exc:
            checkpoint()
            raise ValueError("Could not read YouTube details. Check the link, connection and 10-minute limit.") from exc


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


def download(info, cover, audio, height, progress):
    url = instrumental.youtube_url("https://www.youtube.com/watch?v=" + info["video_id"])
    if not audio and not height:
        raise ValueError("Select audio or video.")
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
    store(folder, info, cover)
    return "Ready in Media Library. Existing valid files were reused."
