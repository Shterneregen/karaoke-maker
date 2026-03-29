from __future__ import annotations

from dataclasses import dataclass

from karaoke_app.infrastructure.media.player import KaraokePlayer


@dataclass
class PlayerSnapshot:
    current_line: str
    current_words: str
    next_line: str


class KaraokePlayerService:
    """Сервис управления воспроизведением без зависимостей от UI."""

    def __init__(self, player: KaraokePlayer | None = None) -> None:
        self.player = player or KaraokePlayer()

    def load_project(self, word_json_path: str, prefer_instrumental: bool = True) -> None:
        self.player.load_project(word_json_path, prefer_instrumental=prefer_instrumental)

    def play(self) -> None:
        self.player.play()

    def pause(self) -> None:
        self.player.pause()

    def stop(self) -> None:
        self.player.stop()

    def is_playing(self) -> bool:
        return self.player.is_playing()

    def get_snapshot(self) -> PlayerSnapshot:
        line_text, highlighted_text, next_line = self.player.get_current_state()
        return PlayerSnapshot(
            current_line=line_text,
            current_words=highlighted_text,
            next_line=next_line,
        )

