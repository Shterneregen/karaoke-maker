from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pygame


class KaraokePlayer:
    def __init__(self) -> None:
        self._ready = False
        self._started_at = 0.0
        self._paused_at = 0.0
        self._pause_offset = 0.0
        self.lines: list[dict[str, Any]] = []
        self.audio_path: str | None = None

    def init(self) -> None:
        if not self._ready:
            pygame.mixer.init()
            self._ready = True

    def load_project(self, word_json_path: str | Path, prefer_instrumental: bool = True) -> None:
        payload = json.loads(Path(word_json_path).read_text(encoding='utf-8'))
        self.lines = payload.get('lines', [])
        audio_info = payload.get('audio', {})
        self.audio_path = audio_info.get('instrumental' if prefer_instrumental else 'original') or audio_info.get('original')
        if not self.audio_path:
            raise RuntimeError('В проекте нет пути к аудио.')
        self.init()
        pygame.mixer.music.load(self.audio_path)
        self._started_at = 0.0
        self._paused_at = 0.0
        self._pause_offset = 0.0

    def play(self) -> None:
        self.init()
        if self._paused_at:
            pygame.mixer.music.unpause()
            self._pause_offset += time.monotonic() - self._paused_at
            self._paused_at = 0.0
        else:
            pygame.mixer.music.play()
            self._started_at = time.monotonic()
            self._pause_offset = 0.0

    def pause(self) -> None:
        if pygame.mixer.music.get_busy():
            pygame.mixer.music.pause()
            self._paused_at = time.monotonic()

    def stop(self) -> None:
        pygame.mixer.music.stop()
        self._started_at = 0.0
        self._paused_at = 0.0
        self._pause_offset = 0.0

    def is_busy(self) -> bool:
        return pygame.mixer.music.get_busy() or bool(self._paused_at)

    def position(self) -> float:
        if not self._started_at:
            return 0.0
        now = self._paused_at or time.monotonic()
        return max(0.0, now - self._started_at - self._pause_offset)

    def current_line_index(self) -> int:
        pos = self.position()
        current = 0
        for idx, line in enumerate(self.lines):
            if line.get('start', 0.0) <= pos:
                current = idx
            else:
                break
        return current
