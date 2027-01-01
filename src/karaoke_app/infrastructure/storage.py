"""Inventory and remove individual cache entries without touching project trees."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import stat

from karaoke_app.core import config
from .desktop import preferences, update_preferences


MARKER = ".karaokemaker-models"


def linked(path):
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def portable_enabled():
    return config.PORTABLE and preferences().get("portable_models") is True


def portable_root():
    return config.APP_DIR.resolve() / "models"


def set_portable_models(enabled):
    if not config.PORTABLE:
        raise ValueError("Portable mode is required.")
    if enabled:
        prepare_portable_root()
    update_preferences(portable_models=enabled)


def prepare_portable_root():
    if not config.PORTABLE:
        raise ValueError("Portable mode is required.")
    root = portable_root()
    if not root.exists():
        root.mkdir()
        with (root / MARKER).open("x", encoding="utf-8") as file:
            file.write("portable-v1")
    verify_root(root)
    return root


def private_root():
    if portable_enabled():
        return portable_root()
    value = preferences().get("model_store")
    return Path(value) if isinstance(value, str) and value and Path(value).is_absolute() else None


def manager_root():
    if config.PORTABLE:
        return portable_root()
    return private_root() or config.APP_DIR.resolve() / "KaraokeMaker-models"


def prepare_manager_root(*, create=False):
    if config.PORTABLE:
        return prepare_portable_root()
    root = manager_root()
    if create and not private_root():
        return prepare_store(root.parent)
    verify_root(root)
    return root


def verify_root(root):
    marker = root / MARKER
    portable = config.PORTABLE and root == portable_root()
    if portable and not marker.is_file():
        raise ValueError("The models folder is not managed by KaraokeMaker. Choose an empty portable location.")
    if ((not portable and root.name != "KaraokeMaker-models") or root.resolve() != root or linked(root)
            or linked(marker)
            or marker.read_text(encoding="utf-8") != ("portable-v1" if portable else str(root))):
        raise ValueError("Choose the original KaraokeMaker model storage folder again.")


def change_store(parent):
    if parent is None:
        update_preferences(portable_models=False, model_store="")
        return
    root = prepare_store(parent)
    update_preferences(portable_models=False, model_store=str(root))


def prepare_store(parent):
    root = Path(parent).resolve(strict=True) / "KaraokeMaker-models"
    if not root.exists():
        root.mkdir()
        with (root / MARKER).open("x", encoding="utf-8") as file:
            file.write(str(root))
    verify_root(root)
    return root


def model_environment():
    root = private_root()
    if not root:
        return {}
    return cache_environment(root, offline=config.PORTABLE and root == portable_root())


def cache_environment(root, *, offline):
    verify_root(root)
    for subdir in ("huggingface", "huggingface/hub", "torch", "torch/hub", "torch/hub/checkpoints"):
        path = root / subdir
        if path.resolve() != path or (path.exists() and linked(path)):
            raise ValueError("Model storage cannot contain linked cache folders.")
    hub = str(root / "huggingface" / "hub")
    env = dict(TORCH_HOME=str(root / "torch"), HF_HUB_CACHE=hub,
               HUGGINGFACE_HUB_CACHE=hub, TRANSFORMERS_CACHE=hub)
    if offline:
        env.update(HF_HOME=str(root / "huggingface"), HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                   KARAOKE_OFFLINE_MODELS=str(root))
    return env


def model_roots(*, shared=False):
    env = os.environ if shared else {**os.environ, **model_environment()}
    cache = Path(env.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    torch = Path(env.get("TORCH_HOME") or cache / "torch").expanduser()
    hf = Path(env.get("HF_HOME") or cache / "huggingface").expanduser()
    hub = Path(env.get("HF_HUB_CACHE") or env.get("HUGGINGFACE_HUB_CACHE") or hf / "hub").expanduser()
    return torch / "hub/checkpoints", hub


@dataclass(frozen=True)
class Entry:
    kind: str
    label: str
    folder: Path
    files: tuple
    removable: bool

    @property
    def size(self):
        return sum(size for _, size, _, _ in self.files)


def snapshot(kind, label, folder, paths, removable=True):
    files = []
    for path in sorted(paths):
        info = path.lstat()
        if linked(path) or not stat.S_ISREG(info.st_mode):
            raise ValueError("Linked cache files cannot be removed.")
        files.append((path, info.st_size, info.st_mtime_ns, info.st_ino))
    return Entry(kind, label, folder, tuple(files), removable)


def youtube_info(folder):
    path = folder / "info.json"
    try:
        if not linked(path) and path.stat().st_size <= 65536:
            data = json.loads(path.read_bytes())
            if (isinstance(data, dict) and data.get("video_id") == folder.name
                    and isinstance(data.get("title"), str) and data["title"].strip()):
                return data
    except (OSError, ValueError):
        pass
    return {}


def youtube_entries():
    yield from media_entries("youtube", r"[a-zA-Z0-9_-]{11}")


def library_entries():
    yield from youtube_entries()
    yield from media_entries("local", r"[a-f0-9]{32}")


def media_entries(group, pattern):
    root = config.CONFIG_PATH.parent / "downloads" / group
    if not root.is_dir() or root.resolve() != root.absolute():
        return
    for folder in root.iterdir():
        if not re.fullmatch(pattern, folder.name) or linked(folder) or not folder.is_dir():
            continue
        details = youtube_info(folder)
        shared = [folder / "info.json"] if details else []
        image = folder / "thumbnail.img"
        if details and image.is_file() and not linked(image):
            shared.append(image)
        tracks = [("Audio", "metadata.json", "audio.wav"), ("Video", "video.json", "video.mp4")]
        for item in sorted(folder.glob("captions.*.json")):
            match = re.fullmatch(r"captions\.(manual|automatic|local)\.([a-zA-Z0-9_-]{1,40})\.json", item.name)
            if match:
                source, code = match.groups()
                tracks.append((f"Subtitles ({source}, {code})", item.name, item.stem + ".txt"))
        for kind, filename, media in tracks:
            manifest = folder / filename
            try:
                if linked(manifest) or manifest.stat().st_size > 65536:
                    continue
                meta = json.loads(manifest.read_bytes())
                if not isinstance(meta, dict) or meta.get("video_id") != folder.name:
                    continue
                files = {manifest, folder / media}
                if kind.startswith("Subtitles"):
                    files.add(manifest.with_suffix(".srt"))
                ext = meta.get("source_ext")
                if kind == "Audio" and isinstance(ext, str) and ext.lower() in {
                        "wav", "opus", "mp3", "m4a", "webm", "ogg", "aac", "mp4", "flac"}:
                    files.add(folder / ("audio." + ext))
                entry = snapshot(kind, details.get("title", folder.name), folder,
                                 (p for p in [*files, *shared] if p.exists()))
                shared = []  # Count common metadata once per video.
                yield entry
            except (OSError, ValueError):
                continue
        if shared and group == "youtube" and details.get("metadata_only"):
            yield snapshot("Metadata", details["title"], folder, shared)


def hub_files(folder):
    # Include only normal Hugging Face cache objects. Never follow links out of the store.
    for directory, children, names in os.walk(folder):
        current = Path(directory)
        parts = current.relative_to(folder).parts
        children[:] = [name for name in children if not linked(current / name) and (
            (not parts and name in ("blobs", "refs", "snapshots")) or
            (parts == ("snapshots",) and re.fullmatch("[0-9a-f]{40}", name)))]
        for name in names:
            path = current / name
            if linked(path) or not parts:
                continue
            if (parts == ("refs",) and name == "main" or
                    parts == ("blobs",) and re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", name) or
                    parts[0] == "snapshots" and len(parts) == 2 and
                    (name in {"model.bin", "config.json", "tokenizer.json", "model.safetensors",
                              "vocab.json", "preprocessor_config.json"} or name.startswith("vocabulary."))):
                yield path


def model_entries():
    managed = private_root()
    torch, hub = model_roots()
    for root in (torch, hub):
        if not root.is_dir() or root.resolve() != root.absolute():
            continue
        for path in root.iterdir():
            if linked(path):
                continue
            if root == torch and path.is_file() and path.suffix in (".th", ".pth", ".pt"):
                yield snapshot("Torch", path.name, root, [path], bool(managed))
            elif root == hub and path.name.startswith("models--") and path.is_dir():
                files = list(hub_files(path))
                if files:
                    yield snapshot("Hugging Face", path.name[8:].replace("--", "/"), path, files, bool(managed))


def inventory():
    return [*library_entries(), *model_entries()]


def remove_entry(entry):
    if not entry.removable:
        raise ValueError("Shared model files are read-only.")
    media = entry.kind in ("Audio", "Video", "Metadata") or entry.kind.startswith("Subtitles")
    entries = list(library_entries()) if media else model_entries()
    keep_info = media and any(other.folder == entry.folder and other.kind != entry.kind for other in entries)
    if entry not in entries:
        raise ValueError("Storage changed. Refresh and select the entry again.")
    # Only remove files from the verified snapshot. Keep unrelated files and directories.
    for path, size, modified, inode in entry.files:
        if keep_info and path.name in ("info.json", "thumbnail.img"):
            continue
        info = path.lstat()
        if (path.resolve() != path.absolute() or linked(path)
                or (info.st_size, info.st_mtime_ns, info.st_ino) != (size, modified, inode)):
            raise ValueError("Storage changed during cleanup. Refresh the list.")
        path.unlink()


def folder_bytes(root):
    """Count ordinary files without following symlinks or Windows junctions."""
    if not root.is_dir() or linked(root) or root.resolve() != root.absolute():
        return 0
    size = 0
    for directory, children, names in os.walk(root):
        current = Path(directory)
        children[:] = [name for name in children if not linked(current / name)]
        for name in names:
            path = current / name
            if not linked(path):
                size += path.stat().st_size
    return size


def space_summary():
    summary = {"Active models": sum(entry.size for entry in model_entries()),
               "Runtimes": folder_bytes(config.APP_DIR / "runtimes")}
    if config.PORTABLE:
        summary["Tools"] = folder_bytes(config.APP_DIR / "tools")
        summary["Saved downloads"] = folder_bytes(config.APP_DIR / ".component-downloads")
    root = manager_root()
    if root.exists():
        verify_root(root)
        summary["Partial models"] = folder_bytes(root / ".downloads")
        if root != private_root():
            summary["Inactive models"] = folder_bytes(root / "huggingface") + folder_bytes(root / "torch")
    return summary


def clear_saved_downloads():
    """Only discard resumable files named in the current package catalogs."""
    from . import components, portable_models, portable_runtime

    root = manager_root()
    if root.is_dir():
        verify_root(root)
        for model in portable_models.catalog():
            for _, _, part in model.paths(root):
                part.unlink(missing_ok=True)
    if config.PORTABLE:
        for pkg in (components.MEDIA, *components.YOUTUBE, portable_runtime.CPU, portable_runtime.CUDA):
            folder = components.cache_folder(pkg)
            components.check_folder(folder)
            if not folder.is_dir():
                continue
            if isinstance(pkg, components.Package):
                names = [pkg.sha256]
            else:
                names = [portable_runtime.PYTHON.sha256, *(wheel.title for wheel in pkg.wheels)]
            for name in names:
                path = folder / name
                if path.is_file() and not linked(path):
                    path.unlink()
