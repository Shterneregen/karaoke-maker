"""Retain only public display fields, never signed stream URLs or request headers."""
from pathlib import Path
import re

from karaoke_app.core.helpers import read_json, write_json


def extract(work: Path, video_id: str):
    data = read_json(work / "source.info.json")
    if not isinstance(data, dict) or data.get("id") != video_id or not data.get("title"):
        raise ValueError("No matching YouTube metadata.")
    duration = float(data.get("duration") or 0)
    if data.get("is_live") or data.get("live_status") in ("is_live", "is_upcoming"):
        raise ValueError("Live streams and upcoming videos are not supported.")
    if duration > 600:
        raise ValueError("This video exceeds the 10-minute limit.")
    if not duration > 0:
        raise ValueError("YouTube did not report a valid recording duration.")
    heights = {f["height"] for f in data.get("formats", [])
               if isinstance(f.get("height"), int) and 0 < f["height"] <= 1080 and f.get("vcodec") != "none"}
    info = dict(video_id=video_id, title=str(data["title"])[:500],
                channel=str(data.get("channel") or data.get("uploader") or "")[:250],
                duration=round(duration), heights=sorted(heights, reverse=True))
    for key in ("subtitles", "automatic_captions"):
        info[key] = sorted(code for code, formats in (data.get(key) or {}).items()
                           if re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,39}", code)
                           and code != "live_chat" and (not formats or any(f.get("ext") == "json3" for f in formats)))
    sizes = {}
    for fmt in data.get("formats", []):
        size = fmt.get("filesize") or fmt.get("filesize_approx")
        if not isinstance(size, (int, float)) or size <= 0:
            continue
        if fmt.get("vcodec") == "none" and fmt.get("acodec") != "none":
            sizes["audio"] = int(size)
        elif fmt.get("height") in heights and fmt.get("vcodec") != "none":
            sizes[str(fmt["height"])] = int(size)
    info["sizes"] = sizes
    for image in work.glob("cover.*"):
        if image.suffix.lower() in (".webp", ".png", ".jpg", ".jpeg"):
            try:
                if 0 < image.stat().st_size <= 2000000:
                    return info, image.read_bytes()
            except OSError:
                continue
    return info, b""


def publish(work, folder, info, cover):
    write_json(work / "info.json", info)
    if cover:
        image = work / "thumbnail.img"
        image.write_bytes(cover)
        image.replace(folder / image.name)
    (work / "info.json").replace(folder / "info.json")


def save_details(work, folder, log):
    try:
        publish(work, folder, *extract(work, folder.name))
    except (OSError, ValueError, TypeError, AttributeError):
        log("Media saved without new metadata. Use Update metadata in Media Library.")
