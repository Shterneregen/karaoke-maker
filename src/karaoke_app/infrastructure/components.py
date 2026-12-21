"""Small, independently downloadable Windows tools for Thin Portable."""
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import shutil
import stat
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import requests

from karaoke_app.core import config
from .storage import linked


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


def cache_folder(package):
    return config.APP_DIR / ".component-downloads" / package.folder.name


def check_folder(folder):
    if (not config.PORTABLE or folder.parent.parent != config.APP_DIR
            or folder.parent.name not in {"tools", "runtimes", ".component-downloads"}
            or folder.resolve() != config.APP_DIR.resolve() / folder.parent.name / folder.name
            or any(path.exists() and linked(path) for path in (folder.parent, folder))):
        raise ValueError(f"Unsafe component folder: {folder}")


def check_target(package):
    folder = package.folder
    check_folder(folder)
    if not isinstance(package, Package) and folder.name not in {"cpu", "cuda"}:
        raise ValueError(f"Unknown runtime: {folder}")
    if not folder.exists():
        return
    if isinstance(package, Package):
        names = {Path(member).name for member in package.members}
        if any(p.name not in names or not p.is_file() for p in folder.iterdir()):
            raise ValueError(f"Unexpected files in {folder}. Check the folder manually.")
    elif ((folder / "pyvenv.cfg").exists() or (folder / "Scripts/python.exe").exists()
          or (any(folder.iterdir()) and not any((folder / f).is_file() for f in ("python.exe", "python311.dll")))):
        raise ValueError(f"Unrecognized portable runtime: {folder}")


def disk_usage(folder):
    check_folder(folder)
    if not folder.exists():
        return 0
    size = 0
    pending = [folder]
    while pending:
        with os.scandir(pending.pop()) as entries:
            for entry in entries:
                info = entry.stat(follow_symlinks=False)
                if entry.name in {"karaoke.words.json", ".karaokemaker-models"}:
                    raise ValueError("Move projects and model storage outside the component folder first.")
                if entry.is_symlink() or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    raise ValueError("Component contains linked files.")
                if entry.is_dir(follow_symlinks=False):
                    pending.append(entry.path)
                else:
                    size += info.st_size
    return size


def clear_cache(package):
    folder = cache_folder(package)
    check_folder(folder)
    if folder.exists():
        disk_usage(folder)
        if any(not f.is_file() or not (f.suffix == ".whl" or len(f.name) == 64) for f in folder.iterdir()):
            raise ValueError(f"Unexpected files in {folder}. Check the folder manually.")
        shutil.rmtree(folder)


def remove(package, *, downloads_only=False):
    if downloads_only:
        clear_cache(package)
        return
    check_target(package)
    if package.folder.exists():
        disk_usage(package.folder)
        shutil.rmtree(package.folder)
    clear_cache(package)


def publish(package, staged, repair):
    target = package.folder
    check_target(package)
    if not target.exists():
        staged.rename(target)
    else:
        if not repair:
            raise FileExistsError(f"Component already exists: {target}")
        disk_usage(target)
        # Keep the backup outside temporary staging so rollback failures cannot erase it.
        backup = target.with_name("." + target.name + ".previous")
        if backup.exists():
            raise FileExistsError(f"Previous component backup exists: {backup}")
        target.rename(backup)
        try:
            staged.rename(target)
        except OSError:
            backup.rename(target)
            raise
        shutil.rmtree(backup)
    clear_cache(package)


def download(package, archive, progress, check):
    """Reuse verified archives and resume incomplete ones by byte offset."""
    check()
    archive.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    count = 0
    if archive.exists():
        if linked(archive) or archive.stat().st_nlink != 1:
            raise ValueError("Unsafe component download file.")
        if archive.stat().st_size > package.size:
            archive.unlink()
        else:
            with archive.open("rb") as src:
                while block := src.read(1024 * 1024):
                    check()
                    digest.update(block)
                    count += len(block)
            progress(count)
    if count < package.size:
        headers = {"Accept-Encoding": "identity"}
        if count:
            headers["Range"] = f"bytes={count}-"
        with requests.get(package.url, timeout=(10, 30), stream=True, headers=headers) as response:
            if response.status_code == 416 and count:
                archive.unlink()
                raise ValueError("Server rejected the saved offset. Retry to restart the download.")
            response.raise_for_status()
            if response.status_code == 206:
                expected = f"bytes {count}-{package.size - 1}/{package.size}"
                if response.headers.get("Content-Range") != expected:
                    archive.unlink(missing_ok=True)
                    raise ValueError("Invalid download range. Retry to download from the start.")
            elif response.status_code != 200:
                raise IOError("Unexpected download response.")
            elif count:
                # The server ignored Range and returned the entire file.
                count = 0
                digest = hashlib.sha256()
            with archive.open("ab" if count else "wb") as out:
                for block in response.iter_content(256 * 1024):
                    check()
                    count += len(block)
                    if count > package.size:
                        break
                    digest.update(block)
                    out.write(block)
                    progress(count)
    if count < package.size:
        raise IOError(f"Incomplete download of {package.title}. Retry to resume.")
    if count != package.size or digest.hexdigest() != package.sha256:
        archive.unlink(missing_ok=True)
        raise ValueError(f"Download verification failed for {package.title}.")


def install(package, progress, cancelled, *, repair=False):
    """Publish a complete verified component in a single rename. Keep the old copy until ready."""
    def check():
        if cancelled():
            raise InterruptedError("Installation cancelled.")

    check()
    target = package.folder
    if package.ready() and not repair:
        return
    check_target(package)
    cache = cache_folder(package)
    check_folder(cache)
    archive = cache / package.sha256
    saved = min(package.size, archive.stat().st_size) if archive.is_file() else 0
    target.parent.mkdir(exist_ok=True)
    if shutil.disk_usage(target.parent).free < package.size + package.expanded - saved:
        raise OSError(f"Not enough free space to install {package.title}.")
    with TemporaryDirectory(dir=target.parent, prefix=".install-") as tmp:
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
            check()
            archive.rename(staged / package.members[0])
        check()
        publish(package, staged, repair)
