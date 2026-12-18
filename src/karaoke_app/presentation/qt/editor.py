from concurrent.futures import ThreadPoolExecutor
import wave

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoSink
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel,
    QListWidget, QMessageBox, QSizePolicy, QSlider, QVBoxLayout, QWidget,
)

from karaoke_app.application.services.timing_editor import TimingEditor, display_time
from karaoke_app.core.config import APP_DIR
from karaoke_app.infrastructure.media.player import load_recording
from karaoke_app.infrastructure.media.video import project_links
from .timeline import Timeline, envelope
from .forms import button
from .player import caption_at


def cached_clip(path):
    try:
        link = project_links(path).get("Original YouTube")
    except (OSError, ValueError, AttributeError):
        return None
    if link:
        clip = APP_DIR / "downloads/youtube" / link.split("=")[-1] / "video.mp4"
        if clip.is_file():
            return clip


class Editor(QWidget):
    saved = Signal(object)

    def __init__(self, path, output, open_export, back):
        super().__init__()
        self.path, self.output, self.open_export = path, output, open_export
        lines, self.audio = load_recording(path)
        with wave.open(str(self.audio)) as f:
            self.model = TimingEditor(lines, f.getnframes()/f.getframerate())
        self.player = QMediaPlayer(self)
        self.sound = QAudioOutput(self)
        self.player.setAudioOutput(self.sound)
        self.video = QMediaPlayer(self)
        self.sink = QVideoSink(self)
        self.video.setVideoSink(self.sink)
        self.until = None

        layout = QVBoxLayout(self)
        header = QHBoxLayout()
        layout.addLayout(header)
        self.back_button = button("←  Projects", back)
        header.addWidget(self.back_button)
        self.title = QLabel(path.parent.parent.name)
        self.title.setMinimumWidth(1)
        header.addWidget(self.title, 1)
        self.undo = button("↶  Undo", self.revert)
        self.undo.setShortcut("Ctrl+Z")
        header.addWidget(self.undo)
        self.save_button = button("Save copy", self.save)
        self.save_button.setShortcut("Ctrl+S")
        header.addWidget(self.save_button)
        header.addWidget(button("Export MP4", self.export, True))

        body = QHBoxLayout()
        layout.addLayout(body, 3)
        self.lyrics = QListWidget()
        self.lyrics.setWordWrap(True)
        self.lyrics.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.lyrics.itemClicked.connect(lambda item: self.select(self.lyrics.row(item)))
        body.addWidget(self.lyrics, 3)
        center = QVBoxLayout()
        body.addLayout(center, 7)
        self.screen = QLabel()
        self.screen.setMinimumSize(300, 160)
        self.screen.setAlignment(Qt.AlignCenter)
        self.screen.setObjectName("screen")
        self.screen.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        center.addWidget(self.screen, 1)
        overlay = QVBoxLayout(self.screen)
        overlay.addStretch()
        self.caption = QLabel()
        self.caption.setWordWrap(True)
        self.caption.setAlignment(Qt.AlignCenter)
        self.caption.setObjectName("caption")
        overlay.addWidget(self.caption)
        # Convert frames on the UI thread after the decoder releases its locks.
        self.sink.videoFrameChanged.connect(self.frame, Qt.QueuedConnection)
        self.scrub = QSlider(Qt.Horizontal)
        self.scrub.setRange(0, round(self.model.duration*1000))
        self.scrub.actionTriggered.connect(lambda _: self.seek(self.scrub.sliderPosition()/1000))
        center.addWidget(self.scrub)
        controls = QHBoxLayout()
        center.addLayout(controls)
        self.play = button("▶", self.toggle, True)
        self.play.setShortcut("Space")
        controls.addWidget(self.play)
        self.clock = QLabel()
        controls.addWidget(self.clock)
        volume = QSlider(Qt.Horizontal)
        volume.setRange(0, 100)
        volume.setValue(100)
        volume.valueChanged.connect(lambda v: self.sound.setVolume(v/100))
        controls.addWidget(volume)

        inspector = QFormLayout()
        body.addLayout(inspector, 3)
        inspector.addRow(QLabel("Timing"))
        self.choice = QComboBox()
        self.choice.activated.connect(lambda j: self.select(self.index, j-1 if j else None))
        inspector.addRow(self.choice)
        self.start, self.end = QDoubleSpinBox(), QDoubleSpinBox()
        for label, box in (("Start", self.start), ("End", self.end)):
            box.setDecimals(3)
            box.setRange(0, self.model.duration)
            box.setSingleStep(.01)
            box.setSuffix(" s")
            inspector.addRow(label, box)
        self.adjust = QCheckBox("Adjust neighbors")
        self.adjust.setChecked(True)
        inspector.addRow(self.adjust)
        inspector.addRow(button("Apply timing", lambda: self.change(self.start.value(), self.end.value()), True))
        inspector.addRow(button("▶  Preview selection", self.preview))
        self.timeline = Timeline(self.model)
        self.timeline.selected.connect(self.select)
        self.timeline.seek.connect(self.seek)
        self.timeline.changed.connect(self.change)
        tools = QHBoxLayout()
        layout.addLayout(tools)
        self.status = QLabel("Timeline")
        tools.addWidget(self.status, 1)
        tools.addWidget(QLabel("Zoom"))
        zoom = QSlider(Qt.Horizontal)
        zoom.setRange(2, 60)
        zoom.setValue(50)
        zoom.setMaximumWidth(185)
        zoom.valueChanged.connect(lambda value: self.timeline.zoom(62-value))
        tools.addWidget(zoom)
        layout.addWidget(self.timeline, 2)

        self.refresh()
        self.initial_position = None
        self.select(0)
        self.player.positionChanged.connect(self.update_position)
        self.player.playbackStateChanged.connect(self.sync)
        self.player.errorOccurred.connect(lambda: self.status.setText(self.player.errorString()))
        self.play.setEnabled(False)
        self.player.mediaStatusChanged.connect(self.loaded)
        self.player.setSource(QUrl.fromLocalFile(str(self.audio)))
        # Avoid starting the video decoder for brief visits on the way to export.
        self.video_start = QTimer(self)
        self.video_start.setSingleShot(True)
        self.video_start.timeout.connect(self.start_video)
        self.video_start.start(350)
        self.pool = ThreadPoolExecutor(max_workers=2)
        vocals = next((path.parent.parent / "stems").rglob("vocals.wav"), None)
        tracks = {"Vocals": vocals}
        if vocals != self.audio:
            tracks["Music"] = self.audio
        self.jobs = {k: self.pool.submit(envelope, v) for k, v in tracks.items() if v}
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(100)

    def start_video(self):
        clip = cached_clip(self.path)
        if clip:
            self.video.mediaStatusChanged.connect(self.video_ready)
            self.video.setSource(QUrl.fromLocalFile(str(clip)))

    def video_ready(self, status):
        if status == QMediaPlayer.LoadedMedia:
            self.video.mediaStatusChanged.disconnect(self.video_ready)
            self.sync(self.player.playbackState())

    def poll(self):
        for label, job in list(self.jobs.items()):
            if job.done():
                del self.jobs[label]
                if job.exception():
                    self.status.setText("Waveform unavailable. Check FFmpeg.")
                else:
                    self.timeline.tracks[label] = job.result()
                    self.timeline.update()
        if not self.jobs:
            self.timer.stop()
            self.pool.shutdown(wait=False)

    def frame(self, frame):
        if not frame.isValid():
            return
        if self.video.isPlaying() and frame.startTime() >= 0 and self.video.position() - frame.startTime()/1000 > 250:
            return
        image = frame.toImage().scaled(self.screen.size(), Qt.KeepAspectRatioByExpanding)
        self.screen.setPixmap(QPixmap.fromImage(image))

    def restore_position(self, ms):
        self.initial_position = ms/1000
        index, _ = caption_at(self.model.lines, self.initial_position)
        self.select(index)
        self.seek(self.initial_position)

    def loaded(self, status):
        if status == QMediaPlayer.LoadedMedia:
            self.player.mediaStatusChanged.disconnect(self.loaded)
            self.play.setEnabled(True)
            self.seek(self.start.value() if self.initial_position is None else self.initial_position)

    def sync(self, state):
        playing = state == QMediaPlayer.PlayingState
        self.play.setText("Ⅱ" if playing else "▶")
        if not self.video.source().isEmpty():
            if abs(self.video.position() - self.player.position()) > 120:
                self.video.setPosition(self.player.position())
            if playing:
                self.video.play()
            else:
                self.video.pause()

    def toggle(self):
        self.until = None
        if self.player.isPlaying():
            self.player.pause()
        else:
            self.player.play()

    def seek(self, t):
        self.until = None
        ms = round(t*1000)
        self.player.setPosition(ms)
        if not self.video.source().isEmpty():
            self.video.setPosition(ms)
        self.update_position(ms)

    def update_position(self, ms):
        if self.until is not None and ms >= self.until:
            self.until = None
            self.player.pause()
        if not self.scrub.isSliderDown():
            self.scrub.setValue(ms)
        t = ms/1000
        self.clock.setText(display_time(t) + " / " + display_time(self.model.duration)[:-4])
        self.timeline.follow(t)
        i, caption = caption_at(self.model.lines, t)
        self.lyrics.setCurrentRow(i)
        self.caption.setText(caption)

    def refresh(self):
        self.lyrics.clear()
        for line in self.model.lines:
            self.lyrics.addItem(display_time(line["start"])[:-4] + "    " + line["text"])
        self.undo.setEnabled(bool(self.model.history))
        self.save_button.setEnabled(bool(self.model.history))

    def select(self, index, word=None):
        self.player.pause()
        self.index, self.word = index, word
        self.timeline.selection = index, word
        line = self.model.lines[index]
        self.choice.clear()
        self.choice.addItem("Entire line")
        self.choice.addItems([w["word"] for w in line["words"]])
        self.choice.setCurrentIndex(0 if word is None else word+1)
        item = line if word is None else line["words"][word]
        self.start.setValue(item["start"])
        self.end.setValue(item["end"])
        self.seek(item["start"])

    def preview(self):
        self.seek(self.start.value())
        self.until = round(self.end.value()*1000)
        self.player.play()

    def change(self, start, end):
        try:
            self.model.change(self.index, self.word, start, end, self.adjust.isChecked())
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.status.setText("Timeline")
        self.refresh()
        self.select(self.index, self.word)

    def revert(self):
        selection = self.model.undo()
        self.refresh()
        self.select(*selection)

    def save(self):
        try:
            project = self.model.save(self.path, self.audio, self.output)
        except Exception as exc:
            QMessageBox.warning(self, "Save copy", str(exc))
            return False
        self.path = project / "transcript/karaoke.words.json"
        self.title.setText(project.name)
        self.model.history.clear()
        self.refresh()
        self.status.setText("Saved " + project.name)
        self.saved.emit(self.path)
        return True

    def export(self):
        if self.model.history and not self.save():
            return
        self.player.pause()
        self.open_export(self.path)

    def leave(self):
        if self.model.history:
            choice = QMessageBox.question(self, "Unsaved timings", "Save changes to a new project?",
                                          QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
            if choice == QMessageBox.Cancel or (choice == QMessageBox.Save and not self.save()):
                return False
        self.timer.stop()
        self.video_start.stop()
        self.pool.shutdown(wait=False, cancel_futures=True)
        # Stop decoder callbacks before tearing down the preview and switching pages.
        self.player.playbackStateChanged.disconnect(self.sync)
        self.player.positionChanged.disconnect(self.update_position)
        self.sink.videoFrameChanged.disconnect(self.frame)
        self.video.setVideoSink(None)
        self.video.setSource(QUrl())
        self.player.setSource(QUrl())
        return True
