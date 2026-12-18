"""Project schema conversion. Intermediate ASR files are never rewritten."""
from hashlib import sha256
import json
from math import isfinite
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

from karaoke_app.core.segments import segmented


_migration_lock = Lock()


def project_data(data):
    if not isinstance(data, dict):
        raise ValueError("Invalid project transcript.")
    version = data.get("schema_version", 1)
    if type(version) is not int or version not in (1, 2):
        raise ValueError(f"Unsupported transcript schema version {version}.")
    result = dict(data, schema_version=2)
    lines = result.get("lines")
    if lines is None and version == 1:
        lines = result.pop("segments", None)
    if not isinstance(lines, list) or not lines:
        raise ValueError("The project contains no timed lyrics.")
    result["lines"] = []
    try:
        for line in lines:
            words = []
            for word in line.get("words", []):
                if version == 2 and "syllables" not in word:
                    raise ValueError("A schema v2 word is missing its segments.")
                words.append(segmented(word))
            start = float(line.get("start", words[0]["start"] if words else 0))
            end = float(line.get("end", words[-1]["end"] if words else start))
            if not (isfinite(start) and isfinite(end)) or not isinstance(line.get("text", ""), str):
                raise ValueError("Invalid line in transcript.")
            result["lines"].append(dict(line, words=words, start=start, end=end, text=line.get("text", "")))
    except (AttributeError, KeyError, TypeError) as exc:
        raise ValueError("Invalid timed lyrics in transcript.") from exc
    return result


def _backup(path, raw):
    backup = path.with_suffix(".json.v1.bak")
    if backup.exists() and backup.read_bytes() != raw:
        backup = path.with_suffix(f".json.v1-{sha256(raw).hexdigest()}.bak")
    if not backup.exists():
        with backup.open("xb") as stream:
            stream.write(raw)
    if backup.read_bytes() != raw:
        raise OSError("Could not verify the transcript backup.")


def read_project(path, *, migrate=False):
    path = Path(path)
    with _migration_lock:
        stat = path.stat()
        raw = path.read_bytes()
        data = json.loads(raw)
        result = project_data(data)
        if not migrate or data.get("schema_version") == 2 or path.name.lower() != "karaoke.words.json":
            return result
        payload = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")
        _backup(path, raw)
        with NamedTemporaryFile(dir=path.parent, delete=False) as file:
            temp = Path(file.name)
        try:
            temp.write_bytes(payload)
            # Legacy version IDs include the modification timestamp.
            os.utime(temp, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            if path.read_bytes() != raw:
                raise OSError("Transcript changed during migration. Reopen the project.")
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)
        return result


def migrated_draft_matches(path, digest):
    """Accept an old digest only for the exact conversion of its verified source."""
    for backup in path.parent.glob(path.name + ".v1*.bak"):
        raw = backup.read_bytes()
        if sha256(raw).hexdigest() == digest:
            return project_data(json.loads(raw)) == json.loads(path.read_bytes())
    return False
