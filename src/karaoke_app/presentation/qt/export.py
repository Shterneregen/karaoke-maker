from pathlib import Path
from threading import Event, Thread

from PySide6.QtCore import Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QColorDialog, QFileDialog, QFontComboBox, QLabel, QProgressBar, QSpinBox, QVBoxLayout, QWidget,
)

from karaoke_app.core.subtitles import Appearance
from karaoke_app.infrastructure.media.video import VideoOptions, export_video, project_links
from .forms import PROJECT, FileField, Page, button, check, combo, open_local, row, section


PALETTES = {
    "Gold": ("#FFFFFF", "#FFDC55", "#080A10", "#10162E"),
    "Ice": ("#F2F9FF", "#64EEFF", "#031B33", "#0A2947"),
    "Neon": ("#FFF0FC", "#FC79D8", "#140720", "#281139"),
}


class ExportPage(Page):
    selected = Signal(object)
    progress = Signal(int, str)
    finished = Signal(object, str)

    def __init__(self, output, open_project):
        super().__init__("Export", "Render a 12-second preview, save subtitles or create a karaoke video.")
        self.output = output
        self.path = None
        self.links = {}
        self.busy = False
        self.cancel = Event()
        self.progress.connect(self.update_progress)
        self.finished.connect(self.finish)

        self.controls = QWidget()
        self.content.addWidget(self.controls)
        layout = QVBoxLayout(self.controls)
        layout.setContentsMargins(0, 0, 0, 0)
        self.project = QLabel("Choose a karaoke project")
        self.project.setMinimumWidth(1)
        self.edit = button("Open in editor", lambda: open_project(self.path))
        self.edit.setEnabled(False)
        header = row(button("Open project…", self.browse), self.project, self.edit)
        header.setStretch(1, 1)
        layout.addLayout(header)
        media, form = section("Video and audio")
        layout.addWidget(media)
        self.source = combo(["Gradient", "Solid color", "Visualizer", "Original YouTube",
                             "Instrumental YouTube", "Custom YouTube", "Local video", "Image"])
        self.location = FileField("Background file or YouTube URL")
        self.sync = check("Synchronize the clip to the instrumental using the timing map", False)
        self.audio = FileField("Project instrumental")
        form.addRow("Background", row(self.source, self.location))
        form.addRow("Audio track", row(self.audio, button("Reset", self.audio.edit.clear)))
        form.addRow(self.sync)
        self.source.currentTextChanged.connect(self.change_source)
        self.change_source()

        lyrics, style = section("Lyrics")
        encoding, video = section("Encoding")
        layout.addLayout(row(lyrics, encoding))
        self.font_box = QFontComboBox()
        self.font_box.setCurrentFont(QFont("Segoe UI"))
        self.size_box = QSpinBox(minimum=24, maximum=120, value=72)
        self.position = combo(["Bottom", "Center", "Top"])
        self.mode = combo(["Progressive", "Word", "Line", "Classic"])
        style.addRow("Font", self.font_box)
        style.addRow("Size at 1080p", self.size_box)
        style.addRow("Position", self.position)
        style.addRow("Highlight", self.mode)
        self.next_line = check("Next line")
        self.countdown = check("Countdown")
        self.show_progress = check("Progress bar")
        style.addRow(row(self.next_line, self.countdown, self.show_progress))
        self.resolution = combo([480, 720, 1080], 1080)
        self.fps = combo([24, 25, 30, 60], 30)
        self.encoder = combo(["Auto", "NVENC", "CPU"])
        self.quality = combo(["High", "Balanced", "Compact"])
        self.dark = QSpinBox(minimum=0, maximum=100, value=35, suffix=" %")
        video.addRow("Resolution (p)", self.resolution)
        video.addRow("Frame rate", self.fps)
        video.addRow("Encoder", self.encoder)
        video.addRow("Quality", self.quality)
        video.addRow("Darken", self.dark)

        self.colors = {}
        self.swatches = {name: button(name, lambda key=name: self.pick_color(key))
                         for name in ("Text", "Highlight", "Outline", "Background")}
        self.preset("Gold")
        palette = row(*self.swatches.values())
        palette.addStretch()
        palette.addWidget(QLabel("Presets"))
        for name in PALETTES:
            palette.addWidget(button(name, lambda key=name: self.preset(key)))
        layout.addLayout(palette)
        layout.addLayout(row(button("Preview 12 s", lambda: self.start("Preview")),
                             button("Export ASS", lambda: self.start("ASS")),
                             button("Export MP4", lambda: self.start("MP4"), True)))
        self.bar = QProgressBar(value=0)
        self.stop = button("Cancel", self.stop_job)
        self.stop.setEnabled(False)
        self.folder = button("Open export folder", lambda: open_local(self, self.result.parent))
        self.folder.setEnabled(False)
        self.content.addLayout(row(self.bar, self.stop, self.folder))
        self.content.addWidget(self.status)
        self.status.setVisible(False)
        self.content.setSpacing(8)
        layout.setSpacing(8)

    def color(self, key, value):
        self.colors[key] = value
        ink = "black" if QColor(value).lightness() > 140 else "white"
        self.swatches[key].setStyleSheet(f"background:{value};color:{ink}")

    def pick_color(self, key):
        selected = QColorDialog.getColor(QColor(self.colors[key]), self, key)
        if selected.isValid():
            self.color(key, selected.name())

    def preset(self, name):
        for key, value in zip(self.swatches, PALETTES[name]):
            self.color(key, value)

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open project", str(self.output), PROJECT)
        if path:
            self.load_project(Path(path))

    def clear_project(self):
        self.path = None
        self.links = {}
        self.edit.setEnabled(False)
        self.project.setText("Choose a karaoke project")
        self.project.setToolTip("")
        self.folder.setEnabled(False)
        self.audio.edit.clear()
        self.source.setCurrentText("Gradient")
        self.change_source()
        self.bar.setValue(0)

    def load_project(self, path):
        if self.busy:
            return False
        path = Path(path).resolve()
        try:
            self.links = project_links(path)
        except (ValueError, OSError, AttributeError) as exc:
            self.path = None
            self.project.setText("Choose a karaoke project")
            self.edit.setEnabled(False)
            self.message(str(exc))
            return False
        self.path = path
        self.edit.setEnabled(True)
        self.project.setText(path.parent.parent.name)
        self.project.setToolTip(str(path))
        self.folder.setEnabled(False)
        self.bar.setValue(0)
        self.audio.edit.clear()
        self.source.setCurrentText("Original YouTube" if "Original YouTube" in self.links else "Gradient")
        self.change_source()
        self.selected.emit(path)
        return True

    def change_source(self):
        name = self.source.currentText()
        youtube = "YouTube" in name
        self.location.setEnabled(youtube or name in ("Image", "Local video"))
        self.location.paste.setVisible(youtube)
        self.location.browse.setVisible(not youtube)
        self.location.filters = ("Image (*.png *.jpg *.jpeg *.bmp)" if name == "Image"
                                 else "Video (*.mp4 *.mkv *.webm *.mov *.avi)")
        self.location.edit.setText(self.links.get(name, ""))
        mapped = bool(self.path and (self.path.parent.parent / "alignment/time_mapping.json").is_file())
        self.sync.setEnabled(mapped and (youtube or name == "Local video"))
        self.sync.setChecked(mapped and name == "Original YouTube")
        self.message("No timing map. The original video timeline will be used."
                     if name == "Original YouTube" and not mapped else "")

    def message(self, text):
        self.status.setText(text)
        self.status.setVisible(bool(text))
        if text:
            self.ensureWidgetVisible(self.status)

    def options(self):
        appearance = Appearance(
            font=self.font_box.currentFont().family(), size=self.size_box.value(),
            text=self.colors["Text"], highlight=self.colors["Highlight"], outline=self.colors["Outline"],
            position=self.position.currentText(), mode=self.mode.currentText(),
            next_line=self.next_line.isChecked(), countdown=self.countdown.isChecked(),
            progress=self.show_progress.isChecked(),
        )
        return VideoOptions(
            source=self.source.currentText(), location=self.location.value(),
            background=self.colors["Background"], darken=self.dark.value(),
            synchronize=self.sync.isChecked(), height=int(self.resolution.currentText()),
            fps=int(self.fps.currentText()), encoder=self.encoder.currentText(),
            quality=self.quality.currentText(), appearance=appearance, custom_audio=self.audio.value(),
        )

    def start(self, action):
        if self.busy:
            return
        if not self.path:
            self.message("Open a karaoke project first.")
            return
        path, options = self.path, self.options()
        if action != "ASS" and self.location.isEnabled() and not options.location:
            self.message("Choose a background file or paste a YouTube URL.")
            return
        self.busy = True
        self.cancel.clear()
        self.controls.setEnabled(False)
        self.stop.setEnabled(action != "ASS")
        self.folder.setEnabled(False)
        self.update_progress(0, "Preparing export…")

        def work():
            try:
                result = export_video(path, options, action, self.progress.emit, self.cancel.is_set)
            except Exception as exc:
                self.finished.emit(None, str(exc))
            else:
                self.finished.emit(result, action)

        Thread(target=work, name="qt-video-export", daemon=True).start()

    def update_progress(self, value, text):
        self.bar.setValue(value)
        if not self.cancel.is_set():
            self.message(text)

    def stop_job(self):
        self.cancel.set()
        self.stop.setEnabled(False)
        self.message("Cancelling export…")

    def finish(self, result, message):
        self.busy = False
        self.controls.setEnabled(True)
        self.stop.setEnabled(False)
        if result is None:
            self.message(message)
            self.bar.setValue(0)
            return
        self.result = result
        self.folder.setEnabled(True)
        self.bar.setValue(100)
        self.message(f"Saved to {result}")
        if message == "Preview" and self.isVisible():
            open_local(self, result)
