"""Karaoke playback in the main Qt window."""
from bisect import bisect_right
from dataclasses import replace
from pathlib import Path
from time import monotonic

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QShortcut
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QLabel, QSizePolicy, QSlider, QVBoxLayout, QWidget,
)

from karaoke_app.application.services.timing_editor import display_time
from karaoke_app.infrastructure.media.player import load_recording
from karaoke_app.infrastructure.media.retiming import find_reference
from karaoke_app.infrastructure.media.video import VideoOptions
from .audience import AudienceWindow
from .design_canvas import DesignCanvas
from .forms import AUDIO, PROJECT, button, row
from .mixer import Mixer


class PlayerPage(QWidget):
    selected = Signal(object)

    def __init__(self, jobs, open_editor, refresh, video_options=VideoOptions):
        super().__init__()
        self.jobs = jobs
        self.refresh = refresh
        self.video_options = video_options
        self.path = None
        self.lines = []
        self.media = QMediaPlayer(self)
        self.pending_position = None
        self.audio_path = None
        self.media.mediaStatusChanged.connect(self.loaded)
        self.audio = QAudioOutput(self)
        self.media.setAudioOutput(self.audio)
        self.single = self.media
        self.animation = QTimer(self)
        self.animation.setTimerType(Qt.PreciseTimer)
        self.animation.setInterval(16)
        self.animation.timeout.connect(self.animate)
        self.mixer = Mixer(self.audio)
        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        heading = row(QLabel("Player", objectName="title"))
        heading.addStretch()
        self.displays = QComboBox()
        self.displays.setToolTip("Choose the screen for the karaoke window")
        self.fullscreen = button("Full screen  F11", self.toggle_screen)
        self.fullscreen.setShortcut("F11")
        heading.addWidget(QLabel("Output display", objectName="detail"))
        heading.addWidget(self.displays)
        heading.addWidget(self.fullscreen)
        layout.addLayout(heading)
        self.projects = QComboBox()
        self.projects.setPlaceholderText("Select a project")
        self.projects.activated.connect(lambda i: self.load_project(self.projects.itemData(i)))
        self.edit = button("Edit timings", lambda: open_editor(self.path, self.index))
        self.retime = button("Recalculate timings", self.recalculate)
        self.cancel = button("Cancel recalculation", jobs.cancel)
        self.cancel.setVisible(False)
        header = row(self.projects, button("Open project…", self.browse), self.edit, self.retime, self.cancel)
        header.setStretch(0, 1)
        layout.addLayout(header)
        self.placeholder = QLabel("Choose a project to start", objectName="stage")
        self.placeholder.setAlignment(Qt.AlignCenter)
        self.placeholder.setWordWrap(True)
        self.placeholder.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        layout.addWidget(self.placeholder, 1)
        self.caption = DesignCanvas(monitor=True)
        layout.addWidget(self.caption, 1)
        self.seek = QSlider(Qt.Horizontal)
        self.seek.setRange(0, 0)
        self.seek.actionTriggered.connect(lambda _: self.resume_at(self.seek.sliderPosition()))
        layout.addWidget(self.seek)
        self.play = button("▶  Play", self.toggle, True)
        self.play.setShortcut("Space")
        self.stop = button("■  Stop", lambda: self.media.stop())
        self.clock = QLabel("00:00 / 00:00")
        controls = row(self.play, self.stop, self.clock)
        controls.addSpacing(20)
        controls.addWidget(self.mixer, 1)
        layout.addLayout(controls)
        self.status = QLabel(wordWrap=True)
        self.status.setTextFormat(Qt.PlainText)
        layout.addWidget(self.status)
        self.audience = AudienceWindow(self)
        self.audience.closed.connect(self.screen_closed)
        self.escape = QShortcut("Esc", self)
        self.escape.activated.connect(self.audience.close)
        self.escape.setEnabled(False)
        app = QApplication.instance()
        app.screenAdded.connect(self.refresh_displays)
        app.screenRemoved.connect(self.screen_removed)
        self.refresh_displays()
        self.media.playbackStateChanged.connect(self.state_changed)
        self.media.positionChanged.connect(self.position)
        self.media.durationChanged.connect(self.duration)
        self.single.errorOccurred.connect(lambda: self.status.setText(self.single.errorString()))
        self.mixer.transport.playbackStateChanged.connect(self.state_changed)
        self.mixer.transport.positionChanged.connect(self.position)
        self.mixer.transport.failed.connect(self.status.setText)
        self.set_loaded(False)

    def set_loaded(self, loaded):
        self.caption.setVisible(loaded)
        self.placeholder.setVisible(not loaded)
        self.retime.setEnabled(loaded and not self.jobs.retiming)
        for control in (self.play, self.stop, self.seek, self.edit, self.fullscreen):
            control.setEnabled(loaded)

    def refresh_displays(self):
        previous = self.displays.currentData()
        self.displays.clear()
        screens = QApplication.screens()
        for index, screen in enumerate(screens, 1):
            size = screen.size()
            label = f"{index}  ·  {screen.name()}  ({size.width()} × {size.height()})"
            self.displays.addItem(label, screen)
        preferred = previous if previous in screens else self.window().screen()
        if preferred in screens:
            self.displays.setCurrentIndex(screens.index(preferred))
        self.displays.setEnabled(len(screens) > 1 and not self.audience.target)

    def screen_removed(self, screen):
        if screen is self.audience.target:
            self.audience.close()
            self.status.setText("Output display disconnected. Select a display and press F11 to resume full screen.")
        self.refresh_displays()

    def toggle_screen(self):
        if self.audience.target:
            self.audience.close()
        elif self.path and self.displays.currentData():
            self.status.setText(str(self.path))
            self.audience.present(self.displays.currentData())
            if self.audience.target is None:
                self.refresh_displays()
                self.status.setText("Output display unavailable. Select another display.")
                return
            self.fullscreen.setText("Exit full screen  F11")
            self.displays.setEnabled(False)
            self.escape.setEnabled(True)

    def screen_closed(self):
        self.fullscreen.setText("Full screen  F11")
        self.escape.setEnabled(False)
        self.refresh_displays()

    def skip(self, delta):
        self.resume_at(max(0, min(self.media.duration(), self.media.position()+delta)))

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
        self.audience.close()
        self.mixer.reset()
        self.media = self.single
        self.media.setSource(QUrl())
        self.audio_path = None
        self.lines = []
        self.path = None
        self.pending_position = None
        self.clock.setText("00:00 / 00:00")
        self.seek.setValue(0)
        self.select_path()
        self.set_loaded(False)
        self.caption.set_lines([], 1)
        self.placeholder.setText("Choose a project to start" if removed else "Recording unavailable")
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
        self.refresh_style()
        self.caption.set_lines(lines, lines[-1]["end"])
        paired = self.mixer.configure(path, audio)
        self.select_path()
        self.status.setText(str(path))
        if self.audio_path != audio or paired:
            self.single.setSource(QUrl())
        self.media = self.mixer.transport if paired else self.single
        self.audio_path = audio
        if self.isVisible():
            self.prepare_audio()
        self.set_loaded(True)
        self.duration(self.media.duration())
        self.selected.emit(path)
        if self.audience.target:
            self.audience.load_project()
        return True

    def resume_at(self, ms):
        if self.media is self.single and (self.single.source().isEmpty()
                                          or self.single.mediaStatus() == QMediaPlayer.LoadingMedia):
            self.pending_position = ms
        else:
            self.media.setPosition(ms)
            if self.audience.target:
                self.audience.sync(ms, True)

    def loaded(self, status):
        if status == QMediaPlayer.LoadedMedia and self.pending_position is not None:
            ms, self.pending_position = self.pending_position, None
            self.resume_at(ms)

    def toggle(self):
        if self.media.isPlaying():
            self.media.pause()
        else:
            self.media.play()

    def state_changed(self, state):
        if self.media is self.single and state == QMediaPlayer.PlayingState:
            self.position(self.single.position())
            self.animation.start()
        else:
            self.animation.stop()
        self.play.setText("Ⅱ  Pause" if state == QMediaPlayer.PlayingState else "▶  Play")
        if self.audience.target:
            self.audience.sync(self.media.position(), True)

    def duration(self, ms):
        self.seek.setMaximum(ms)
        if self.audience.target:
            self.audience.stage.duration = max(.001, ms/1000)
        self.position(self.media.position())

    def position(self, ms):
        if not self.lines:
            return
        if not self.seek.isSliderDown():
            self.seek.setValue(ms)
        self.clock.setText(display_time(ms/1000)[:-4] + " / " + display_time(self.seek.maximum()/1000)[:-4])
        self.position_ms, self.position_stamp = ms, monotonic()
        self.display_lyrics(ms)

    def animate(self):
        # Interpolate sparse single-track player updates. The mixer already ticks every 12 ms.
        if self.lines and self.single.mediaStatus() == QMediaPlayer.BufferedMedia:
            elapsed = min(100, round((monotonic() - self.position_stamp)*1000))
            self.display_lyrics(min(self.single.duration(), self.position_ms + elapsed))

    def display_lyrics(self, ms):
        self.caption.time = ms / 1000
        self.index = min(len(self.lines)-1, bisect_right(self.caption.ends, self.caption.time))
        self.caption.update()
        if self.audience.target:
            self.audience.sync(ms)

    def refresh_style(self):
        options = self.video_options()
        self.caption.options = replace(options, appearance=replace(options.appearance, position="Center"))
        self.caption.update()

    def prepare_audio(self):
        if self.audio_path and self.media is self.single and self.single.source().isEmpty():
            self.media.setSource(QUrl.fromLocalFile(str(self.audio_path)))

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh_style()
        self.refresh_displays()
        self.prepare_audio()

    def hideEvent(self, event):
        self.audience.close()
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
        self.retime.setEnabled(bool(self.path))
        if result.cancelled:
            self.status.setText("Timing recalculation cancelled.")
            return
        if not result.project:
            self.status.setText(result.error)
            return
        self.refresh()
        if self.path == result.source and self.isVisible():
            if not self.load_project(result.project / "transcript/karaoke.words.json"):
                return
        self.status.setText(f"Retimed with {result.method} · {result.project}")
