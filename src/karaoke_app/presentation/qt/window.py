import hashlib
import wave
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QScrollArea, QVBoxLayout, QWidget,
)

from karaoke_app.core.config import load_config
from karaoke_app.infrastructure.media.player import load_recording
from .editor import Editor, button, cached_clip


STYLE = """
QWidget {background:#101116;color:#f1f0fa;font: 11pt 'Segoe UI'}
QLabel {background:transparent}
QLabel#title {font-size:26px;font-weight:700}
QLabel#brand {color:#b791ff;font-size:19px;font-weight:700;padding:12px}
QPushButton, QLineEdit, QComboBox, QDoubleSpinBox, QListWidget {
 background:#1b1d27;border:1px solid #393949;border-radius:7px;padding:8px}
QPushButton:hover, QPushButton#card:hover {background:#34274e;border-color:#9763f3}
QPushButton:disabled {color:#767787}
QPushButton#primary {background:#8349ed;font-weight:bold}
QPushButton#primary:hover {background:#9863ff}
QPushButton#nav {text-align:left;border:none;padding:13px}
QPushButton#active {text-align:left;border:none;padding:13px;background:#382852;color:#c69aff}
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


def classic(tab, *args):
    script = [] if getattr(sys, "frozen", False) else [str(Path(__file__).resolve().parents[2]/"__main__.py")]
    subprocess.Popen([sys.executable, *script, "--classic", tab, *args],
                     env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"))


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
        for title, action in [
            ("▤    Projects", self.refresh),
            ("✧    Generate", lambda: classic("tab_generate")),
            ("▷    YouTube", lambda: classic("youtube_tab")),
            ("✎    Open project", self.browse),
            ("▶    Player", lambda: classic("tab_player")),
            ("↑    Export", lambda: classic("video_tab")),
            ("⚙    Settings", lambda: classic("tab_settings")),
        ]:
            if "Settings" in title:
                sidebar.addStretch()
            b = button(title, action)
            b.setObjectName("active" if "Projects" in title else "nav")
            sidebar.addWidget(b)
        content = QVBoxLayout()
        root.addLayout(content, 1)
        header = QHBoxLayout()
        content.addLayout(header)
        header.addWidget(QLabel("Projects", objectName="title"), 1)
        header.addWidget(button("Refresh", self.refresh))
        header.addWidget(button("＋ New Project", lambda: classic("tab_generate"), True))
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

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open project", str(self.output), "Project (karaoke.words.json)")
        if path:
            self.open_project(Path(path))

    def refresh(self):
        self.output = Path(load_config().output_dir).resolve()
        self.paths = [p for p in self.output.glob("*/transcript/karaoke.words.json") if p.is_file()]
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
        self.library = Library(self.open_project)
        QVBoxLayout(self).addWidget(self.library)

    def open_project(self, path):
        try:
            self.editor = Editor(path, self.library.output, classic, self.back)
        except Exception as exc:
            QMessageBox.warning(self, "Cannot open project", str(exc))
            return
        self.library.hide()
        self.layout().addWidget(self.editor)

    def back(self):
        if self.editor.leave():
            self.editor.hide()
            self.editor.deleteLater()
            self.editor = None
            self.library.refresh()
            self.library.show()

    def closeEvent(self, event):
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
