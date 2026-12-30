"""Export an instrumental and timed lyrics without mixing in the video's audio."""
from bisect import bisect_right
from dataclasses import asdict, dataclass, replace
import json
import math
from pathlib import Path
import re
import shutil
import statistics
import subprocess
from tempfile import TemporaryDirectory

from karaoke_app.infrastructure import components
from karaoke_app.infrastructure.transcript import read_project
from karaoke_app.core.helpers import ensure_dir, read_json, write_json
from karaoke_app.core.subtitles import Appearance, color, make_ass
from .youtube_details import save_details
from .generation_job import checkpoint
from .instrumental import _checksum, _download, _valid, reference_audio, youtube_url
from .pipeline import PipelineError, _run, get_app_dir


@dataclass(frozen=True)
class VideoOptions:
    source: str = "Gradient"
    location: str = ""
    background: str = "#10162E"
    darken: int = 35
    synchronize: bool = False
    height: int = 1080
    fps: int = 30
    encoder: str = "Auto"
    quality: str = "High"
    appearance: Appearance = Appearance()
    custom_audio: str = ""


def project_links(path: Path) -> dict:
    data = read_json(path)
    report = path.parent.parent / "alignment/alignment_report.json"
    info = read_json(report) if report.is_file() else {}
    links = {}
    for label, key in (("Original YouTube", "reference_id"), ("Instrumental YouTube", "instrumental_id")):
        video = data.get(key) or info.get(key)
        if isinstance(video, str) and re.fullmatch(r"[\w-]{11}", video, re.ASCII):
            links[label] = "https://www.youtube.com/watch?v=" + video
    return links


def _probe(path: Path, stream: str) -> float:
    if not path.is_file():
        raise ValueError(f"File not found: {path}")
    result = subprocess.run([components.media_tool("ffprobe"), "-v", "error", "-select_streams", stream,
                             "-show_entries", "stream=index:format=duration", "-of", "json", str(path)],
                            capture_output=True, timeout=30)
    data = json.loads(result.stdout or b"{}")
    if result.returncode or not data.get("streams"):
        raise ValueError(f"Cannot read the requested media stream in {path.name}.")
    return float(data.get("format", {}).get("duration", 0))


def import_clip(source, folder, url):
    clip = folder / "video.mp4"
    manifest = folder / "video.json"
    if clip.exists() or manifest.exists():
        raise ValueError("Remove the existing video in Library before importing another clip.")
    duration = _probe(source, "V:0")
    if not 0 < duration <= 600:
        raise ValueError("Choose a video up to 10 minutes long.")
    with TemporaryDirectory(dir=folder) as temp:
        work = Path(temp)
        converted = work / clip.name
        _run([components.media_tool("ffmpeg"), "-nostdin", "-v", "error", "-i", source,
              "-map", "0:V:0", "-an", "-map_metadata", "-1", "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2",
              "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
              converted], lambda _: None)
        if not _probe(converted, "v:0") > 0:
            raise ValueError("Could not verify the imported video.")
        write_json(work / manifest.name, {"video_id": folder.name, "url": url, "origin": "local",
                                          "sha256": _checksum(converted)})
        checkpoint()
        converted.rename(clip)
        try:
            (work / manifest.name).rename(manifest)
        except OSError:
            clip.unlink()
            raise


def cached_video(value: str, log, *, height=1080) -> Path:
    url = youtube_url(value)
    video_id = url.split("v=")[1]
    root = get_app_dir()
    folder = ensure_dir(root / "downloads/youtube" / video_id)
    clip = folder / "video.mp4"
    manifest = folder / "video.json"
    try:
        info = read_json(manifest)
    except (OSError, ValueError):
        info = {}
    if isinstance(info, dict) and info.get("video_id") == video_id and _valid(clip, info.get("sha256")):
        log(f"Using cached video: {video_id}")
        return clip
    python = components.runtime(root, "cpu")
    from .. import youtube_tools
    if not components.config.PORTABLE and not python.is_file() and not youtube_tools.updated():
        raise PipelineError("Install the CPU runtime with yt-dlp or select a local clip.")
    with TemporaryDirectory(dir=folder) as temp:
        work = Path(temp)
        source = _download(url, python, work, log, video=True, height=height)
        converted = work / "video.mp4"
        _run([components.media_tool("ffmpeg"), "-nostdin", "-v", "error", "-i", source, "-map", "0:v:0",
              "-an", "-c:v", "copy", converted], log)
        if _probe(converted, "v:0") <= 0:
            raise PipelineError("The downloaded video has no duration.")
        write_json(work / manifest.name, {"video_id": video_id, "url": url, "sha256": _checksum(converted)})
        converted.replace(clip)
        (work / manifest.name).replace(manifest)
        save_details(work, folder, log)
    return clip


def _warp(points: list) -> str:
    """Approximate the monotone path with a continuous piecewise linear PTS function."""
    xs, ys = zip(*points)
    if len(xs) < 2 or any(not math.isfinite(x) for x in (*xs, *ys)):
        raise ValueError("Invalid timing map.")
    if any(a >= b for a, b in zip(xs, xs[1:])) or any(a > b for a, b in zip(ys, ys[1:])):
        raise ValueError("Timing map is not monotone.")
    # Median offsets suppress single-frame jitter. Keep at most 160 segments.
    knots = [(xs[0], ys[0])]
    step = max(2., (xs[-1] - xs[0]) / 160)
    x = xs[0] + step
    while x < xs[-1] - .5:
        i = bisect_right(xs, x)
        nearby = [ys[k] - xs[k] for k in range(max(0, i - 5), min(len(xs), i + 5)) if abs(xs[k] - x) < .6]
        if nearby:
            y = x + statistics.median(nearby)
        else:
            y = ys[i-1] + (x-xs[i-1]) * (ys[i]-ys[i-1]) / (xs[i]-xs[i-1])
        knots.append((x, min(ys[-1], max(knots[-1][1], y))))
        x += step
    knots.append((xs[-1], ys[-1]))
    expr = f"PTS*TB+({ys[0]-xs[0]:.7f})"
    slope = 1.
    for (x, y), (nx, ny) in zip(knots, knots[1:] + [(xs[-1]+1, ys[-1]+1)]):
        new = (ny-y) / (nx-x)
        if abs(new-slope) > 1e-6:
            expr += f"+({new-slope:.8f})*max(PTS*TB-{x:.6f},0)"
        slope = new
    return f"setpts='({expr})/TB'"


def video_filters(root: Path, opts: VideoOptions, duration: float) -> tuple[list, str]:
    h, fps = opts.height, opts.fps
    w = 2 * round(h * 8 / 9)
    size = f"{w}x{h}"
    color(opts.background)
    bg = "0x" + opts.background[1:]
    args = []
    if opts.source == "Gradient":
        video = f"gradients=s={size}:r={fps}:c0={bg}:c1=0x594189:x0=0:y0=0:x1={w}:y1={h}:speed=0.01"
    elif opts.source == "Solid color":
        video = f"color=c={bg}:s={size}:r={fps}"
    elif opts.source == "Visualizer":
        video = (f"[0:a]showfreqs=s={size}:rate={fps}:mode=bar:ascale=log:fscale=log:"
                 "colors=0x375cbd|0x8c5ed5")
    else:
        clip = Path(opts.location).resolve()
        image = opts.source == "Image"
        _probe(clip, "v:0")
        if image:
            args = ["-loop", "1", "-framerate", str(fps)]
        args += ["-i", str(clip)]
        chain = ["settb=AVTB", "setpts=PTS-STARTPTS"]
        if opts.synchronize and not image:
            maps = []
            folder = root / "alignment"
            while (folder / "time_mapping.json").is_file():
                maps.append(_warp(json.loads((folder / "time_mapping.json").read_bytes())))
                folder = folder / "previous"
            chain.extend(reversed(maps))
        chain += [f"fps={fps}:start_time=0", f"scale={w}:{h}:force_original_aspect_ratio=decrease",
                  f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2", "setsar=1",
                  f"tpad=stop_mode=clone:stop_duration={duration:.3f}"]
        video = "[1:v:0]" + ",".join(chain)
    graph = (f"{video},format=yuv420p,drawbox=w=iw:h=ih:color=black@{opts.darken/100:.2f}:t=fill,"
             "ass=karaoke.ass,format=yuv420p[out]")
    return args, graph


def _encode(work: Path, inputs: list, opts: VideoOptions, start: float, length: float, gpu: bool,
            progress, cancelled) -> None:
    quality = {"High": 18, "Balanced": 22, "Compact": 27}[opts.quality]
    codec = (["-c:v", "h264_nvenc", "-preset", "p4", "-cq", str(quality), "-b:v", "0"] if gpu
             else ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(quality)])
    filters = "-/filter_complex" if components.config.PORTABLE else "-filter_complex_script"
    cmd = [components.media_tool("ffmpeg"), "-nostdin", "-y", "-hide_banner", "-loglevel", "error",
           "-progress", "pipe:1", *inputs, filters, "filters.txt", "-map", "[out]", "-map", "0:a:0",
           "-ss", str(start), "-t", str(length), *codec, "-c:a", "aac", "-b:a", "192k",
           "-movflags", "+faststart", "karaoke.mp4"]
    errors = []
    with subprocess.Popen(cmd, cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, encoding="utf-8", errors="replace",
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
        for line in process.stdout:
            if cancelled():
                process.terminate()
                raise InterruptedError("Export cancelled.")
            if line.startswith("out_time_us="):
                value = line.split("=", 1)[1].strip()
                if value.isdigit():
                    progress(min(99, int(int(value) / 10000 / length)),
                             "Encoding with " + ("NVENC" if gpu else "CPU"))
            elif "=" not in line or line.startswith("["):
                errors.append(line.strip())
        if process.wait():
            raise PipelineError("\n".join(errors[:6]) or "FFmpeg encoding failed.")


def export_video(path: Path, opts: VideoOptions, action: str, progress, cancelled=lambda: False) -> Path:
    """Render a preview, a standalone ASS file or a complete H.264/AAC project export."""
    path = path.resolve()
    root = path.parent.parent
    data = read_project(path)
    if not data.get("lines"):
        raise ValueError("Select karaoke.words.json with timed lyrics.")
    if action not in ("Preview", "ASS", "MP4"):
        raise ValueError("Unknown export action.")
    if opts.height not in (480, 720, 1080) or opts.fps not in (24, 25, 30, 60) or not 0 <= opts.darken <= 100:
        raise ValueError("Check resolution, frame rate and background darkness.")
    if action != "ASS" and (not components.has_tool("ffprobe") or not components.has_tool("ffmpeg")):
        raise PipelineError("Install FFmpeg and FFprobe and add them to PATH.")
    audio = Path(opts.custom_audio).resolve() if opts.custom_audio else reference_audio(root, data).resolve()
    if action == "ASS" and audio.suffix.lower() == ".wav":
        import wave
        try:
            with wave.open(str(audio)) as track:
                duration = track.getnframes() / track.getframerate()
        except (wave.Error, EOFError):
            duration = _probe(audio, "a:0")
    else:
        duration = _probe(audio, "a:0")
    lines = data["lines"]
    if lines[0]["start"] >= duration:
        raise ValueError("The first line starts after the audio ends.")
    if opts.custom_audio and lines[-1]["end"] > duration + .1:
        raise ValueError("The chosen audio ends before the last lyric.")
    ass = make_ass(lines, duration, opts.appearance)
    folder = ensure_dir(root / "export")
    preview = action == "Preview"
    stem = "preview" if preview else "karaoke"
    number = 1
    while any((folder / (stem + ext)).exists() for ext in (".mp4", ".ass", ".json")):
        number += 1
        stem = ("preview" if preview else "karaoke") + f" ({number})"

    with TemporaryDirectory(dir=folder) as tmp:
        work = Path(tmp)
        script = work / "karaoke.ass"
        script.write_text(ass, encoding="utf-8-sig")
        if action == "ASS":
            return script.rename(folder / (stem + ".ass"))

        render = opts
        if "YouTube" in opts.source:
            progress(0, "Preparing YouTube clip")
            def log(msg):
                if msg.startswith(("Using cached", "Downloading video")):
                    progress(0, msg)
            url = youtube_url(opts.location)
            opts = replace(opts, location=url)
            clip = cached_video(url, log)
            render = replace(opts, location=str(clip))
        if cancelled():
            raise InterruptedError("Export cancelled.")
        if preview:
            render = replace(render, height=720, fps=30)
        args, graph = video_filters(root, render, duration)
        (work / "filters.txt").write_text(graph, encoding="utf-8")
        start = max(0., lines[0]["start"] - 3.5) if preview else 0.
        length = min(12., duration - start) if preview else duration
        gpu = opts.encoder != "CPU"
        try:
            _encode(work, ["-i", str(audio), *args], render, start, length, gpu, progress, cancelled)
        except PipelineError:
            if opts.encoder != "Auto" or cancelled():
                raise
            progress(0, "Retrying with CPU")
            gpu = False
            _encode(work, ["-i", str(audio), *args], render, start, length, gpu, progress, cancelled)
        if cancelled():
            raise InterruptedError("Export cancelled.")
        mp4 = work / "karaoke.mp4"
        if abs(_probe(mp4, "v:0") - length) > .25:
            raise PipelineError("Encoded duration does not match the project.")
        if not preview:
            write_json(work / "settings.json", {**asdict(opts), "used_encoder": "NVENC" if gpu else "CPU"})
            script.rename(folder / (stem + ".ass"))
            (work / "settings.json").rename(folder / (stem + ".json"))
        return mp4.rename(folder / (stem + ".mp4"))
