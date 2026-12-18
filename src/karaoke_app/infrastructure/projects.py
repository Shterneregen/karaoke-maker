"""Folder-based project versions. Reading the library does not modify existing projects."""
import json
import os
from pathlib import Path
import re
import shutil
import stat
from tempfile import TemporaryDirectory
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

TRANSCRIPT = Path("transcript/karaoke.words.json")
METADATA = ".karaoke-version.json"
TRASH = ".karaoke-trash"
LEGACY = re.compile(r" - (Edited|Retimed|Corrected)(?: \(\d+\))?$", re.I)


def version_id(path):
    """Old generated copies inherit the ID of an existing source, including numbered takes."""
    folder = path.parent.parent
    while True:
        try:
            return str(UUID(json.loads((folder / METADATA).read_bytes())["group"]))
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            pass
        base = LEGACY.sub("", folder.name)
        if not base or base in (".", "..") or base == folder.name or not (folder.parent / base / TRANSCRIPT).is_file():
            break
        folder = folder.parent / base
    stamp = (folder / TRANSCRIPT).stat().st_mtime_ns
    return str(uuid5(NAMESPACE_URL, f"{folder.resolve().as_uri()}#{stamp}"))


def write_version(folder, group, kind):
    with (folder / METADATA).open("x", encoding="utf-8") as file:
        json.dump({"group": group, "kind": kind}, file)


def link_version(project, source, kind):
    write_version(project, version_id(source), kind)


def _linked(path):
    return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


class ProjectStore:
    def __init__(self, output):
        self.output = Path(output).resolve()
        self.trash = self.output / TRASH

    def managed(self, path):
        return path.parent.parent.parent == self.output and path == path.parent.parent / TRANSCRIPT

    def groups(self, paths):
        result = {}
        for path in paths:
            group = version_id(path) if self.managed(path) else path
            result.setdefault(group, []).append(path)
        return result

    def _folder(self, path, *, external=False):
        folder = path.parent.parent
        if (path != folder / TRANSCRIPT or not path.is_file() or folder.name == TRASH
                or folder.resolve() != folder
                or any(_linked(item) for item in (folder, path.parent, path))
                or (not external and not self.managed(path))):
            raise ValueError("Choose a project folder in the current library.")
        return folder

    def _destination(self, name):
        if (not name.strip() or name != name.strip() or name.startswith(".") or name.endswith(".")
                or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
                or re.fullmatch(r"CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]", name.split(".")[0].strip(), re.I)):
            raise ValueError("Enter a valid Windows folder name without a path.")
        target = self.output / name
        if os.path.lexists(target):
            raise ValueError("That name is already in use. Choose another name.")
        return target

    def _pin_family(self, path):
        # Preserve links even when the folder that supplied a legacy name is moved.
        group = version_id(path)
        for sibling in self.output.glob("*/transcript/karaoke.words.json"):
            if sibling.is_file() and version_id(sibling) == group:
                folder = self._folder(sibling)
                if not (folder / METADATA).exists():
                    write_version(folder, group, "Existing")

    def rename(self, path, name):
        folder = self._folder(path)
        if name == folder.name:
            return path
        destination = self.output / name if os.name == "nt" and name.lower() == folder.name.lower() else self._destination(name)
        self._pin_family(path)
        folder.rename(destination)
        return destination / TRANSCRIPT

    def copy(self, path, name, *, version=False):
        folder = self._folder(path, external=not version)
        if self.output.is_relative_to(folder.resolve()):
            raise ValueError("The output folder cannot be inside the source project.")
        self.output.mkdir(parents=True, exist_ok=True)
        self._destination(name)
        group = version_id(path) if version else str(uuid4())

        def exclude(directory, names):
            for entry in names:
                if _linked(Path(directory) / entry):
                    raise ValueError("Cannot copy a project containing links or junctions.")
            return {METADATA, ".karaoke.words.json.draft"}

        with TemporaryDirectory(dir=self.output, prefix=".copy-") as work:
            staged = Path(work) / "project"
            shutil.copytree(folder, staged, ignore=exclude)
            (staged / TRANSCRIPT).touch()
            if version:
                self._pin_family(path)
            write_version(staged, group, "Version" if version else "Duplicate")
            destination = self._destination(name)
            staged.rename(destination)
        return destination / TRANSCRIPT

    def deleted(self):
        if not self.trash.is_dir() or _linked(self.trash):
            return []
        return [p for p in self.trash.glob("*/*/transcript/karaoke.words.json")
                if p.is_file() and re.fullmatch("[0-9a-f]{32}", p.parents[2].name)
                and not any(_linked(part) for part in (p, *p.parents[:3]))]

    def delete(self, path):
        return self.delete_versions([path])[0]

    def delete_versions(self, paths):
        folders = [self._folder(path) for path in paths]
        if len({version_id(path) for path in paths}) != 1:
            raise ValueError("Versions changed. Refresh the library before deleting.")
        self.trash.mkdir(exist_ok=True)
        if _linked(self.trash):
            raise ValueError("The trash folder cannot be a link.")
        self._pin_family(paths[0])
        bucket = self.trash / uuid4().hex
        bucket.mkdir()
        moved = []
        try:
            for folder in folders:
                target = bucket / folder.name
                folder.rename(target)
                moved.append(target)
        except OSError:
            for target in reversed(moved):
                target.rename(self.output / target.name)
            bucket.rmdir()
            raise
        return [target / TRANSCRIPT for target in moved]

    def restore(self, path, name):
        if path not in self.deleted():
            raise ValueError("Select an item from this library's trash.")
        destination = self._destination(name)
        folder = path.parent.parent
        folder.rename(destination)
        try:
            folder.parent.rmdir()
        except OSError:
            pass
        return destination / TRANSCRIPT
