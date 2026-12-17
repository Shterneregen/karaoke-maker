from __future__ import annotations

import threading
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from queue import Queue

from karaoke_app.core.config import AppConfig
from karaoke_app.infrastructure.media.instrumental import generate_alternative
from karaoke_app.infrastructure.media.pipeline import generate_karaoke


@dataclass
class GenerationStartResult:
    started: bool
    message: str


class GenerationService:
    """Run karaoke generation independently of Tkinter."""

    def __init__(self, cfg: AppConfig, log_queue: Queue[str]) -> None:
        self.cfg = cfg
        self.log_queue = log_queue
        self.selected_audio: str | None = None
        self.last_project_dir: Path | None = None
        self.job_thread: threading.Thread | None = None

    def set_audio(self, path: str) -> None:
        self.selected_audio = path

    def is_running(self) -> bool:
        return bool(self.job_thread and self.job_thread.is_alive())

    def start_generation(self, model_name: str, instrumental: str | None = None) -> GenerationStartResult:
        if not self.selected_audio:
            return GenerationStartResult(False, "Select an audio file first.")
        if self.is_running():
            return GenerationStartResult(False, "Generation is already in progress.")
        if instrumental is not None and not instrumental.strip():
            return GenerationStartResult(False, "Paste a YouTube URL or choose an instrumental file.")
        if instrumental is None and self.selected_audio.lower().endswith(".json"):
            return GenerationStartResult(False, "Use External instrumental for an existing project.")

        model = model_name.strip() or "htdemucs"
        audio_path = self.selected_audio
        job_config = deepcopy(self.cfg)

        def worker() -> None:
            try:
                if instrumental is None:
                    project_dir = generate_karaoke(audio_path, job_config, self.log_queue.put, model_name=model)
                else:
                    project_dir = generate_alternative(
                        audio_path, instrumental.strip(), job_config, self.log_queue.put, model
                    )
                self.last_project_dir = project_dir
                self.log_queue.put(f"__DONE__::{project_dir}")
            except Exception as exc:
                self.log_queue.put(f"__ERROR__::{exc}")

        self.job_thread = threading.Thread(target=worker, daemon=True, name="karaoke-generation")
        self.job_thread.start()
        return GenerationStartResult(True, "Generating karaoke...")

