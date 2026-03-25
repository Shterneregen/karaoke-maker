import time
import json
from pathlib import Path
import pygame


class KaraokePlayer:
    def __init__(self):
        pygame.mixer.init()
        self.words = []
        self.audio_path = None
        self.start_time = None
        self.paused_time = 0
        self.is_paused = False

    # ===================== LOAD =====================
    def load_project(self, words_json_path: str, prefer_instrumental: bool = True):
        words_json_path = Path(words_json_path)

        with open(words_json_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        self.words = []

        if isinstance(data, dict) and "segments" in data:
            for seg in data["segments"]:
                for w in seg.get("words", []):
                    if "start" in w and "end" in w and "word" in w:
                        self.words.append({
                            "word": str(w["word"]).strip(),
                            "start": float(w["start"]),
                            "end": float(w["end"]),
                        })
        elif isinstance(data, list):
            for w in data:
                if isinstance(w, dict) and "start" in w and "end" in w and "word" in w:
                    self.words.append({
                        "word": str(w["word"]).strip(),
                        "start": float(w["start"]),
                        "end": float(w["end"]),
                    })
        else:
            raise Exception("Неизвестный формат karaoke.words.json")

        if not self.words:
            raise Exception("В words.json нет слов с таймингами")

        base = words_json_path.parent.parent
        stems_root = base / "stems"

        candidates = []
        if prefer_instrumental:
            candidates = ["no_vocals.wav", "instrumental.wav", "vocals.wav"]
        else:
            candidates = ["vocals.wav", "no_vocals.wav", "instrumental.wav"]

        self.audio_path = None
        for name in candidates:
            found = list(stems_root.rglob(name))
            if found:
                self.audio_path = str(found[0])
                break

        if not self.audio_path:
            raise Exception("Не найден audio-файл в папке stems")

        pygame.mixer.music.load(self.audio_path)
        self.start_time = None
        self.paused_time = 0
        self.is_paused = False

    # ===================== CONTROL =====================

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
        self.paused_time = 0

    def is_playing(self):
        return pygame.mixer.music.get_busy()

    def get_time(self):
        if self.start_time is None:
            return 0
        return time.time() - self.start_time

    # ===================== KARAOKE =====================
    def get_current_state(self):
        t = self.get_time()

        current_words = []
        next_words = []

        window_before = 3.0  # секунды назад
        window_after = 3.0  # секунды вперёд

        for w in self.words:
            start = w["start"]
            end = w["end"]

            # показываем только окно вокруг текущего времени
            if start < t - window_before:
                continue
            if start > t + window_after:
                break

            if start <= t <= end:
                current_words.append((w["word"], True))
            elif start < t:
                current_words.append((w["word"], False))
            else:
                next_words.append(w["word"])

        return current_words, next_words
