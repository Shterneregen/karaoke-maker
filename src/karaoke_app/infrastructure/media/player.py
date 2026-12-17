from __future__ import annotations

import json
import io
import time
import wave
from pathlib import Path

import pygame


class AudioPreview:
    """Read only the selected PCM interval, so WAV preview does not require seeking music."""

    def __init__(self, path: Path):
        self.path = path
        self.channel = None
        with wave.open(str(path), "rb") as track:
            self.duration = track.getnframes() / track.getframerate()

    def play(self, start: float, end: float):
        self.stop()
        buffer = io.BytesIO()
        with wave.open(str(self.path), "rb") as track, wave.open(buffer, "wb") as clip:
            rate = track.getframerate()
            track.setpos(int(start * rate))
            clip.setparams(track.getparams())
            clip.writeframes(track.readframes(int((end - start) * rate)))
        buffer.seek(0)
        self.channel = pygame.mixer.Sound(file=buffer).play()
        if self.channel is None:
            raise RuntimeError("No audio channel available.")
        self.started = time.monotonic() - start

    def position(self):
        if self.channel and self.channel.get_busy():
            return time.monotonic() - self.started
        return None

    def stop(self):
        if self.channel:
            self.channel.stop()
            self.channel = None


def _find_audio(project: Path, audio: dict, prefer_instrumental: bool) -> Path | None:
    stems = project / "stems"
    tracks = ["instrumental", "vocals"]
    if not prefer_instrumental:
        tracks.reverse()

    # Prefer the current project's stems even when a legacy absolute path still exists.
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


class KaraokePlayer:
    def __init__(self):
        pygame.mixer.init()
        self.lines: list[dict] = []
        self.audio_path: str | None = None
        self.start_time: float | None = None
        self.paused_time = 0.0
        self.is_paused = False

    def load_project(self, words_json_path: str, prefer_instrumental: bool = True):
        words_json_path = Path(words_json_path)
        with open(words_json_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.lines = []
        if isinstance(data, dict) and "lines" in data:
            for line in data["lines"]:
                words = []
                for w in line.get("words", []):
                    if "start" in w and "end" in w and "word" in w:
                        words.append(
                            {"word": str(w["word"]).strip(), "start": float(w["start"]), "end": float(w["end"])}
                        )
                self.lines.append(
                    {
                        "start": float(line.get("start", words[0]["start"] if words else 0.0)),
                        "end": float(line.get("end", words[-1]["end"] if words else 0.0)),
                        "text": str(line.get("text", "")).strip(),
                        "words": words,
                    }
                )
        elif isinstance(data, dict) and "segments" in data:
            for seg in data["segments"]:
                words = []
                for w in seg.get("words", []):
                    if "start" in w and "end" in w and "word" in w:
                        words.append(
                            {"word": str(w["word"]).strip(), "start": float(w["start"]), "end": float(w["end"])}
                        )
                self.lines.append(
                    {
                        "start": float(seg.get("start", words[0]["start"] if words else 0.0)),
                        "end": float(seg.get("end", words[-1]["end"] if words else 0.0)),
                        "text": str(seg.get("text", "")).strip(),
                        "words": words,
                    }
                )
        else:
            raise Exception("Unsupported karaoke.words.json format")
        if not self.lines:
            raise Exception("The project contains no timed lyrics.")
        project = words_json_path.resolve().parent.parent
        audio = _find_audio(project, data.get("audio", {}), prefer_instrumental)
        if audio is None:
            raise FileNotFoundError("No audio file found in the stems folder.")
        self.audio_path = str(audio)
        pygame.mixer.music.load(self.audio_path)
        self.start_time = None
        self.paused_time = 0.0
        self.is_paused = False

    def play(self):
        if self.is_paused:
            pygame.mixer.music.unpause()
            self.start_time = time.monotonic() - self.paused_time
            self.is_paused = False
        else:
            pygame.mixer.music.play()
            self.start_time = time.monotonic()

    def pause(self):
        if self.is_paused or self.start_time is None or not self.is_playing():
            return
        pygame.mixer.music.pause()
        self.paused_time = self.get_time()
        self.is_paused = True

    def stop(self):
        pygame.mixer.music.stop()
        self.start_time = None
        self.paused_time = 0.0
        self.is_paused = False

    def is_playing(self):
        return pygame.mixer.music.get_busy()

    def get_time(self):
        if self.is_paused:
            return self.paused_time
        if self.start_time is None:
            return 0.0
        return time.monotonic() - self.start_time

    def _find_current_line_index(self, t: float) -> int:
        for i, line in enumerate(self.lines):
            if line["start"] <= t < line["end"]:
                return i
        for i, line in enumerate(self.lines):
            if line["start"] > t:
                return max(0, i - 1)
        return max(0, len(self.lines) - 1)

    def get_current_state(self):
        t = self.get_time()
        idx = self._find_current_line_index(t)
        line = self.lines[idx]
        next_line = self.lines[idx + 1]["text"] if idx + 1 < len(self.lines) else ""
        return line.get("text", ""), self.highlight(line, t), next_line

    @staticmethod
    def highlight(line, t):
        highlighted_tokens = []
        for word in line.get("words", []):
            token = word["word"].strip()
            start = float(word["start"])
            end = float(word["end"])
            if start <= t < end:
                highlighted_tokens.append(f"[{token}]")
            elif t >= end:
                highlighted_tokens.append(token.upper())
            else:
                highlighted_tokens.append(token)
        return " ".join(highlighted_tokens).strip()

