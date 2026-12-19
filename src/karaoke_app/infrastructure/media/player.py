from __future__ import annotations

from pathlib import Path

from karaoke_app.infrastructure.transcript import read_project


def _find_audio(project: Path, audio: dict, prefer_instrumental: bool) -> Path | None:
    stems = project / "stems"
    tracks = ["instrumental", "vocals"]
    if not prefer_instrumental:
        tracks.reverse()

    # Prefer the current project's stems even when an absolute path still exists.
    for track in tracks:
        stored = audio.get(track)
        if stored:
            path = Path(stored)
            if "stems" in path.parts:
                local = project.joinpath(*path.parts[path.parts.index("stems"):])
            else:
                local = project / path
            if local.is_relative_to(project) and local.is_file():
                return local
        names = ("no_vocals.wav", "instrumental.wav") if track == "instrumental" else ("vocals.wav",)
        for name in names:
            match = next((p for p in stems.rglob(name) if p.is_file()), None)
            if match:
                return match

    for track in tracks:
        stored = audio.get(track)
        if stored and Path(stored).is_absolute() and Path(stored).is_file():
            return Path(stored)
    return None


def load_recording(path: Path, prefer_instrumental=True):
    """Read project data independently of the playback backend."""
    lines, audio, _ = load_recording_with_markers(path, prefer_instrumental)
    return lines, audio


def load_recording_with_markers(path: Path, prefer_instrumental=True):
    data = read_project(path)
    audio = _find_audio(path.resolve().parent.parent, data.get("audio", {}), prefer_instrumental)
    if audio is None:
        raise FileNotFoundError("No audio file found in the stems folder.")
    return data["lines"], audio, data.get("markers", [])
