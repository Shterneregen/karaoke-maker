"""Local YouTube library and single-recording downloads."""
from datetime import datetime

from PySide6.QtCore import QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon, QPixmap
from PySide6.QtWidgets import QFormLayout
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QHeaderView, QLabel, QLineEdit, QPlainTextEdit,
                               QMessageBox, QScrollArea, QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from karaoke_app.application.services import media_library as media
from karaoke_app.core import config
from karaoke_app.infrastructure import components, network, storage, youtube_tools
from karaoke_app.infrastructure.media import local_import
from karaoke_app.infrastructure.media.generation_job import GenerationJob
from .components import ensure_tools
from .forms import FileField, button, check, combo, open_local, row, style_tabs
from .storage import size_text


def duration(info):
    seconds = info.get("duration")
    if isinstance(seconds, int) and 0 < seconds <= 600:
        return f"{seconds // 60:02}:{seconds % 60:02}"
    return "-"


def thumbnail(data, width):
    image = QPixmap()
    if data and image.loadFromData(data):
        return image.scaled(width, width * 9 // 16, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return image


class MediaLibrary(QWidget):
    progress = Signal(str)
    diagnostics_requested = Signal()

    def __init__(self, pool, allowed, sidebar):
        super().__init__()
        self.pool, self.allowed, self.sidebar = pool, allowed, sidebar
        self.job = self.details = None
        self.setAcceptDrops(True)
        self.paused = False
        self.records = []
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        layout = QVBoxLayout(self)
        new = button("+ Download", self.open_center, True)
        self.add_local = button("+ Import", self.import_files)
        header = row(QLabel("Media Library", objectName="title"), self.add_local, new)
        header.setStretch(0, 1)
        layout.addLayout(header)
        self.tabs = QTabWidget()
        style_tabs(self.tabs)
        layout.addWidget(self.tabs)
        library, center = QWidget(), QWidget()
        self.tabs.addTab(library, "Library")
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setWidget(center)
        self.tabs.addTab(scroll, "Download Center")
        self.pause_label = QLabel(wordWrap=True)
        self.pause_label.setStyleSheet("color: #ffce80")
        layout.addWidget(self.pause_label)
        self.browser(QVBoxLayout(library))
        self.downloader(QVBoxLayout(center))
        self.js_timer = QTimer(self)
        self.js_timer.timeout.connect(self.show_javascript)
        self.tabs.currentChanged.connect(self.check_javascript)
        self.pause_timer = QTimer(self)
        self.pause_timer.timeout.connect(self.update_pause)
        self.update_pause()
        self.status = QLabel(wordWrap=True)
        self.status.setTextFormat(Qt.PlainText)
        self.progress.connect(self.status.setText)
        self.cancel = button("Cancel", self.stop)
        self.cancel.hide()
        footer = row(self.status, self.cancel)
        footer.setStretch(0, 1)
        layout.addLayout(footer)

    def dragEnterEvent(self, event):
        urls = event.mimeData().urls()
        if not self.job and urls and all(url.isLocalFile() for url in urls):
            event.setDropAction(Qt.CopyAction)
            event.accept()

    def dropEvent(self, event):
        urls = event.mimeData().urls()
        if self.job or not urls or not all(url.isLocalFile() for url in urls):
            return
        try:
            files = local_import.dropped_files(url.toLocalFile() for url in urls)
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        target = self.record
        if self.tabs.currentIndex() == 0:
            pos = self.table.viewport().mapFrom(self, event.position().toPoint())
            index = self.table.indexAt(pos)
            target = self.visible_records[index.row()] if index.isValid() else None
        event.setDropAction(Qt.CopyAction)
        event.accept()
        self.import_files(target if target and target.url else None, files)

    def import_files(self, target=None, files=None):
        files = files or {}
        dialog = QDialog(self)
        dialog.setWindowTitle("Attach local files" if target else "Import local files")
        dialog.resize(640, 320)
        form = QFormLayout(dialog)
        prompt = ("Attach to " + target.info.get("title", target.folder.name) + " (" + target.folder.name + ")"
                  if target else "Create a separate local recording. Originals stay in place.")
        form.addRow(QLabel(prompt, wordWrap=True, textFormat=Qt.PlainText))
        title = QLineEdit(placeholderText="Use the file name")
        audio = FileField("Optional audio track")
        video = FileField("Optional video", "Video (*.mp4 *.mov *.mkv *.webm *.avi *.m4v)")
        subtitles = FileField("Optional UTF-8 subtitles", "Subtitles (*.srt *.txt)")
        extract = check("Also extract audio from video", False)
        submit = button("Attach" if target else "Import", dialog.accept, True)

        def update():
            extract.setEnabled(bool(video.value() and not audio.value()))
            submit.setEnabled(bool(audio.value() or video.value() or subtitles.value()))

        for key, field in (("audio", audio), ("video", video), ("subtitles", subtitles)):
            field.edit.setText(files.get(key, ""))
            field.edit.textChanged.connect(update)
        update()
        if not target:
            form.addRow("Title", title)
        form.addRow("Audio", audio)
        form.addRow("Video", video)
        form.addRow("", extract)
        form.addRow("Subtitles", subtitles)
        form.addRow(QLabel("Audio and video up to 10 minutes. Video is saved as a silent MP4."))
        form.addRow(row(button("Cancel", dialog.reject), submit))
        if dialog.exec():
            args = (audio.value(), video.value(), subtitles.value(), extract.isChecked(), self.progress.emit)
            name = title.text()
            operation = (lambda: media.attach(target.url, *args)) if target else (lambda: local_import.create(name, *args))
            self.run("Importing files...", operation, self.finished_download,
                     tools=bool(args[0] or args[1]), media_only=True)

    def open_center(self):
        if not self.job:
            self.tabs.setCurrentIndex(1)
            self.link.setFocus()
            self.link.selectAll()

    def browser(self, layout):
        self.search = QLineEdit(placeholderText="Search by title, channel or video ID")
        self.search.setAcceptDrops(False)
        self.kind = combo(["All files", "Audio", "Video", "Subtitles"])
        self.update_all = button("Update missing metadata", self.update_missing)
        tools = row(self.search, self.kind, button("Refresh", self.scan), self.update_all)
        tools.setStretch(0, 1)
        layout.addLayout(tools)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Title / Channel", "Duration", "Files", "Downloaded", "Size"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setIconSize(QSize(96, 54))
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.setStyleSheet("QTableWidget::item {padding: 5px} QTableWidget::item:selected {background:#503577}")
        for i, width in enumerate((90, 120, 115, 102), 1):
            self.table.setColumnWidth(i, width)
        layout.addWidget(self.table)
        self.actions = QWidget()
        self.update_selected = button("Update metadata", lambda: self.update_records([self.current()]))
        self.online_actions = [button("Copy link", lambda: QApplication.clipboard().setText(self.current().url)),
                               button("Attach files...", lambda: self.import_files(self.current())),
                               self.update_selected,
                               button("Download more", self.more)]
        actions = row(button("Open folder", lambda: open_local(self, self.current().folder)), *self.online_actions)
        self.remove = combo([])
        self.cached_preview = button("Preview subtitles", self.open_cached)
        self.remove.currentTextChanged.connect(lambda text: self.cached_preview.setEnabled(text.startswith("Subtitles")))
        controls = QVBoxLayout(self.actions)
        controls.addLayout(actions)
        controls.addLayout(row(self.remove, self.cached_preview, button("Remove...", self.delete)))
        layout.addWidget(self.actions)
        self.table.itemSelectionChanged.connect(self.selection)
        self.search.textChanged.connect(self.render)
        self.kind.currentTextChanged.connect(self.render)
        self.actions.setEnabled(False)

    def current(self):
        return self.visible_records[self.table.currentRow()]

    def selection(self):
        self.remove.clear()
        selected = bool(self.table.selectedItems())
        self.actions.setEnabled(selected)
        if selected:
            for action in self.online_actions:
                action.setEnabled(bool(self.current().url) and not (self.paused and action is self.update_selected))
            self.remove.addItems([entry.kind for entry in self.current().entries])

    def render(self):
        query, kind = self.search.text().strip().casefold(), self.kind.currentText()
        self.table.setRowCount(0)
        self.visible_records = []
        for record in self.records:
            info = record.info
            title = info.get("title") or "Untitled video"
            channel = str(info.get("channel") or "")
            files = " + ".join(dict.fromkeys(entry.kind.split()[0] for entry in record.entries))
            searchable = f"{title} {channel} {record.folder.name}".casefold()
            if (kind != "All files" and kind not in files) or query not in searchable:
                continue
            index = len(self.visible_records)
            self.visible_records.append(record)
            self.table.insertRow(index)
            self.table.setRowHeight(index, 70)
            date = datetime.fromtimestamp(record.timestamp).strftime("%Y-%m-%d")
            size = size_text(sum(entry.size for entry in record.entries))
            for col, value in enumerate((title + "\n" + (channel or record.folder.name), duration(info), files, date, size)):
                item = QTableWidgetItem(value)
                if col == 0:
                    item.setIcon(QIcon(thumbnail(record.cover, 96)))
                item.setToolTip(title + "\n" + record.url)
                self.table.setItem(index, col, item)
        self.update_metadata_controls()
        if self.visible_records:
            self.table.selectRow(0)
        self.selection()
        self.tabs.setTabText(0, f"Library ({len(self.visible_records)})")

    def downloader(self, layout):
        self.js_warning = QWidget()
        self.js_message = QLabel(wordWrap=True, textFormat=Qt.PlainText)
        self.js_message.setStyleSheet("color: #ffce80")
        self.js_warning.setLayout(row(self.js_message, button("Check components", self.diagnostics_requested.emit)))
        self.js_warning.hide()
        layout.addWidget(self.js_warning)
        self.route_label = QLabel(objectName="detail", textFormat=Qt.PlainText)
        layout.addLayout(row(QLabel("Paste a YouTube link to a single recording up to 10 minutes long."), self.route_label))
        self.link = QLineEdit(placeholderText="YouTube URL")
        self.link.setAcceptDrops(False)
        self.link.textChanged.connect(self.reset)
        self.link.returnPressed.connect(self.analyze)
        self.refresh_button = button("Refresh metadata", lambda: self.analyze(force=True))
        source = row(self.link, button("Paste", lambda: self.link.setText(QApplication.clipboard().text().strip())),
                     button("Analyze", self.analyze, True), self.refresh_button)
        source.setStretch(0, 1)
        layout.addLayout(source)
        self.saved_files = QLabel(wordWrap=True)
        self.saved_files.setTextFormat(Qt.PlainText)
        self.import_button = button("Attach local files...", lambda: self.import_files(self.record))
        layout.addLayout(row(self.saved_files, self.import_button, button("Check network", self.check_network)))
        layout.addWidget(QLabel("Drop audio, video or subtitles here to attach to a loaded YouTube recording. "
                                "Without a loaded recording, a drop creates a separate entry.", wordWrap=True,
                                objectName="detail"))
        self.analysis_error = QLabel(wordWrap=True)
        self.analysis_error.setTextFormat(Qt.PlainText)
        self.analysis_error.setStyleSheet("color: #ffaba9; padding: 4px")
        layout.addWidget(self.analysis_error)
        self.recovery = QWidget()
        self.browser_button = button("Open in browser", self.open_watch)
        self.retry_button = button("Retry analysis", lambda: self.analyze(force=True))
        self.recovery.setLayout(row(self.retry_button, self.browser_button,
                                    button("Import local files", self.import_files),
                                    button("Check components", self.diagnostics_requested.emit)))
        layout.addWidget(self.recovery)
        self.image = QLabel()
        self.title = QLabel(wordWrap=True)
        self.title.setTextFormat(Qt.PlainText)
        preview = row(self.image, self.title)
        preview.setStretch(1, 1)
        layout.addLayout(preview)
        self.audio = check("Audio (WAV)")
        self.video = check("Video background (MP4, no audio)", False)
        self.height = combo([])
        layout.addLayout(row(self.audio, self.video, self.height))
        self.subtitles = check("Subtitles (TXT + SRT)", False)
        self.track = combo([])
        self.track.currentIndexChanged.connect(self.options)
        self.preview_button = button("Preview subtitles", self.preview_track)
        layout.addLayout(row(self.subtitles, self.track, self.preview_button))
        self.subtitles.toggled.connect(self.options)
        layout.addWidget(QLabel("Valid cached files are reused. Resolution limits apply only to new video downloads.",
                                objectName="detail", wordWrap=True))
        self.estimate = QLabel()
        layout.addWidget(self.estimate)
        self.height.currentIndexChanged.connect(self.options)
        self.download = button("Download selected", self.start_download, True)
        layout.addWidget(self.download)
        layout.addStretch()
        self.video.toggled.connect(self.options)
        self.audio.toggled.connect(self.options)
        self.reset()

    def open_watch(self):
        url = media.recording_url(self.link.text())
        QDesktopServices.openUrl(QUrl(url))

    def show_analysis_error(self, message):
        self.analysis_error.setText(message.replace("  [", "\nDetails  [", 1))
        self.analysis_error.show()
        try:
            media.recording_url(self.link.text())
            self.browser_button.setEnabled(True)
        except ValueError:
            self.browser_button.setEnabled(False)
        self.recovery.show()
        self.status.clear()

    def reset(self):
        self.recovery.hide()
        self.analysis_error.hide()
        self.saved_files.clear()
        self.import_button.setEnabled(False)
        self.record = None
        self.audio.setEnabled(True)
        self.video.setEnabled(True)
        self.details = None
        self.previewed = None
        self.track.clear()
        self.subtitles.setChecked(False)
        self.image.clear()
        self.title.clear()
        self.height.clear()
        self.options()

    def options(self):
        self.height.setEnabled(self.video.isChecked() and self.video.isEnabled())
        available = self.track.count() > 0
        self.track.setEnabled(available)
        self.subtitles.setEnabled(available)
        saved = self.track.currentData()
        cached = saved and f"Subtitles ({saved[0]}, {saved[1]})" in media.available(self.record)
        self.preview_button.setEnabled(available and (not self.paused or bool(cached)))
        selected = self.audio.isChecked() or self.video.isChecked() or (available and self.subtitles.isChecked())
        self.download.setEnabled(bool(not self.paused and self.details and selected and self.details[0].get("origin") != "oembed"))
        self.estimate.clear()
        if self.details and selected:
            sizes = self.details[0].get("sizes", {})
            values = [sizes.get("audio")] if self.audio.isChecked() else []
            if self.video.isChecked():
                values.append(sizes.get(str(self.height.currentData())))
            if values:
                estimate = size_text(sum(values)) if all(values) else "Unavailable"
                self.estimate.setText(f"Estimated media size: {estimate}")

    def show_text(self, result):
        dialog = QDialog(self)
        dialog.setWindowTitle("Subtitle preview")
        dialog.resize(700, 500)
        layout = QVBoxLayout(dialog)
        tabs = QTabWidget()
        style_tabs(tabs)
        for label, content in zip(("TXT", "SRT"), result):
            if content is None:
                continue
            view = QPlainTextEdit(readOnly=True)
            view.setPlainText(content)
            tabs.addTab(view, label)
        layout.addWidget(tabs)
        layout.addWidget(button("Close", dialog.accept))
        self.status.setText("Subtitle preview ready.")
        dialog.exec()

    def open_cached(self):
        entry = self.current().entries[self.remove.currentIndex()]
        self.run("Reading subtitles...", lambda: media.cached_captions(entry), self.show_text, local=True)

    def preview_track(self):
        info, _ = self.details
        track = self.track.currentData()

        def display(result):
            self.previewed = (info["video_id"], track, result)
            self.show_text(result)

        if self.record:
            for entry in self.record.entries:
                if entry.kind == f"Subtitles ({track[0]}, {track[1]})" and entry.kind in media.available(self.record):
                    self.run("Reading saved subtitles...", lambda: media.cached_captions(entry), self.show_text, local=True)
                    return
        self.run("Fetching subtitles...", lambda: media.preview(info, track), display, tools=True)

    def more(self):
        record = self.current()
        self.link.setText(record.url)
        kinds = media.available(record)
        self.audio.setChecked("Audio" not in kinds)
        self.video.setChecked("Video" not in kinds)
        self.tabs.setCurrentIndex(1)
        self.analyze()

    def check_network(self):
        def display(result):
            self.status.setText("Network checks finished.")
            QMessageBox.information(self, "Network diagnostics", result)

        self.run("Checking network...", youtube_tools.network_check, display)

    def update_metadata_controls(self):
        self.update_all.setEnabled(not self.paused and any(
            r.url and (not r.info or not r.cover or r.info.get("origin") == "oembed") for r in self.records))
        if self.table.selectedItems():
            self.update_selected.setEnabled(not self.paused and bool(self.current().url))

    def update_pause(self):
        message = youtube_tools.pause.message()
        self.pause_label.setText(message)
        self.pause_label.setVisible(bool(message))
        if self.paused == bool(message):
            return
        self.paused = bool(message)
        self.retry_button.setEnabled(not self.paused)
        self.refresh_button.setEnabled(not self.paused)
        self.update_metadata_controls()
        self.options()

    def analyze(self, force=False):
        value = self.link.text().strip()
        self.reset()
        try:
            url = media.recording_url(value)
        except ValueError as exc:
            self.show_analysis_error(str(exc))
            return
        def loaded(record):
            self.record = record
            files = media.available(record)
            self.saved_files.setText("Already saved: " + (", ".join(files) or "None"))
            self.import_button.setEnabled(bool(record))
            for control, kind in ((self.audio, "Audio"), (self.video, "Video")):
                control.setEnabled(kind not in files)
                if kind in files:
                    control.setChecked(False)
            if record and record.info:
                self.analyzed((record.info, record.cover))
                if record.info.get("origin") != "oembed":
                    self.status.setText("Using cached metadata. Refresh metadata checks YouTube.")
                if not force:
                    return
            self.recovery.hide()
            self.analysis_error.hide()
            self.run("Checking YouTube...", lambda: (media.refresh_one(url), media.inventory()),
                     self.online_result, tools=True)

        self.run("Checking local files...", lambda: media.cached_record(url), loaded)

    def online_result(self, result):
        details, self.records = result
        self.render()
        self.record = next((r for r in self.records if r.folder.name == details[0]["video_id"]), None)
        files = media.available(self.record)
        self.import_button.setEnabled(bool(self.record))
        self.audio.setEnabled("Audio" not in files)
        self.video.setEnabled("Video" not in files)
        self.analyzed(details)

    def analyzed(self, result):
        info, cover = self.details = result
        self.track.clear()
        self.height.clear()
        self.previewed = None
        self.image.setPixmap(thumbnail(cover, 256))
        for source, key in (("manual", "subtitles"), ("automatic", "automatic_captions")):
            languages = info.get(key)
            for language in languages if isinstance(languages, list) else []:
                saved = f"Subtitles ({source}, {language})" in media.available(self.record)
                suffix = " (saved)" if saved else ""
                self.track.addItem(f"{source.title()} - {language}{suffix}", (source, language))
        self.track.setPlaceholderText("Refresh to check languages" if isinstance(info.get("automatic_captions"), bool)
                                      else "No subtitles available")
        if self.track.count():
            self.track.setCurrentIndex(0)
        self.title.setText(f"{info['title']}\n{info.get('channel', '')}  |  {duration(info)}")
        if info.get("origin") == "oembed":
            self.audio.setEnabled(False)
            self.video.setEnabled(False)
            self.options()
            reason = info.get("lookup_error", "Full analysis unavailable.")
            self.show_analysis_error(f"{reason} Only public details are available via YouTube oEmbed.")
            return
        for height in info.get("heights") or [1080]:
            self.height.addItem(f"Up to {height}p", height)
        self.options()
        self.status.setText("Choose the files to download.")

    def start_download(self):
        info, cover = self.details
        audio = self.audio.isChecked()
        height = self.height.currentData() if self.video.isChecked() else None
        track = self.track.currentData() if self.subtitles.isChecked() else None
        previewed = self.previewed
        self.run("Preparing download...", lambda: media.download(info, cover, audio, height, self.progress.emit,
                                                                 track, previewed),
                 self.finished_download, tools=True)

    def finished_download(self, message):
        self.reset()
        self.search.clear()
        self.kind.setCurrentIndex(0)
        self.tabs.setCurrentIndex(0)
        self.scan(message)

    def update_missing(self):
        self.update_records([r for r in self.records if r.url and
                             (not r.info or not r.cover or r.info.get("origin") == "oembed")])

    def update_records(self, records):
        self.run("Updating metadata...", lambda: media.refresh(records, self.progress.emit), self.scan, tools=True)

    def delete(self):
        entry = self.current().entries[self.remove.currentIndex()]
        if QMessageBox.question(self, "Remove cached file",
                                f"Remove {entry.kind} from {entry.folder.name}? Projects will be kept.",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            self.run("Removing file...", lambda: storage.remove_entry(entry), self.scan)

    def check_javascript(self):
        if self.tabs.currentIndex() == 1:
            self.route_label.setText("Network  ·  " + network.current().label())
            self.js_task = self.pool.submit(youtube_tools.javascript)
            self.js_timer.start(100)

    def show_javascript(self):
        if not self.js_task.done():
            return
        self.js_timer.stop()
        js = self.js_task.result()
        self.js_warning.setVisible(not js.path)
        self.js_message.setText(js.detail + " Online requests will offer setup. Local files remain available.")

    def showEvent(self, event):
        super().showEvent(event)
        self.update_pause()
        self.pause_timer.start(1000)
        self.check_javascript()
        self.scan()

    def hideEvent(self, event):
        self.pause_timer.stop()
        super().hideEvent(event)

    def scan(self, message=None):
        def display(records):
            self.records = records
            if self.record and self.tabs.currentIndex() == 0:
                self.reset()
            self.render()
            self.status.setText(message or ("Browse cached files or update missing metadata." if records
                                             else "No recordings yet. Choose + Download to get started."))
        self.run("Reading library...", media.inventory, display, local=True)

    def run(self, message, operation, done, *, local=False, tools=False, media_only=False):
        if self.job:
            return
        if not local and not self.allowed():
            self.status.setText("Wait for active jobs to finish first.")
            return
        if tools and not media_only and youtube_tools.pause.message():
            self.update_pause()
            self.status.clear()
            return
        packages = (components.MEDIA,) if media_only else (components.MEDIA, *components.YOUTUBE)
        if tools and not ensure_tools(self, packages):
            return
        self.online_request = tools and not media_only and self.tabs.currentIndex() == 1
        if self.online_request:
            self.check_javascript()
            self.recovery.hide()
            self.analysis_error.hide()
        self.status.setText(message)
        self.add_local.setEnabled(False)
        self.tabs.setEnabled(False)
        self.sidebar.setEnabled(local)
        self.cancel.setVisible(tools)
        self.cancel.setEnabled(True)
        self.control = GenerationJob(config.APP_DIR)
        self.done = done

        def work():
            if not tools:
                return operation()
            with self.control.scope():
                return operation()

        self.job = self.pool.submit(work)
        self.timer.start(80)

    def stop(self):
        self.control.cancel()
        self.cancel.setEnabled(False)
        self.status.setText("Cancelling...")

    def poll(self):
        if not self.job.done():
            return
        self.timer.stop()
        job, self.job = self.job, None
        self.update_pause()
        self.sidebar.setEnabled(True)
        self.add_local.setEnabled(True)
        self.tabs.setEnabled(True)
        self.cancel.hide()
        try:
            result = job.result()
        except Exception as exc:
            if self.control.cancelled.is_set():
                self.scan("Cancelled. Completed downloads were kept.")
            elif self.online_request:
                self.show_analysis_error(str(exc))
            elif self.done == self.finished_download:
                if self.tabs.currentIndex() == 1:
                    self.show_analysis_error(str(exc))
                else:
                    self.status.setText(str(exc))
            else:
                self.status.setText(str(exc))
        else:
            self.done(result)
