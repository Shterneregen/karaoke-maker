from __future__ import annotations

import threading
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from queue import Queue

from karaoke_app.core.config import AppConfig
from karaoke_app.core.helpers import read_json
from karaoke_app.infrastructure.media.generation_job import GenerationJob
from karaoke_app.infrastructure.media.instrumental import SongPair, generate_alternative, generate_pair
from karaoke_app.infrastructure.media.pipeline import generate_karaoke
from karaoke_app.infrastructure.media.retiming import recalculate


@dataclass
class RetimingResult:
    source: Path
    project: Path | None = None
    error: str = ""
    method: str = ""
    cancelled: bool = False


@dataclass
class PairUpdate:
    percent: int
    message: str
    project: Path | None = None
    error: bool = False
    cancelled: bool = False


@dataclass
class GenerationStartResult:
    started: bool
    message: str


class GenerationService:
    """Run karaoke generation in a background thread."""

    def __init__(self, cfg: AppConfig, log_queue: Queue[str | PairUpdate | RetimingResult]) -> None:
        self.cfg = cfg
        self.log_queue = log_queue
        self.selected_audio: str | None = None
        self.last_project_dir: Path | None = None
        self.job: GenerationJob | None = None
        self.job_thread: threading.Thread | None = None

    def set_audio(self, path: str) -> None:
        self.selected_audio = path

    def is_running(self) -> bool:
        return bool(self.job_thread and self.job_thread.is_alive())

    def cancel(self) -> bool:
        return bool(self.job and self.job.cancel())

    def _start(self, cfg, run, name, message, source=None):
        job = self.job = GenerationJob(cfg.output_dir)

        def worker():
            try:
                with job.scope():
                    project = run()
                    if source is not None:
                        method = read_json(project / "transcript/karaoke.words.json")["alignment_method"]
                        event = RetimingResult(source, project, method=method)
                    else:
                        event = PairUpdate(100, "Ready", project)
            except Exception as exc:
                event = (RetimingResult(source, error=str(exc)) if source is not None
                         else PairUpdate(0, str(exc), error=True))
            if job.finish():
                event = (RetimingResult(source, cancelled=True) if source is not None
                         else PairUpdate(0, "Generation cancelled.", cancelled=True))
            if event.project:
                self.last_project_dir = event.project
            self.log_queue.put(event)

        self.job_thread = threading.Thread(target=worker, daemon=True, name=name)
        self.job_thread.start()
        return GenerationStartResult(True, message)

    def start_retiming(self, source: Path, reference: Path) -> GenerationStartResult:
        if self.is_running():
            return GenerationStartResult(False, "Generation is already in progress.")
        if not source:
            return GenerationStartResult(False, "Open a project first.")
        cfg = deepcopy(self.cfg)
        return self._start(cfg, lambda: recalculate(source, cfg, self.log_queue.put, reference),
                           "karaoke-retiming", "Recalculating timings...", source)

    def start_pair(self, pair: SongPair, model_name: str = "") -> GenerationStartResult:
        if self.is_running():
            return GenerationStartResult(False, "Generation is already in progress.")
        if not pair.original.strip():
            return GenerationStartResult(False, "Choose an original song or paste a YouTube URL.")
        if pair.lyrics is not None and not pair.lyrics.is_file():
            return GenerationStartResult(False, "Choose a lyrics file.")
        if pair.instrumental is not None and not pair.instrumental.strip():
            return GenerationStartResult(False, "Paste a YouTube URL or choose an instrumental file.")
        cfg = deepcopy(self.cfg)
        cfg.demucs_model = model_name.strip() or cfg.demucs_model

        def progress(percent: int, message: str) -> None:
            self.log_queue.put(PairUpdate(percent, message))

        return self._start(cfg, lambda: generate_pair(pair, cfg, self.log_queue.put, progress),
                           "youtube-karaoke", "Checking files and links")

    def start_generation(self, model_name: str, instrumental: str | None = None, *,
                         synchronize: bool = True) -> GenerationStartResult:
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

        def generate():
            if instrumental is None:
                return generate_karaoke(audio_path, job_config, self.log_queue.put, model_name=model)
            return generate_alternative(audio_path, instrumental.strip(), job_config, self.log_queue.put,
                                        model, synchronize=synchronize)

        return self._start(job_config, generate, "karaoke-generation", "Generating karaoke...")
