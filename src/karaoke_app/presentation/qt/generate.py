from pathlib import Path
from queue import Empty, Queue

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QLineEdit, QPlainTextEdit, QProgressBar, QRadioButton

from karaoke_app.infrastructure.components import MEDIA, YOUTUBE
from karaoke_app.infrastructure.portable_runtime import CPU
from .components import ensure_tools
from karaoke_app.application.services.generation_service import GenerationService, GenerationStartResult, PairUpdate, RetimingResult
from karaoke_app.infrastructure.desktop import record_event
from karaoke_app.infrastructure.media.instrumental import SongPair, youtube_url
from karaoke_app.infrastructure.media.pipeline import PipelineError
from .forms import AUDIO, PROJECT, FileField, Page, button, check, combo, open_local, row, section


class GenerationJobs:
    """Serialize generation and timing recalculation on the shared service."""
    def __init__(self, cfg, completed):
        self.queue = Queue()
        self.service = GenerationService(cfg, self.queue)
        self.completed = completed
        self.active = None
        self.cancelling = False
        self.retiming = False
        self.timer = QTimer()
        self.timer.timeout.connect(self.poll)

    def start(self, page):
        if self.active:
            page.status.setText("Another generation job is running.")
            return
        try:
            result = page.submit(self.service)
        except (ValueError, OSError, PipelineError) as exc:
            page.status.setText(str(exc))
            return
        page.status.setText(result.message)
        if not result.started:
            return
        self.active = page
        self.auto_open = page.destination.currentText() if page.auto.isChecked() else None
        page.log.clear()
        page.bar.setRange(0, 0)
        page.inputs.setEnabled(False)
        page.create.setEnabled(False)
        page.cancel.setEnabled(True)
        page.open.setEnabled(False)
        page.play.setEnabled(False)
        page.folder.setEnabled(False)
        self.timer.start(100)

    def retime(self, page, reference):
        if self.active:
            page.status.setText("Wait for the current generation job to finish.")
            return
        path = page.path
        if not ensure_tools(page, (MEDIA, CPU)) or page.path != path:
            return
        result = self.service.start_retiming(path, reference)
        page.status.setText(result.message)
        if result.started:
            page.retime.setVisible(False)
            page.cancel.setVisible(True)
            page.cancel.setEnabled(True)
            self.active = page
            self.retiming = True
            self.timer.start(100)

    def cancel(self):
        if self.active and self.service.cancel():
            self.cancelling = True
            self.active.cancel.setEnabled(False)
            self.active.status.setText("Cancelling and cleaning up temporary files...")

    def poll(self):
        page = self.active
        for _ in range(100):
            try:
                event = self.queue.get_nowait()
            except Empty:
                return
            if self.retiming:
                if isinstance(event, RetimingResult):
                    self.timer.stop()
                    self.active = None
                    self.retiming = False
                    self.cancelling = False
                    page.cancel.setVisible(False)
                    page.retime.setVisible(True)
                    self.log_result("retiming", event)
                    page.retiming_finished(event)
                    return
                elif not self.cancelling:
                    page.status.setText(str(event))
            elif isinstance(event, PairUpdate):
                if self.cancelling and not (event.cancelled or event.error or event.project):
                    continue
                page.bar.setRange(0, 100)
                page.bar.setValue(event.percent)
                page.status.setText(event.message)
                if event.project or event.error or event.cancelled:
                    self.finish(event)
                    return
            elif not self.cancelling:
                page.log.appendPlainText(event)

    @staticmethod
    def log_result(operation, event):
        outcome = "cancelled" if event.cancelled else "completed" if event.project else "failed"
        record_event(operation, outcome)

    def finish(self, event):
        self.log_result("generation", event)
        project, message = event.project, event.message
        self.cancelling = False
        self.timer.stop()
        page = self.active
        self.active = None
        page.inputs.setEnabled(True)
        page.create.setEnabled(True)
        page.cancel.setEnabled(False)
        page.bar.setRange(0, 100)
        page.bar.setValue(100 if project else 0)
        if event.cancelled:
            page.log.appendPlainText(message)
            return
        if not project:
            page.status.setText("Generation failed. " + message)
            page.log.appendPlainText(message)
            return
        page.project = project
        page.status.setText(f"Saved to {project}")
        page.open.setEnabled(True)
        page.play.setEnabled(True)
        page.folder.setEnabled(True)
        self.completed(page, self.auto_open)


def project_file(value):
    path = Path(value)
    if path.is_dir():
        path = path / "transcript/karaoke.words.json"
    if path.name.lower() != "karaoke.words.json" or not path.is_file():
        raise ValueError("Choose a project folder or its transcript/karaoke.words.json file.")
    return path.resolve()


def recording(value, label):
    if "://" in value:
        return youtube_url(value)
    path = Path(value)
    if not path.is_file() or path.suffix.lower() not in {
        ".wav", ".mp3", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".webm"
    }:
        raise ValueError(f"{label} needs a local audio file or a YouTube video URL.")
    return str(path.resolve())


class NewProjectPage(Page):
    def __init__(self, jobs, open_project, open_player):
        super().__init__("New Project", "Choose a recording or reuse the timings of an existing project.")
        self.inputs, self.form = section("Source")
        self.inputs.setMaximumWidth(1050)
        self.content.addWidget(self.inputs)
        self.original = FileField("Drop a song, project folder or YouTube link", AUDIO + ";;" + PROJECT, paste=True)
        self.title = QLineEdit(placeholderText="Use the lyrics or recording name")
        self.remove_vocals = QRadioButton("Remove vocals automatically")
        self.external = QRadioButton("Use external instrumental")
        self.remove_vocals.setChecked(True)
        self.instrumental = FileField("Instrumental recording or YouTube URL", paste=True)
        self.sync = check("Automatic synchronization")
        self.lyric_mode = combo(["Auto transcription", "Text file", "Paste lyrics"])
        self.lyrics = FileField("UTF-8 text file", "Lyrics (*.txt)")
        self.pasted = QPlainTextEdit(placeholderText="Paste lyrics here, one line per row.")
        self.pasted.setMaximumHeight(160)
        self.language = combo("Auto en ru uk de fr es it pt ja ko zh".split(), editable=True)
        self.language.setToolTip("Forced Alignment supports en, ru, de, es, fr and it. Other languages use Whisper.")
        self.model = combo(["htdemucs", "mdx_extra"], editable=True)
        self.advanced = check("Advanced settings", False)
        self.auto = check("Open when ready")
        self.destination = combo(["Editor", "Player"])
        self.auto.toggled.connect(self.destination.setEnabled)
        self.form.addRow("Original song", self.original)
        self.form.addRow("Project name", self.title)
        sources = row(self.remove_vocals, self.external)
        sources.addStretch()
        self.form.addRow("Backing track", sources)
        self.form.addRow("Instrumental", self.instrumental)
        self.form.addRow(self.sync)
        self.form.addRow("Lyrics", self.lyric_mode)
        self.form.addRow("Lyrics file", self.lyrics)
        self.form.addRow(self.pasted)
        self.form.addRow("Song language", self.language)
        self.form.addRow(self.advanced)
        self.form.addRow("Demucs model", self.model)
        self.form.addRow(self.auto, self.destination)

        self.create = button("Create karaoke", lambda: jobs.start(self), True)
        self.cancel = button("Cancel", jobs.cancel)
        self.cancel.setEnabled(False)
        self.open = button("Open in editor", lambda: open_project(self.transcript))
        self.play = button("Open in player", lambda: open_player(self.transcript))
        self.play.setEnabled(False)
        self.folder = button("Open output folder", lambda: open_local(self, self.project))
        self.open.setEnabled(False)
        self.folder.setEnabled(False)
        actions = row(self.create, self.cancel, self.open, self.play, self.folder)
        actions.addStretch()
        self.content.addLayout(actions)
        self.bar = QProgressBar(value=0)
        self.bar.setMaximumWidth(1050)
        self.content.addWidget(self.bar)
        self.content.addWidget(self.status)
        self.details = check("Show technical details", False)
        self.content.addWidget(self.details)
        self.log = QPlainTextEdit(readOnly=True, placeholderText="Processing details will appear here.")
        self.log.setMaximumBlockCount(2000)
        self.log.hide()
        self.details.toggled.connect(self.log.setVisible)
        self.content.addWidget(self.log)
        self.content.addStretch()
        self.matched = ""
        self.project_mode = False
        self.external_before_project = False
        self.defaults(jobs.service.cfg)
        self.external.toggled.connect(self.update_source)
        self.advanced.toggled.connect(self.update_source)
        self.lyric_mode.currentIndexChanged.connect(self.update_source)
        self.original.edit.textChanged.connect(self.source_changed)
        self.update_source()

    @property
    def transcript(self):
        return self.project / "transcript/karaoke.words.json"

    def defaults(self, cfg):
        self.model.setCurrentText(cfg.demucs_model)
        self.language.setCurrentText("Auto" if cfg.language == "auto" else cfg.language)

    def update_source(self):
        external = self.external.isChecked()
        for widget in (self.instrumental, self.sync):
            self.form.setRowVisible(widget, external)
        for widget in (self.title, self.lyric_mode, self.language, self.advanced):
            self.form.setRowVisible(widget, not self.project_mode)
        self.form.setRowVisible(self.lyrics, not self.project_mode and self.lyric_mode.currentIndex() == 1)
        self.form.setRowVisible(self.pasted, not self.project_mode and self.lyric_mode.currentIndex() == 2)
        self.form.setRowVisible(self.model, not self.project_mode and self.advanced.isChecked())

    def source_changed(self):
        source = self.original.value()
        local = bool(source) and "://" not in source
        path = Path(source)
        project = local and (path.suffix.lower() == ".json" or path.is_dir())
        if project != self.project_mode:
            self.project_mode = project
            if project:
                self.external_before_project = self.external.isChecked()
                self.external.setChecked(True)
            elif not self.external_before_project:
                self.remove_vocals.setChecked(True)
            self.remove_vocals.setEnabled(not project)
            self.model.setEnabled(not project)
            self.update_source()
        if project or self.lyric_mode.currentIndex() == 2:
            return
        if self.lyrics.value() and self.lyrics.value() != self.matched:
            return
        candidate = path.with_suffix(".txt") if local and path.is_file() else None
        self.matched = str(candidate) if candidate and candidate.is_file() else ""
        self.lyrics.edit.setText(self.matched)
        self.lyric_mode.setCurrentIndex(1 if self.matched else 0)

    def submit(self, service):
        source = self.original.value()
        external = self.external.isChecked()
        backing = recording(self.instrumental.value(), "External instrumental") if external else None
        sync = external and self.sync.isChecked()
        online = "://" in source or "://" in (backing or "")
        tools = (MEDIA, *YOUTUBE) if online else (MEDIA,)
        if self.project_mode:
            path = project_file(source)
            if not ensure_tools(self, (*tools, CPU) if sync else tools):
                return GenerationStartResult(False, "Setup cancelled. No job started.")
            service.set_audio(str(path))
            return service.start_generation("", backing, synchronize=sync)
        source = recording(source, "Original song")
        lyrics = None
        pasted = None
        if self.lyric_mode.currentIndex() == 1:
            lyrics = Path(self.lyrics.value())
            if lyrics.suffix.lower() != ".txt" or not lyrics.is_file():
                raise ValueError("Choose a UTF-8 lyrics file (.txt).")
        elif self.lyric_mode.currentIndex() == 2:
            pasted = self.pasted.toPlainText()
            if not pasted.strip():
                raise ValueError("Paste lyrics or choose Auto transcription.")
        pair = SongPair(source, backing, lyrics, self.language.currentText().strip().lower() or "auto",
                        sync, pasted_lyrics=pasted, title=self.title.text().strip())
        model = self.model.currentText()
        if not ensure_tools(self, (*tools, CPU)):
            return GenerationStartResult(False, "Setup cancelled. No job started.")
        return service.start_pair(pair, model)
