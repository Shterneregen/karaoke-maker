from __future__ import annotations

import json
import time
from pathlib import Path

import pygame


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
            audio_meta = data.get("audio", {})
            instrumental = audio_meta.get("instrumental")
            vocals = audio_meta.get("vocals")
            self.audio_path = (instrumental if prefer_instrumental else vocals) or (
                vocals if prefer_instrumental else instrumental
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
            self.audio_path = None
        else:
            raise Exception("Unsupported karaoke.words.json format")
        if not self.lines:
            raise Exception("The project contains no timed lyrics.")
        if not self.audio_path:
            base = words_json_path.parent.parent
            stems_root = base / "stems"
            candidates = ["no_vocals.wav", "instrumental.wav", "vocals.wav"] if prefer_instrumental else [
                "vocals.wav",
                "no_vocals.wav",
                "instrumental.wav",
            ]
            for name in candidates:
                found = list(stems_root.rglob(name))
                if found:
                    self.audio_path = str(found[0])
                    break
        if not self.audio_path:
            raise Exception("No audio file found in the stems folder.")
        pygame.mixer.music.load(self.audio_path)
        self.start_time = None
        self.paused_time = 0.0
        self.is_paused = False

    def play(self):
        if self.is_paused:
            pygame.mixer.music.unpause()
            self.start_time = time.time() - self.paused_time
            self.is_paused = False
        else:
            pygame.mixer.music.play()
            self.start_time = time.time()

    def pause(self):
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
        if self.start_time is None:
            return 0.0
        return time.time() - self.start_time

    def _find_current_line_index(self, t: float) -> int:
        for i, line in enumerate(self.lines):
            if line["start"] <= t <= line["end"]:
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
        highlighted_tokens = []
        for word in line.get("words", []):
            token = word["word"].strip()
            start = float(word["start"])
            end = float(word["end"])
            if start <= t <= end:
                highlighted_tokens.append(f"[{token}]")
            elif t > end:
                highlighted_tokens.append(token.upper())
            else:
                highlighted_tokens.append(token)
        return line.get("text", ""), " ".join(highlighted_tokens).strip(), next_line

