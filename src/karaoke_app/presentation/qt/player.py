"""Karaoke playback in the main Qt window."""
from html import escape
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QLabel, QSizePolicy, QSlider, QVBoxLayout, QWidget,
)

from karaoke_app.application.services.timing_editor import display_time
from karaoke_app.infrastructure.media.player import load_recording
from karaoke_app.infrastructure.media.retiming import find_reference
from .forms import AUDIO, PROJECT, button, row


def caption_at(lines, seconds):
    index = next((i for i, line in enumerate(lines) if line["end"] > seconds), len(lines)-1)
    line = lines[index]
    words = []
    for word in line["words"]:
        text = escape(word["word"])
        if word["start"] <= seconds < word["end"]:
            text = f'<font color="#ffdb30">{text}</font>'
        words.append(text)
    current = " ".join(words) or escape(line["text"])
    following = escape(lines[index+1]["text"]) if index+1 < len(lines) else ""
    return index, f'<b>{current}</b><br><small>{following}</small>'


class PlayerPage(QWidget):
    selected = Signal(object)

    def __init__(self, jobs, open_editor, refresh):
        super().__init__()
        self.jobs = jobs
        self.refresh = refresh
        self.path = None
        self.lines = []
        self.media = QMediaPlayer(self)
        self.pending_position = None
        self.audio_path = None
        self.media.mediaStatusChanged.connect(self.loaded)
        self.audio = QAudioOutput(self)
        self.media.setAudioOutput(self.audio)
        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        layout.addWidget(QLabel("Player", objectName="title"))
        self.projects = QComboBox()
        self.projects.setPlaceholderText("Select a project")
        self.projects.activated.connect(lambda i: self.load_project(self.projects.itemData(i)))
        self.edit = button("Edit timings", lambda: open_editor(self.path, self.index))
        self.retime = button("Recalculate timings", self.recalculate)
        header = row(self.projects, button("Open project…", self.browse), self.edit, self.retime)
        header.setStretch(0, 1)
        layout.addLayout(header)
        self.caption = QLabel("Choose a project to start", objectName="stage")
        self.caption.setAlignment(Qt.AlignCenter)
        self.caption.setWordWrap(True)
        self.caption.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        layout.addWidget(self.caption, 1)
        self.seek = QSlider(Qt.Horizontal)
        self.seek.setRange(0, 0)
        self.seek.actionTriggered.connect(lambda _: self.media.setPosition(self.seek.sliderPosition()))
        layout.addWidget(self.seek)
        self.play = button("▶  Play", self.toggle, True)
        self.play.setShortcut("Space")
        self.stop = button("■  Stop", self.media.stop)
        self.clock = QLabel("00:00 / 00:00")
        volume = QSlider(Qt.Horizontal)
        volume.setRange(0, 100)
        volume.setValue(100)
        volume.setMaximumWidth(180)
        volume.valueChanged.connect(lambda value: self.audio.setVolume(value / 100))
        controls = row(self.play, self.stop, self.clock)
        controls.addStretch()
        controls.addWidget(QLabel("Volume"))
        controls.addWidget(volume)
        layout.addLayout(controls)
        self.status = QLabel(wordWrap=True)
        self.status.setTextFormat(Qt.PlainText)
        layout.addWidget(self.status)
        self.media.playbackStateChanged.connect(self.state_changed)
        self.media.positionChanged.connect(self.position)
        self.media.durationChanged.connect(self.duration)
        self.media.errorOccurred.connect(lambda: self.status.setText(self.media.errorString()))
        self.set_loaded(False)

    def set_loaded(self, loaded):
        self.retime.setEnabled(loaded and not self.jobs.retiming)
        for control in (self.play, self.stop, self.seek, self.edit):
            control.setEnabled(loaded)

    def set_projects(self, paths):
        self.projects.clear()
        for path in sorted(paths, key=lambda p: p.parent.parent.name.casefold()):
            self.projects.addItem(path.parent.parent.name, path)
        self.select_path()

    def select_path(self):
        if self.path is None:
            self.projects.setCurrentIndex(-1)
            return
        for i in range(self.projects.count()):
            if self.projects.itemData(i) == self.path:
                self.projects.setCurrentIndex(i)
                return
        self.projects.addItem(self.path.parent.parent.name, self.path)
        self.projects.setCurrentIndex(self.projects.count()-1)

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open project", self.jobs.service.cfg.output_dir, PROJECT)
        if path:
            self.load_project(Path(path))

    def clear_project(self, *, removed=False):
        self.media.setSource(QUrl())
        self.audio_path = None
        self.lines = []
        self.path = None
        self.pending_position = None
        self.clock.setText("00:00 / 00:00")
        self.seek.setValue(0)
        self.select_path()
        self.set_loaded(False)
        self.caption.setText("Choose a project to start" if removed else "Recording unavailable")
        if removed:
            self.status.clear()

    def load_project(self, path):
        path = Path(path).resolve()
        try:
            lines, audio = load_recording(path)
        except Exception as exc:
            self.select_path()
            self.status.setText(str(exc))
            return False
        self.media.stop()
        self.pending_position = None
        self.path, self.lines = path, lines
        self.select_path()
        self.status.setText(str(path))
        if self.audio_path != audio:
            self.media.setSource(QUrl())
            self.audio_path = audio
        if self.isVisible():
            self.prepare_audio()
        self.set_loaded(True)
        self.duration(self.media.duration())
        self.selected.emit(path)
        return True

    def resume_at(self, ms):
        if self.media.source().isEmpty() or self.media.mediaStatus() == QMediaPlayer.LoadingMedia:
            self.pending_position = ms
        else:
            self.media.setPosition(ms)

    def loaded(self, status):
        if status == QMediaPlayer.LoadedMedia and self.pending_position is not None:
            ms, self.pending_position = self.pending_position, None
            self.media.setPosition(ms)

    def toggle(self):
        if self.media.isPlaying():
            self.media.pause()
        else:
            self.media.play()

    def state_changed(self, state):
        self.play.setText("Ⅱ  Pause" if state == QMediaPlayer.PlayingState else "▶  Play")

    def duration(self, ms):
        self.seek.setMaximum(ms)
        self.position(self.media.position())

    def position(self, ms):
        if not self.lines:
            return
        if not self.seek.isSliderDown():
            self.seek.setValue(ms)
        self.clock.setText(display_time(ms/1000)[:-4] + " / " + display_time(self.seek.maximum()/1000)[:-4])
        self.index, caption = caption_at(self.lines, ms/1000)
        if self.caption.text() != caption:
            self.caption.setText(caption)

    def prepare_audio(self):
        if self.audio_path and self.media.source().isEmpty():
            self.media.setSource(QUrl.fromLocalFile(str(self.audio_path)))

    def showEvent(self, event):
        super().showEvent(event)
        self.prepare_audio()

    def hideEvent(self, event):
        if self.media.isPlaying():
            self.media.pause()
        super().hideEvent(event)

    def recalculate(self):
        if self.jobs.active:
            self.status.setText("Wait for the current generation job to finish.")
            return
        try:
            reference = find_reference(self.path)
            if not reference:
                name, _ = QFileDialog.getOpenFileName(self, "Choose original song with vocals",
                                                       str(self.path.parent.parent), AUDIO)
                if not name:
                    return
                reference = Path(name)
            self.jobs.retime(self, reference)
        except Exception as exc:
            self.status.setText(str(exc))

    def retiming_finished(self, result):
        self.retime.setEnabled(True)
        if not result.project:
            self.status.setText(result.error)
            return
        self.refresh()
        if self.path == result.source and self.isVisible():
            if not self.load_project(result.project / "transcript/karaoke.words.json"):
                return
        self.status.setText(f"Retimed with {result.method} · {result.project}")
