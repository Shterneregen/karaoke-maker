"""Small, independently downloadable Windows tools for Thin Portable."""
from dataclasses import dataclass
import hashlib
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import requests

from karaoke_app.core import config


@dataclass(frozen=True)
class Package:
    title: str
    url: str
    size: int
    sha256: str
    members: tuple[str, ...]
    expanded: int = 0

    @property
    def folder(self):
        return config.APP_DIR / "tools" / self.sha256[:16]

    def ready(self):
        return all((self.folder / Path(name).name).is_file() for name in self.members)


MEDIA = Package(
    "FFmpeg and FFprobe 9.1",
    "https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip",
    119467219, "b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd",
    ("ffmpeg-9.1-essentials_build/bin/ffmpeg.exe", "ffmpeg-9.1-essentials_build/bin/ffprobe.exe"),
    400 * 1024**2,
)
YTDLP = Package(
    "yt-dlp 2026.12.12", "https://github.com/yt-dlp/yt-dlp/releases/download/2026.12.12/yt-dlp.exe",
    23676803, "4ecf269cf8d492df9a1e5c8b52658a2b531bb18cb7739045229707fa3d8c76b6",
    ("yt-dlp.exe",),
)
DENO = Package(
    "Deno 2.9.9", "https://github.com/denoland/deno/releases/download/v2.9.9/deno-x86_64-pc-windows-msvc.zip",
    44360302, "efdeb5d780faba02b4af2dddaaae6b360c188f97f0e43774df56e0240b7aeade",
    ("deno.exe",), 180 * 1024**2,
)
YOUTUBE = (YTDLP, DENO)


def media_tool(name):
    if config.PORTABLE:
        return str(MEDIA.folder / (name + ".exe"))
    return name


def has_tool(name):
    return Path(media_tool(name)).is_file() if config.PORTABLE else bool(shutil.which(name))


def runtime(root, kind):
    folder = root / "runtimes" / kind
    return folder / ("python.exe" if config.PORTABLE else "Scripts/python.exe")


def audio_runtime(root):
    """Portable CUDA includes the same CPU audio utilities as the CPU build."""
    cpu = runtime(root, "cpu")
    if config.PORTABLE and not cpu.is_file() and runtime(root, "cuda").is_file():
        return runtime(root, "cuda")
    return cpu


def download(package, archive, progress, check):
    """Stream only the pinned byte count and verify before extracting or running anything."""
    check()
    digest = hashlib.sha256()
    count = 0
    with requests.get(package.url, timeout=(10, 30), stream=True) as response:
        response.raise_for_status()
        with archive.open("xb") as out:
            for block in response.iter_content(256 * 1024):
                check()
                count += len(block)
                if count > package.size:
                    raise ValueError("Unexpected component size.")
                digest.update(block)
                out.write(block)
                progress(count)
    if count != package.size or digest.hexdigest() != package.sha256:
        raise ValueError(f"Download verification failed for {package.title}.")


def install(package, progress, cancelled):
    """Publish a complete verified component in a single rename. Never overwrite another installation."""
    def check():
        if cancelled():
            raise InterruptedError("Installation cancelled.")

    check()
    target = package.folder
    if package.ready():
        return
    if target.exists():
        raise ValueError(f"Incomplete installation. Move {target} aside and try again.")
    target.parent.mkdir(exist_ok=True)
    if shutil.disk_usage(target.parent).free < package.size + package.expanded:
        raise OSError(f"Not enough free space to install {package.title}.")
    with TemporaryDirectory(dir=target.parent, prefix=".install-") as tmp:
        archive = Path(tmp) / "download"
        staged = Path(tmp) / "ready"
        staged.mkdir()
        download(package, archive, progress, check)
        if package.expanded:
            with ZipFile(archive) as source:
                for member in package.members:
                    with source.open(member) as src, (staged / Path(member).name).open("xb") as out:
                        while block := src.read(1024 * 1024):
                            check()
                            out.write(block)
        else:
            archive.rename(staged / package.members[0])
        check()
        staged.rename(target)
