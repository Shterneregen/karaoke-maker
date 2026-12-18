"""Live karaoke styling. The controls are shared with the Export page."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import wave
from time import monotonic

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QFont, QImage
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoSink
from PySide6.QtWidgets import (
    QHBoxLayout, QInputDialog, QLabel, QMessageBox, QScrollArea, QSlider,
    QVBoxLayout, QWidget,
)

from karaoke_app.application.services.timing_editor import display_time
from karaoke_app.core.config import APP_DIR
from karaoke_app.core.design import TemplateStore, VideoStyle
from karaoke_app.infrastructure.media.fragment import convert_time, timing_maps
from karaoke_app.infrastructure.media.instrumental import youtube_url
from karaoke_app.infrastructure.media.player import load_recording
from .design_canvas import DesignCanvas
from .forms import button, combo, row
from .timeline import envelope


def sample_lines():
    lines = []
    for i, text in enumerate(("Sing along with me", "Let the music play", "One more song tonight")):
        start = 3 + i*4
        words = [{"word": token, "start": start+j, "end": start+j+1}
                 for j, token in enumerate(text.split())]
        lines.append({"start": start, "end": start+4, "text": text, "words": words})
    return lines


class DesignPage(QWidget):
    def __init__(self, export, navigate):
        super().__init__()
        self.setObjectName("workflow")
        self.export = export
        self.store = TemplateStore()
        self.path = None
        self.demo_playing = False
        self.position_stamp = monotonic()
        self.video_pending = self.audio_pending = False
        self.audio_path = None
        self.maps = []
        self.wave_job = None
        self.wave_pool = ThreadPoolExecutor(max_workers=1)
        self.player = QMediaPlayer(self)
        self.sound = QAudioOutput(self)
        self.player.setAudioOutput(self.sound)
        self.video = QMediaPlayer(self)
        self.sink = QVideoSink(self)
        self.video.setVideoSink(self.sink)
        self.sink.videoFrameChanged.connect(self.frame, Qt.QueuedConnection)
        self.video.mediaStatusChanged.connect(self.video_ready, Qt.QueuedConnection)
        self.player.mediaStatusChanged.connect(self.audio_ready)
        self.player.errorOccurred.connect(lambda: self.note.setText(self.player.errorString()))
        self.video.errorOccurred.connect(lambda: self.note.setText(self.video.errorString()))
        self.player.positionChanged.connect(self.audio_position)
        self.player.playbackStateChanged.connect(self.playback)
        self.tick = QTimer(self)
        self.tick.setInterval(33)
        self.tick.timeout.connect(self.animate)
        self.reload = QTimer(self)
        self.reload.setSingleShot(True)
        self.reload.timeout.connect(self.load_background)

        layout = QVBoxLayout(self)
        header = row(QLabel("Design", objectName="title"))
        self.title = QLabel(objectName="active")
        self.title.setMinimumWidth(1)
        self.title.setTextFormat(Qt.PlainText)
        header.addWidget(self.title, 1)
        header.addWidget(button("Export  →", navigate, True))
        layout.addLayout(header)
        self.templates = combo([])
        self.templates.setPlaceholderText("Choose a template…")
        self.templates.activated.connect(self.apply_template)
        self.update_button = button("Update", lambda: self.save_template(True))
        self.delete_button = button("Delete", self.delete_template)
        bar = row(QLabel("My templates"), self.templates, button("Save as…", self.save_template),
                  self.update_button, self.delete_button)
        bar.setStretch(1, 1)
        layout.addLayout(bar)
        body = QHBoxLayout()
        body.setSpacing(14)
        layout.addLayout(body, 1)
        left = QVBoxLayout()
        body.addLayout(left, 1)
        self.canvas = DesignCanvas()
        self.canvas.moved.connect(self.drag_text)
        left.addWidget(self.canvas, 1)
        self.seek = QSlider(Qt.Horizontal)
        self.seek.actionTriggered.connect(lambda _: self.jump(self.seek.sliderPosition()))
        left.addWidget(self.seek)
        self.play = button("▶  Play", self.toggle, True)
        self.play.setShortcut("Space")
        self.clock = QLabel()
        self.volume = QSlider(Qt.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(80)
        self.volume.setMaximumWidth(105)
        self.sound.setVolume(.8)
        self.volume.valueChanged.connect(lambda value: self.sound.setVolume(value/100))
        transport = row(self.play, self.clock, button("First lyric", self.first_lyric))
        transport.addStretch()
        transport.addWidget(QLabel("Volume", objectName="detail"))
        transport.addWidget(self.volume)
        left.addLayout(transport)
        left.addWidget(QLabel("Drag on the preview to position the lyrics.", objectName="detail"))
        self.note = QLabel(objectName="detail", wordWrap=True)
        self.note.setTextFormat(Qt.PlainText)
        left.addWidget(self.note)
        self.media_slot = QVBoxLayout()
        left.addLayout(self.media_slot)
        scroll = QScrollArea()
        scroll.setFixedWidth(444)
        scroll.setWidgetResizable(True)
        panel = QWidget()
        self.appearance_slot = QVBoxLayout(panel)
        self.appearance_slot.setContentsMargins(0, 0, 0, 0)
        self.appearance_slot.addStretch()
        scroll.setWidget(panel)
        body.addWidget(scroll)
        export.appearance_changed.connect(self.repaint_style)
        export.source.currentTextChanged.connect(self.background_changed)
        export.location.edit.textChanged.connect(self.background_changed)
        export.sync.toggled.connect(self.background_changed)
        export.audio.edit.editingFinished.connect(self.refresh_audio)
        export.audio.edit.textChanged.connect(self.audio_changed)
        self.audio_delay = QTimer(self)
        self.audio_delay.setSingleShot(True)
        self.audio_delay.timeout.connect(self.refresh_audio)

    def mount(self, here):
        target = self if here else self.export
        target.media_slot.addWidget(self.export.media_controls)
        target.appearance_slot.insertWidget(0, self.export.lyrics)
        self.export.media_controls.show()
        self.export.lyrics.show()

    def showEvent(self, event):
        super().showEvent(event)
        self.mount(True)
        self.open_preview()

    def open_preview(self):
        self.note.clear()
        self.refresh_templates(self.templates.currentText())
        self.path = self.export.path
        self.title.setText(self.path.parent.parent.name if self.path else "Sample lyrics")
        self.audio_path = None
        self.track = None
        self.maps = []
        try:
            if self.path:
                lines, audio = load_recording(self.path)
                with wave.open(str(audio)) as track:
                    duration = track.getnframes()/track.getframerate()
                self.track = audio
            else:
                lines, duration = sample_lines(), 15
        except (ValueError, KeyError, TypeError, OSError, EOFError, wave.Error) as exc:
            self.title.setText("Sample lyrics")
            self.note.setText(f"Cannot load project audio. {exc}")
            lines, duration = sample_lines(), 15
        self.canvas.set_lines(lines, duration)
        self.seek.setRange(0, round(duration*1000))
        self.repaint_style()
        self.first_lyric()
        self.refresh_audio()
        self.load_background()
        self.tick.start()

    def hideEvent(self, event):
        self.release()
        self.mount(False)
        super().hideEvent(event)

    def release(self):
        self.video_pending = self.audio_pending = False
        for timer in (self.tick, self.reload, self.audio_delay):
            timer.stop()
        self.demo_playing = False
        self.player.stop()
        self.video.stop()
        self.player.setSource(QUrl())
        self.video.setSource(QUrl())
        self.canvas.frame = None
        self.canvas.samples = []
        if self.wave_job:
            self.wave_job.cancel()
            self.wave_job = None
        self.play.setText("▶  Play")

    def audio_changed(self):
        if self.isVisible():
            self.audio_delay.start(300)

    def refresh_audio(self):
        if not self.isVisible():
            return
        custom = self.export.audio.value()
        path = Path(custom).resolve() if custom and self.track else self.track
        if self.audio_path == path:
            return
        self.audio_path = path
        self.audio_pending = True
        self.canvas.samples = []
        self.wave_job = None
        self.player.setSource(QUrl.fromLocalFile(str(path)))
        self.background_changed()

    def audio_ready(self, status):
        if status == QMediaPlayer.LoadedMedia and self.audio_pending:
            self.audio_pending = False
            self.player.setPosition(self.seek.value())

    def video_ready(self, status):
        if status == QMediaPlayer.LoadedMedia and self.isVisible() and self.video_pending:
            self.video_pending = False
            if not self.playing():
                self.video.pause()
            self.sync_video(True)

    def background_changed(self):
        if self.isVisible():
            self.reload.start(150)

    def load_background(self):
        self.reload.stop()
        self.video_pending = False
        self.video.setSource(QUrl())
        self.canvas.frame = None
        self.maps = []
        self.repaint_style()
        opts = self.canvas.options
        if self.track:
            self.note.clear()
        try:
            if opts.source == "Visualizer":
                self.note.setText("Waveform approximation. Export renders the frequency spectrum.")
                if self.audio_path and not self.wave_job and not self.canvas.samples:
                    self.wave_job = self.wave_pool.submit(envelope, self.audio_path)
            elif opts.source == "Image":
                image = QImage(opts.location)
                if image.isNull():
                    raise ValueError("Choose a background image.")
                self.canvas.frame = image
            elif opts.source == "Local video" or "YouTube" in opts.source:
                clip = Path(opts.location)
                if "YouTube" in opts.source:
                    video_id = youtube_url(opts.location).split("v=")[-1]
                    clip = APP_DIR / "downloads/youtube" / video_id / "video.mp4"
                    if not clip.is_file():
                        raise ValueError("Video not cached. Run Preview 12 s in Export to download it. Showing a gradient.")
                if not clip.is_file():
                    raise ValueError("Choose a local video.")
                if opts.synchronize and self.path:
                    self.maps = timing_maps(self.path.parent.parent / "alignment")
                self.video_pending = True
                self.video.setSource(QUrl.fromLocalFile(str(clip.resolve())))
        except (OSError, ValueError, RuntimeError, TypeError) as exc:
            self.note.setText(str(exc))
        self.canvas.update()

    def frame(self, frame):
        if self.isVisible() and not self.video.source().isEmpty() and frame.isValid():
            self.canvas.frame = frame.toImage()
            self.canvas.update()

    def repaint_style(self):
        if self.isVisible():
            self.canvas.options = self.export.options()
            self.canvas.update()

    def drag_text(self, x, y):
        self.export.position.setCurrentText("Custom")
        self.export.horizontal.setValue(x)
        self.export.vertical.setValue(y)

    def first_lyric(self):
        line = self.canvas.lines[0]
        self.jump(round((line["start"] + min(.45, (line["end"]-line["start"])/2))*1000))

    def jump(self, ms):
        self.position_stamp = monotonic()
        self.position(ms)
        if self.audio_path:
            self.player.setPosition(ms)
        self.sync_video(True)

    def position(self, ms):
        self.canvas.time = ms/1000
        if not self.seek.isSliderDown():
            self.seek.setValue(ms)
        self.clock.setText(display_time(ms/1000)[:-4] + " / " + display_time(self.canvas.duration)[:-4])
        self.canvas.update()

    def audio_position(self, ms):
        if self.isVisible() and self.audio_path and self.player.mediaStatus() != QMediaPlayer.LoadingMedia:
            self.position_stamp = monotonic()
            self.position(ms)

    def toggle(self):
        if self.seek.value() >= self.seek.maximum():
            self.jump(0)
        if self.audio_path:
            self.player.pause() if self.player.isPlaying() else self.player.play()
        else:
            self.demo_playing = not self.demo_playing
            self.playback()

    def playing(self):
        return self.player.isPlaying() if self.audio_path else self.demo_playing

    def playback(self):
        self.position_stamp = monotonic()
        self.play.setText("Ⅱ  Pause" if self.playing() else "▶  Play")
        self.sync_video(True)

    def sync_video(self, force=False):
        if self.video_pending or self.video.source().isEmpty():
            return
        ms = max(0, round(convert_time(self.canvas.time, self.maps)*1000))
        if self.video.duration() and ms >= self.video.duration():
            if self.video.isPlaying():
                self.video.pause()
            return
        if force or abs(ms-self.video.position()) > 120:
            self.video.setPosition(ms)
        if self.playing() and not self.video.isPlaying():
            self.video.play()
        elif not self.playing() and self.video.isPlaying():
            self.video.pause()

    def animate(self):
        if self.wave_job and self.wave_job.done():
            job, self.wave_job = self.wave_job, None
            if not job.exception():
                self.canvas.samples = job.result()
                self.canvas.update()
        if self.playing():
            if not self.audio_path:
                self.position((self.seek.value()+33) % self.seek.maximum())
            elif self.player.mediaStatus() == QMediaPlayer.BufferedMedia:
                # Interpolate between sparse backend updates without running ahead during a stall.
                elapsed = min(100, round((monotonic()-self.position_stamp)*1000))
                self.position(min(self.seek.maximum(), self.player.position()+elapsed))
            self.sync_video()

    def refresh_templates(self, current=""):
        self.templates.clear()
        try:
            self.templates.addItems(sorted(self.store.read(), key=str.casefold))
        except (OSError, ValueError) as exc:
            self.note.setText(str(exc))
        self.templates.setCurrentIndex(self.templates.findText(current))
        self.update_button.setEnabled(self.templates.currentIndex() >= 0)
        self.delete_button.setEnabled(self.templates.currentIndex() >= 0)

    def save_template(self, update=False):
        name = self.templates.currentText()
        if not update:
            name, ok = QInputDialog.getText(self, "Save template", "Template name")
            if not ok:
                return
        try:
            self.store.save(name, VideoStyle.from_options(self.export.options()), overwrite=update)
            self.refresh_templates(name.strip())
        except FileExistsError:
            QMessageBox.warning(self, "Save template", "Name already in use. Select the template and click Update.")
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Save template", str(exc))

    def delete_template(self):
        name = self.templates.currentText()
        if QMessageBox.question(self, "Delete template", f"Delete “{name}”?",
                                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel) != QMessageBox.Yes:
            return
        try:
            self.store.delete(name)
            self.refresh_templates()
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Delete template", str(exc))

    def apply_template(self):
        try:
            style = self.store.load(self.templates.currentText())
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "Template", str(exc))
            self.refresh_templates()
            return
        a, export = style.appearance, self.export
        export.font_box.setCurrentFont(QFont(a.font))
        export.size_box.setValue(a.size)
        export.position.setCurrentText(a.position)
        export.horizontal.setValue(a.horizontal)
        export.vertical.setValue(a.vertical)
        export.mode.setCurrentText(a.mode)
        export.stroke.setValue(a.stroke)
        export.shadow.setValue(a.shadow)
        export.next_line.setChecked(a.next_line)
        export.countdown.setChecked(a.countdown)
        export.show_progress.setChecked(a.progress)
        export.dark.setValue(style.darken)
        for key, value in zip(export.swatches, (a.text, a.highlight, a.outline, style.background)):
            export.color(key, value)
        if style.source:
            export.source.setCurrentText(style.source)
        self.update_button.setEnabled(True)
        self.delete_button.setEnabled(True)
