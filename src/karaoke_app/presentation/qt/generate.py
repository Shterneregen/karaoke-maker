from pathlib import Path
from queue import Empty, Queue

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QPlainTextEdit, QProgressBar, QRadioButton

from karaoke_app.application.services.generation_service import GenerationService, PairUpdate, RetimingResult
from karaoke_app.infrastructure.media.instrumental import SongPair
from .forms import AUDIO, PROJECT, FileField, Page, button, check, combo, open_local, row, section


class GenerationJobs:
    """Serialize generation and timing recalculation on the shared service."""
    def __init__(self, cfg, completed):
        self.queue = Queue()
        self.service = GenerationService(cfg, self.queue)
        self.completed = completed
        self.active = None
        self.retiming = False
        self.timer = QTimer()
        self.timer.timeout.connect(self.poll)

    def start(self, page):
        if self.active:
            page.status.setText("Another generation job is running.")
            return
        result = page.submit(self.service)
        page.status.setText(result.message)
        if not result.started:
            return
        self.active = page
        self.auto_open = page.auto.isChecked()
        page.log.clear()
        page.bar.setRange(0, 0)
        page.inputs.setEnabled(False)
        page.create.setEnabled(False)
        page.open.setEnabled(False)
        page.folder.setEnabled(False)
        self.timer.start(100)

    def retime(self, page, reference):
        if self.active:
            page.status.setText("Wait for the current generation job to finish.")
            return
        result = self.service.start_retiming(page.path, reference)
        page.status.setText(result.message)
        if result.started:
            page.retime.setEnabled(False)
            self.active = page
            self.retiming = True
            self.timer.start(100)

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
                    page.retiming_finished(event)
                    return
                page.status.setText(str(event))
            elif isinstance(event, PairUpdate):
                page.bar.setRange(0, 100)
                page.bar.setValue(event.percent)
                page.status.setText(event.message)
                if event.project or event.error:
                    self.finish(event.project, event.message)
                    return
            elif event.startswith("__DONE__::"):
                self.finish(Path(event.split("::", 1)[1]), "")
                return
            elif event.startswith("__ERROR__::"):
                self.finish(None, event.split("::", 1)[1])
                return
            else:
                page.log.appendPlainText(event)

    def finish(self, project, message):
        self.timer.stop()
        page = self.active
        self.active = None
        page.inputs.setEnabled(True)
        page.create.setEnabled(True)
        page.bar.setRange(0, 100)
        page.bar.setValue(100 if project else 0)
        if not project:
            page.status.setText("Generation failed. " + message)
            page.log.appendPlainText(message)
            return
        page.project = project
        page.status.setText(f"Saved to {project}")
        page.open.setEnabled(True)
        page.folder.setEnabled(True)
        self.completed(page, self.auto_open)


class GenerationPage(Page):
    def __init__(self, title, description, jobs, open_project):
        super().__init__(title, description)
        self.inputs, self.form = section("Recordings")
        self.content.addWidget(self.inputs)
        self.auto = check("Open in editor when ready")
        self.create = button("Create karaoke", lambda: jobs.start(self), True)
        self.open = button("Open in editor", lambda: open_project(self.transcript))
        self.folder = button("Open output folder", lambda: open_local(self, self.project))
        self.open.setEnabled(False)
        self.folder.setEnabled(False)
        self.content.addLayout(row(self.create, self.open, self.folder))
        self.bar = QProgressBar()
        self.bar.setValue(0)
        self.content.addWidget(self.bar)
        self.content.addWidget(self.status)
        self.log = QPlainTextEdit(readOnly=True, placeholderText="Processing details will appear here.")
        self.log.setMaximumBlockCount(2000)
        self.content.addWidget(self.log, 1)

    @property
    def transcript(self):
        return self.project / "transcript/karaoke.words.json"


class GeneratePage(GenerationPage):
    def __init__(self, jobs, open_project):
        super().__init__("Generate", "Use a local recording. Put a matching .txt file next to the song "
                         "to use your own lyrics.", jobs, open_project)
        self.audio = FileField("Drop a song or karaoke.words.json here", AUDIO + ";;" + PROJECT)
        self.model = combo(["htdemucs", "mdx_extra"], jobs.service.cfg.demucs_model, True)
        self.external = check("Use an external instrumental", False)
        self.backing = FileField("Instrumental file or YouTube URL", paste=True)
        self.form.addRow("Reference", self.audio)
        self.form.addRow("Demucs model", self.model)
        self.form.addRow(self.external)
        self.form.addRow("Instrumental", self.backing)
        self.form.addRow(self.auto)
        self.external.toggled.connect(lambda on: self.form.setRowVisible(self.backing, on))
        self.form.setRowVisible(self.backing, False)
        self.audio.edit.textChanged.connect(self.mode)

    def mode(self):
        project = self.audio.value().lower().endswith(".json")
        if project:
            self.external.setChecked(True)
        self.external.setEnabled(not project)
        self.model.setEnabled(not project)

    def submit(self, service):
        service.set_audio(self.audio.value())
        return service.start_generation(self.model.currentText(),
                                        self.backing.value() if self.external.isChecked() else None)


class YouTubePage(GenerationPage):
    def __init__(self, jobs, open_project):
        super().__init__("YouTube", "Start with a YouTube link or local recording and a UTF-8 lyrics file.",
                         jobs, open_project)
        self.original = FileField("Original song with vocals or YouTube URL", paste=True)
        self.remove_vocals = QRadioButton("Remove vocals automatically")
        self.external = QRadioButton("Use external instrumental")
        self.remove_vocals.setChecked(True)
        self.instrumental = FileField("Instrumental recording or YouTube URL", paste=True)
        self.lyrics = FileField("UTF-8 text file", "Lyrics (*.txt)")
        self.language = combo("Auto en ru uk de fr es it pt ja ko zh".split(), editable=True)
        self.sync = check("Automatic synchronization")
        self.form.addRow("Original song", self.original)
        self.form.addRow("Backing track", row(self.remove_vocals, self.external))
        self.form.addRow("Instrumental", self.instrumental)
        self.form.addRow("Lyrics", self.lyrics)
        self.form.addRow("Song language", self.language)
        self.form.addRow(self.sync)
        self.form.addRow(self.auto)
        self.external.toggled.connect(self.update_source)
        self.update_source(False)
        self.original.edit.textChanged.connect(self.match_lyrics)
        self.matched = ""

    def update_source(self, external):
        self.form.setRowVisible(self.instrumental, external)
        self.form.setRowVisible(self.sync, external)

    def match_lyrics(self):
        if self.lyrics.value() and self.lyrics.value() != self.matched:
            return
        self.matched = ""
        source = self.original.value()
        if source and "://" not in source and Path(source).is_file():
            candidate = Path(source).with_suffix(".txt")
            if candidate.is_file():
                self.matched = str(candidate)
        self.lyrics.edit.setText(self.matched)

    def submit(self, service):
        external = self.external.isChecked()
        pair = SongPair(self.original.value(), self.instrumental.value() if external else None,
                        Path(self.lyrics.value()), self.language.currentText().strip().lower() or "auto",
                        external and self.sync.isChecked())
        return service.start_pair(pair)
