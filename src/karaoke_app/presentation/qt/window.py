import hashlib
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QScrollArea, QStackedWidget, QVBoxLayout, QWidget,
)

from karaoke_app.core.config import load_config
from karaoke_app.infrastructure.media.player import load_recording
from .editor import Editor, cached_clip
from .export import ExportPage
from .forms import button
from .generate import GeneratePage, GenerationJobs, YouTubePage
from .player import PlayerPage
from .settings import SettingsPage


STYLE = """
QWidget {background:#101116;color:#f1f0fa;font: 11pt 'Segoe UI'}
QLabel {background:transparent}
QLabel#title {font-size:26px;font-weight:700}
QLabel#stage {font-size:36px;padding:24px;border-radius:12px;
 background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #372565,stop:1 #0c1932)}
QLabel#brand {color:#b791ff;font-size:19px;font-weight:700;padding:12px}
QPushButton, QLineEdit, QComboBox, QDoubleSpinBox, QSpinBox, QListWidget, QPlainTextEdit {
 background:#1b1d27;border:1px solid #393949;border-radius:7px;padding:8px}
QPushButton:hover, QPushButton#card:hover {background:#34274e;border-color:#9763f3}
QPushButton:disabled {color:#767787}
QPushButton#primary {background:#8349ed;font-weight:bold}
QPushButton#primary:hover {background:#9863ff}
QPushButton#nav {text-align:left;border:none;padding:13px}
QPushButton#nav:checked {background:#382852;color:#c69aff}
QGroupBox {font-weight:600; border:1px solid #353645; border-radius:10px; margin-top:12px; padding:16px 8px 8px}
QGroupBox::title {subcontrol-origin:margin;left:14px;color:#c7afff;padding:0 6px}
QProgressBar {background:#222532;border:none;border-radius:6px;min-height:20px;text-align:center}
QProgressBar::chunk {background:#7747d5;border-radius:6px}
QComboBox QLineEdit {border:none;padding:0}
QWidget#workflow QPushButton, QWidget#workflow QLineEdit, QWidget#workflow QComboBox,
QWidget#workflow QSpinBox {padding:5px 8px}
QWidget#workflow QComboBox QLineEdit {padding:0}
QCheckBox {spacing:8px}
QRadioButton {spacing:8px;padding:4px 0}
QRadioButton::indicator {width:16px;height:16px;border:1px solid #878aa5;border-radius:9px}
QRadioButton::indicator:checked {border-color:#b798fb;
 background:qradialgradient(cx:0.5,cy:0.5,radius:0.5,fx:0.5,fy:0.5,stop:0.6 #ac7cff,stop:0.7 #191c28)}
QCheckBox::indicator {width:17px;height:17px}
QCheckBox::indicator:unchecked {background:#191c28;border:1px solid #6c708c;border-radius:4px}
QCheckBox::indicator:checked {background:#8349ed;border:1px solid #b798fb;border-radius:4px}
QLineEdit:focus,QComboBox:focus,QSpinBox:focus {border:1px solid #9669f8}
QWidget:disabled {color:#797d91}
QLabel#detail {font-size:12px;color:#b9bfd2}
QPushButton#card {text-align:left;padding:10px;font-weight:600}
QListWidget::item {padding:9px}
QListWidget::item:selected {background:#513478;color:white}
QScrollArea {border:none}
QLabel#screen {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #46337e,stop:1 #0c1932)}
QLabel#caption {font-size:24px;padding:9px;background:rgba(0,0,0,155);border-radius:8px}
QSlider::groove:horizontal {height:5px;background:#393447;border-radius:2px}
QSlider::sub-page:horizontal {background:#aa75ff}
QSlider::handle:horizontal {background:#bc93ff;width:13px;margin:-4px 0;border-radius:6px}
"""


def thumbnail(clip):
    return subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", "15", "-i", str(clip), "-frames:v", "1",
         "-vf", "scale=640:-2", "-f", "image2pipe", "-vcodec", "mjpeg", "-"],
        capture_output=True, timeout=15, check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout


def describe(path):
    try:
        lines, audio = load_recording(path)
        with wave.open(str(audio)) as track:
            minutes, seconds = divmod(round(track.getnframes()/track.getframerate()), 60)
        return f"{minutes:02}:{seconds:02}   ·   {len(lines)} lines"
    except (OSError, ValueError, TypeError, KeyError, AttributeError, EOFError, wave.Error):
        return "Check project files"


class Artwork(QLabel):
    def __init__(self, path):
        super().__init__()
        self.setMinimumHeight(124)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.cover = QPixmap()
        for filename in ("cover.jpg", "cover.png"):
            if self.cover.load(str(path.parent.parent / filename)):
                break
        self.seed = hashlib.sha256(path.parent.parent.name.encode()).digest()

    def paintEvent(self, event):
        p = QPainter(self)
        if not self.cover.isNull():
            image = self.cover.scaled(self.size(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            p.drawPixmap((self.width()-image.width())//2, (self.height()-image.height())//2, image)
        else:
            hue = self.seed[0] * 360 // 256
            gradient = QLinearGradient(0, 0, self.width(), self.height())
            gradient.setColorAt(0, QColor.fromHsv(hue, 175, 95))
            gradient.setColorAt(1, QColor.fromHsv((hue+55)%360, 185, 210))
            p.fillRect(self.rect(), gradient)
            p.setPen(QColor(255, 255, 255, 175))
            for i in range(64):
                x = int(self.width()*(i+5)/74)
                h = 2 + self.seed[i%32]*self.height()//850
                p.drawLine(x, self.height()//2-h, x, self.height()//2+h)
        p.end()


class Library(QWidget):
    def __init__(self, open_project):
        super().__init__()
        self.open_project = open_project
        self.pool = ThreadPoolExecutor(max_workers=2)
        self.covers = {}
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        root = QHBoxLayout(self)
        sidebar = QVBoxLayout()
        root.addLayout(sidebar)
        sidebar.addWidget(QLabel("♫  KaraokeMaker", objectName="brand"))
        cfg = load_config()
        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)
        self.projects = QWidget()
        self.jobs = GenerationJobs(cfg, self.completed)
        self.generate = GeneratePage(self.jobs, open_project)
        self.youtube = YouTubePage(self.jobs, open_project)
        self.player = PlayerPage(self.jobs, open_project, self.refresh)
        self.export = ExportPage(cfg.output_dir, open_project)
        self.settings = SettingsPage(cfg, self.saved)
        self.nav = {}
        for title, action in [
            ("▤    Projects", self.projects),
            ("✧    Generate", self.generate),
            ("▷    YouTube", self.youtube),
            ("✎    Open project", self.browse),
            ("▶    Player", self.player),
            ("↑    Export", self.export),
            ("⚙    Settings", self.settings),
        ]:
            if "Settings" in title:
                sidebar.addStretch()
            if isinstance(action, QWidget):
                self.stack.addWidget(action)
                b = button(title, lambda page=action: self.navigate(page))
                b.setCheckable(True)
                b.setChecked(action is self.projects)
                self.nav[action] = b
            else:
                b = button(title, action)
            b.setObjectName("nav")
            sidebar.addWidget(b)
        content = QVBoxLayout(self.projects)
        header = QHBoxLayout()
        content.addLayout(header)
        header.addWidget(QLabel("Projects", objectName="title"), 1)
        header.addWidget(button("Refresh", self.refresh))
        header.addWidget(button("＋ New Project", lambda: self.navigate(self.generate), True))
        filters = QHBoxLayout()
        content.addLayout(filters)
        self.search = QLineEdit(placeholderText="Search projects…")
        self.search.textChanged.connect(self.render)
        filters.addWidget(self.search, 1)
        self.sort = QComboBox()
        self.sort.addItems(["Last modified", "Name"])
        self.sort.currentIndexChanged.connect(self.render)
        filters.addWidget(self.sort)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        content.addWidget(self.scroll)
        self.info = QLabel()
        content.addWidget(self.info)
        self.refresh()

    def navigate(self, page):
        if page is self.projects:
            self.refresh()
        self.stack.setCurrentWidget(page)
        for item, control in self.nav.items():
            control.setChecked(item is page)

    def saved(self, cfg):
        self.jobs.service.cfg = cfg
        self.generate.model.setCurrentText(cfg.demucs_model)
        self.export.output = cfg.output_dir
        self.refresh()

    def completed(self, page, auto_open):
        self.refresh()
        if auto_open and page.isVisible():
            self.open_project(page.transcript)

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open project", str(self.output), "Project (karaoke.words.json)")
        if path:
            self.open_project(Path(path))

    def refresh(self):
        self.output = Path(load_config().output_dir).resolve()
        self.paths = [p for p in self.output.glob("*/transcript/karaoke.words.json") if p.is_file()]
        self.player.set_projects(self.paths)
        self.details = {p: (describe(p), cached_clip(p)) for p in self.paths}
        self.render()

    def poll(self):
        for artwork, job in list(self.pending.items()):
            if job.done():
                del self.pending[artwork]
                if not job.exception():
                    artwork.cover.loadFromData(job.result())
                    artwork.update()
        if not self.pending:
            self.timer.stop()

    def resizeEvent(self, event):
        if self.columns != self.column_count():
            self.render()

    def column_count(self):
        return min(4, max(1, (self.width()-210)//285))

    def render(self):
        self.pending = {}
        self.columns = self.column_count()
        pane = QWidget()
        grid = QGridLayout(pane)
        grid.setAlignment(Qt.AlignTop)
        grid.setSpacing(16)
        query = self.search.text().casefold()
        projects = [p for p in self.paths if query in p.parent.parent.name.casefold()]
        if self.sort.currentIndex():
            projects.sort(key=lambda p: p.parent.parent.name.casefold())
        else:
            projects.sort(key=lambda p: -p.stat().st_mtime if p.exists() else 0)
        for col in range(self.columns):
            grid.setColumnStretch(col, 1)
        for i, path in enumerate(projects):
            card = button("", lambda p=path: self.open_project(p))
            card.setObjectName("card")
            card.setToolTip(str(path))
            card.setFixedHeight(222)
            stack = QVBoxLayout(card)
            artwork = Artwork(path)
            detail, clip = self.details[path]
            if artwork.cover.isNull() and clip:
                if clip not in self.covers:
                    self.covers[clip] = self.pool.submit(thumbnail, clip)
                self.pending[artwork] = self.covers[clip]
            stack.addWidget(artwork, 1)
            name = QLabel(path.parent.parent.name)
            name.setTextFormat(Qt.PlainText)
            name.setMinimumWidth(1)
            name.setAttribute(Qt.WA_TransparentForMouseEvents)
            stack.addWidget(name)
            metadata = QLabel(detail, objectName="detail")
            metadata.setAttribute(Qt.WA_TransparentForMouseEvents)
            stack.addWidget(metadata)
            grid.addWidget(card, *divmod(i, self.columns))
        if not projects:
            grid.addWidget(QLabel("No matching projects." if query else "Create a project or open karaoke.words.json."))
        self.info.setText(f"{len(projects)} projects    ·    {self.output}")
        self.scroll.setWidget(pane)
        self.timer.start(100)


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("KaraokeMaker")
        self.resize(1340, 800)
        self.editor = None
        self.from_player = False
        self.library = Library(self.open_project)
        QVBoxLayout(self).addWidget(self.library)

    def open_project(self, path, line=None):
        try:
            self.editor = Editor(path, self.library.output, self.open_export, self.back)
        except Exception as exc:
            QMessageBox.warning(self, "Cannot open project", str(exc))
            return
        self.library.hide()
        self.layout().addWidget(self.editor)
        self.from_player = line is not None
        if self.from_player:
            self.editor.back_button.setText("←  Player")
        if line is not None and line < len(self.editor.model.lines):
            self.editor.select(line)

    def open_export(self, path):
        page = self.library.export
        if page.busy:
            QMessageBox.information(self, "Export", "Another export is running.")
            return
        if not page.load_project(path):
            QMessageBox.warning(self, "Export", page.status.text())
            return
        self.back(page)

    def back(self, page=None):
        if self.editor.leave():
            if page is None and self.from_player:
                page = self.library.player
                if page.path != self.editor.path:
                    self.library.refresh()
                    page.load_project(self.editor.path)
            self.editor.hide()
            self.editor.deleteLater()
            self.editor = None
            self.library.navigate(page or self.library.projects)
            self.library.show()

    def closeEvent(self, event):
        if self.library.jobs.active or self.library.export.busy:
            QMessageBox.information(self, "Processing", "Wait for generation to finish or cancel the active export.")
            event.ignore()
            return
        if self.editor and not self.editor.leave():
            event.ignore()
            return
        self.library.pool.shutdown(wait=False, cancel_futures=True)


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    window = Window()
    window.showMaximized()
    return app.exec()
