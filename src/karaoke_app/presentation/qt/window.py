import hashlib
import wave
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
import subprocess
import sys

from PySide6.QtCore import QByteArray, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QLabel,
    QInputDialog, QLineEdit, QMenu, QMessageBox, QScrollArea, QStackedWidget, QVBoxLayout, QWidget,
)

from karaoke_app.infrastructure import components
from karaoke_app.core.config import load_config
from karaoke_app.infrastructure.desktop import preferences, update_preferences
from karaoke_app.infrastructure.media.player import load_recording
from karaoke_app.infrastructure.projects import ProjectStore
from .design import DesignPage
from .editor import Editor, cached_clip
from .export import ExportPage
from .forms import button, open_local
from .generate import GenerationJobs, NewProjectPage, project_file
from .media_library import MediaLibrary
from .player import PlayerPage
from .settings import SettingsPage


STYLE = """
QWidget {background:#101116;color:#f1f0fa;font: 11pt 'Segoe UI'}
QLabel {background:transparent}
QLabel#title {font-size:26px;font-weight:700}
QLabel#stage {font-size:36px;padding:24px;border-radius:12px;
 background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #372565,stop:1 #0c1932)}
QPushButton#brand {border:none;background:transparent;color:#b791ff;font-size:19px;font-weight:700;padding:12px}
QPushButton, QLineEdit, QComboBox, QDoubleSpinBox, QSpinBox, QListWidget, QPlainTextEdit {
 background:#1b1d27;border:1px solid #393949;border-radius:7px;padding:8px}
QPushButton:hover, QPushButton#card:hover {background:#34274e;border-color:#9763f3}
QPushButton:disabled {color:#767787}
QPushButton#primary {background:#8349ed;font-weight:bold}
QPushButton#primary:hover {background:#9863ff}
QPushButton#nav {text-align:left;border:none;padding:13px}
QPushButton#recent {text-align:left;background:transparent;border:none;color:#b8b9cf}
QPushButton#recent:hover {background:#292638;color:white}
QLabel#active {font-weight:600;color:#c7afff;padding:8px}
QMenu {background:#1b1d27;padding:6px;border:1px solid #393949}
QMenu::item {padding:8px 18px}
QMenu::item:selected {background:#382852}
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
QPushButton#versions {padding:4px 12px;color:#ceb6ff;background:#302546}
QPushButton#manage {padding:4px 10px;font-weight:600}
QPushButton#manage:hover, QPushButton#versions:hover {background:#513478}
QPushButton#manage::menu-indicator, QPushButton#versions::menu-indicator {image:none}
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
        [components.media_tool("ffmpeg"), "-v", "error", "-ss", "15", "-i", str(clip), "-frames:v", "1",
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


def nav_icon(path, color="#e2dbff"):
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
           f'<path fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round" '
           f'stroke-linejoin="round" d="{path}"/></svg>')
    image = QPixmap(48, 48)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    QSvgRenderer(QByteArray(svg.encode())).render(painter)
    painter.end()
    return QIcon(image)


class Library(QWidget):
    def __init__(self, window):
        super().__init__()
        self.controller = window
        self.outstanding = []
        self.open_project = window.open_project
        self.active_path = None
        self.recent = []
        self.imported = set()
        self.copy_job = None
        self.preferred = {}
        self.pool = ThreadPoolExecutor(max_workers=2)
        self.covers = {}
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        root = QHBoxLayout(self)
        self.sidebar = QWidget()
        sidebar = QVBoxLayout(self.sidebar)
        sidebar.setContentsMargins(0, 0, 0, 0)
        root.addWidget(self.sidebar)
        self.brand = button("", self.toggle_sidebar)
        self.brand.setIcon(nav_icon("M2 12h3l2-7 3 15 4-17 3 14 2-5h3", "#ba91ff"))
        self.brand.setIconSize(QSize(24, 24))
        self.brand.setObjectName("brand")
        self.brand.setToolTip("Toggle sidebar")
        sidebar.addWidget(self.brand)
        cfg = load_config()
        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)
        self.projects = QWidget()
        self.editor_page = QWidget()
        QVBoxLayout(self.editor_page).setContentsMargins(0, 0, 0, 0)
        self.jobs = GenerationJobs(cfg, self.completed)
        self.generate = NewProjectPage(self.jobs, self.open_project, self.open_player)
        self.export = ExportPage(cfg.output_dir, self.open_project)
        self.player = PlayerPage(self.jobs, self.open_project, self.refresh, self.export.options)
        self.design = DesignPage(self.export, lambda: self.navigate(self.export))
        self.export.design_button.clicked.connect(lambda: self.navigate(self.design))
        self.settings = SettingsPage(cfg, self.saved, self.pool, self.storage_busy)
        self.media_library = MediaLibrary(self.pool, lambda: not (self.jobs.active or self.export.busy
                                                                  or self.settings.maintaining()), self.sidebar)
        self.settings.open_library.clicked.connect(lambda: self.navigate(self.media_library))
        self.media_library.diagnostics_requested.connect(self.check_media_tools)
        self.player.selected.connect(self.activate)
        self.export.selected.connect(self.activate)
        self.export.finished.connect(self.export_finished)
        self.active_label = QLabel("No project selected", objectName="active")
        self.active_label.setTextFormat(Qt.PlainText)
        self.active_label.setMinimumWidth(1)
        self.active_label.setWordWrap(True)
        self.recent_label = QLabel("  RECENT", objectName="detail")
        self.shortcuts = [button("", lambda i=i: self.open_project(self.recent[i])) for i in range(3)]
        self.nav = {}
        self.collapsed = True
        for icon, title, page in [
            ("M5 12h14M12 5v14", "New Project", self.generate),
            ("M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z", "Projects", self.projects),
            ("M12 3v12m-5-5 5 5 5-5M3 15v6h18v-6", "Media Library", self.media_library),
            ("M4 20l1-5L17 3l4 4L9 19zM14 6l4 4", "Editor", self.editor_page),
            ("M3 5h18v14H3zM7 15l4-5 3 3 2-2 3 4M16 8h1", "Design", self.design),
            ("M6 3l14 9-14 9z", "Player", self.player),
            ("M12 16V3m-6 6 6-6 6 6M3 15v6h18v-6", "Export", self.export),
            ("M3 6h3m4 0h11M3 12h11m4 0h3M3 18h5m4 0h9M6 4h4v4H6zM14 10h4v4h-4zM8 16h4v4H8z",
             "Settings", self.settings),
        ]:
            if page is self.settings:
                sidebar.addSpacing(10)
                sidebar.addWidget(self.active_label)
                sidebar.addWidget(self.recent_label)
                for shortcut in self.shortcuts:
                    shortcut.setObjectName("recent")
                    shortcut.setMinimumWidth(1)
                    sidebar.addWidget(shortcut)
                sidebar.addStretch()
            self.stack.addWidget(page)
            b = button("", lambda target=page: self.navigate(target))
            b.setIcon(nav_icon(icon))
            b.setIconSize(QSize(19, 19))
            b.setToolTip(title)
            b.setCheckable(True)
            b.setObjectName("primary" if page is self.generate else "nav")
            self.nav[page] = b
            sidebar.addWidget(b)
        self.toggle_sidebar()
        self.stack.setCurrentWidget(self.projects)
        self.nav[self.projects].setChecked(True)
        self.nav[self.editor_page].setEnabled(False)
        content = QVBoxLayout(self.projects)
        header = QHBoxLayout()
        content.addLayout(header)
        header.addWidget(QLabel("Projects", objectName="title"), 1)
        self.trash_button = button("Trash", self.refresh)
        self.trash_button.setCheckable(True)
        header.addWidget(self.trash_button)
        header.addWidget(button("Refresh", self.refresh))
        import_button = button("Import project", lambda: None)
        menu = QMenu(import_button)
        menu.addAction("Choose project folder…", lambda: self.browse(True))
        menu.addAction("Choose transcript file…", self.browse)
        import_button.setMenu(menu)
        header.addWidget(import_button)
        filters = QHBoxLayout()
        content.addLayout(filters)
        self.search = QLineEdit(placeholderText="Search projects…")
        self.search.textChanged.connect(self.render)
        filters.addWidget(self.search, 1)
        self.sort = QComboBox()
        self.sort.addItems(["Last modified", "Name"])
        filters.addWidget(self.sort)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        content.addWidget(self.scroll)
        self.info = QLabel()
        content.addWidget(self.info)
        prefs = window.prefs
        if prefs.get("collapsed") is True:
            self.toggle_sidebar()
        if prefs.get("sort") == "Name":
            self.sort.setCurrentText("Name")
        self.sort.currentIndexChanged.connect(self.render)
        self.generate.details.setChecked(prefs.get("details") is True)
        self.generate.auto.setChecked(prefs.get("auto_open") is not False)
        if prefs.get("destination") == "Player":
            self.generate.destination.setCurrentText("Player")
        self.refresh()
        startup = prefs.get("startup")
        if startup in ("Settings", "New Project"):
            self.navigate(self.settings if startup == "Settings" else self.generate)

    def check_media_tools(self):
        self.settings.go("Components")
        self.navigate(self.settings)

    def storage_busy(self):
        self.outstanding = [job for job in self.outstanding if not job.done()]
        return bool(self.jobs.active or self.export.busy or self.copy_job or self.outstanding or self.media_library.job
                    or any(not job.done() for job in self.covers.values()))

    def toggle_sidebar(self):
        self.collapsed = not self.collapsed
        self.sidebar.setFixedWidth(58 if self.collapsed else 202)
        self.brand.setText("" if self.collapsed else " KaraokeMaker  ‹")
        for control in self.nav.values():
            control.setText("" if self.collapsed else "  " + control.toolTip())
        self.active_label.setVisible(not self.collapsed)
        self.update_recent()

    def update_recent(self):
        self.recent_label.setVisible(bool(self.recent) and not self.collapsed)
        for i, shortcut in enumerate(self.shortcuts):
            shortcut.setVisible(i < len(self.recent) and not self.collapsed)
            if i < len(self.recent):
                name = self.recent[i].parent.parent.name
                shortcut.setText(shortcut.fontMetrics().elidedText(name, Qt.ElideMiddle, 178))
                shortcut.setToolTip(str(self.recent[i]))

    def activate(self, path):
        path = Path(path).resolve()
        if path == self.active_path:
            return
        self.active_path = path
        self.active_label.setText("ACTIVE PROJECT\n" + path.parent.parent.name)
        self.active_label.setToolTip(str(path))
        self.nav[self.editor_page].setEnabled(True)
        self.recent = [path] + [p for p in self.recent if p != path and p.is_file()][:2]
        self.update_recent()
        if path not in self.paths:
            self.imported.add(path)
            self.refresh()
        for group, paths in self.groups.items():
            if path in paths:
                self.preferred[group] = path
                break
        if self.player.path != path and not self.player.load_project(path):
            self.player.clear_project()
        if not self.export.busy and self.export.path != path:
            self.export.load_project(path)
        if self.design.isVisible() and self.design.path != self.export.path:
            self.design.release()
            self.design.open_preview()

    def export_finished(self, result, message):
        if self.active_path and self.active_path != self.export.path:
            self.export.load_project(self.active_path)
            self.export.message(f"Saved to {result}" if result else message)

    def navigate(self, page):
        if self.stack.currentWidget() is self.settings:
            if page is not self.settings and not self.settings.can_leave():
                self.check_navigation()
                return
        elif page is self.settings:
            self.settings.prefs.update(collapsed=self.collapsed, details=self.generate.details.isChecked(),
                                       auto_open=self.generate.auto.isChecked(),
                                       destination=self.generate.destination.currentText())
            self.settings.restore()
        if page is self.design and self.export.busy:
            QMessageBox.information(self, "Design", "Wait for the current export or cancel it first.")
            self.check_navigation()
            return
        if page is self.editor_page:
            if self.active_path:
                self.open_project(self.active_path)
            return
        if not self.controller.close_editor():
            self.check_navigation()
            return
        if page is self.projects:
            self.refresh()
        self.show_page(page)

    def show_page(self, page):
        self.stack.setCurrentWidget(page)
        self.check_navigation()

    def check_navigation(self):
        for item, control in self.nav.items():
            control.setChecked(item is self.stack.currentWidget())

    def saved(self, cfg):
        prefs = self.settings.interface()
        if self.collapsed != prefs["collapsed"]:
            self.toggle_sidebar()
        self.generate.details.setChecked(prefs["details"])
        self.generate.auto.setChecked(prefs["auto_open"])
        self.generate.destination.setCurrentText(prefs["destination"])
        self.jobs.service.cfg = cfg
        self.generate.defaults(cfg)
        self.export.output = cfg.output_dir
        self.refresh()

    def open_player(self, path):
        self.activate(path)
        self.navigate(self.player)

    def completed(self, page, auto_open):
        self.refresh()
        # A background job must not replace a project currently being edited or played.
        if page.isVisible() or not self.active_path:
            self.activate(page.transcript)
        if auto_open and page.isVisible():
            if auto_open == "Player":
                self.open_player(page.transcript)
            else:
                self.open_project(page.transcript)

    def browse(self, folder=False):
        if folder:
            path = QFileDialog.getExistingDirectory(self, "Choose project folder", str(self.output))
        else:
            path, _ = QFileDialog.getOpenFileName(self, "Open project", str(self.output), "Project (karaoke.words.json)")
        if path:
            try:
                self.open_project(project_file(path))
            except ValueError as exc:
                QMessageBox.warning(self, "Cannot open project", str(exc))

    def refresh(self):
        self.output = Path(load_config().output_dir).resolve()
        self.store = ProjectStore(self.output)
        paths = set(self.output.glob("*/transcript/karaoke.words.json")) | self.imported
        self.paths = sorted((p for p in paths if p.is_file()), key=lambda p: p.stat().st_mtime, reverse=True)
        self.groups = self.store.groups(self.paths)
        self.deleted = self.store.deleted()
        self.trash_button.setText("Back to projects" if self.trash_button.isChecked() else f"Trash ({len(self.deleted)})")
        self.player.set_projects(self.paths)
        self.recent = list(dict.fromkeys([p for p in self.recent if p in self.paths] + self.paths))[:3]
        self.update_recent()
        shown = self.deleted if self.trash_button.isChecked() else self.paths
        self.details = {p: (describe(p), cached_clip(p)) for p in shown}
        self.render()

    def card_actions(self, actions, path, versions):
        managed = self.store.managed(path)
        if len(versions) > 1:
            picker = button(f"{len(versions)} versions  ▾", lambda: None)
            picker.setObjectName("versions")
            menu = QMenu(picker)
            for version in versions:
                date = datetime.fromtimestamp(version.stat().st_mtime).strftime("%Y-%m-%d  %H:%M")
                title = version.parent.parent.name.replace("&", "&&")
                action = menu.addAction(f"{title}     ·     {date}", lambda p=version: self.choose_version(p))
                action.setCheckable(True)
                action.setChecked(version == path)
            picker.setMenu(menu)
            actions.addWidget(picker)
        else:
            actions.addWidget(QLabel("1 version" if managed else "Imported", objectName="detail"))
        actions.addStretch()
        more = button("•••", lambda: None)
        more.setObjectName("manage")
        more.setToolTip("Manage this version")
        menu = QMenu(more)
        if managed:
            menu.addAction("New version…", lambda: self.manage(path, "New version"))
            menu.addAction("Rename…", lambda: self.manage(path, "Rename"))
        menu.addAction("Duplicate…", lambda: self.manage(path, "Duplicate"))
        menu.addAction("Open folder", lambda: open_local(self, path.parent.parent))
        if managed:
            menu.addSeparator()
            label = "Delete version…" if len(versions) > 1 else "Delete project…"
            menu.addAction(label, lambda: self.manage(path, "Delete"))
            if len(versions) > 1:
                menu.addAction("Delete all versions…", lambda: self.manage(path, "Delete all"))
        more.setMenu(menu)
        actions.addWidget(more)

    def choose_version(self, path):
        if not path.is_file():
            self.refresh()
            return
        self.activate(path)
        self.render()

    def show_result(self, path):
        self.search.clear()
        self.trash_button.setChecked(False)
        self.refresh()
        self.activate(path)
        self.render()

    def manage(self, path, operation):
        if self.copy_job or self.jobs.active or self.export.busy:
            QMessageBox.information(self, operation, "Wait for the current job to finish.")
            return
        name = path.parent.parent.name
        new_name = None
        if operation in ("Delete", "Delete all"):
            if operation == "Delete all":
                group = next(group for group in self.groups.values() if path in group)
                names = "\n".join(p.parent.parent.name for p in group)
                message = f"Move all {len(group)} versions and their folders to Trash?\n\n{names}"
            else:
                message = f"Move “{name}” and its entire folder to Trash?\nOther versions will stay in Projects."
            confirm = QMessageBox.question(self, "Move to trash", message,
                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
            if confirm != QMessageBox.Yes:
                return
        else:
            suffix = {"New version": " - Version", "Duplicate": " - Copy"}.get(operation, "")
            suggestion = name + suffix
            number = 1
            while operation != "Rename" and (self.output / suggestion).exists():
                number += 1
                suggestion = f"{name}{suffix} ({number})"
            new_name, ok = QInputDialog.getText(self, operation, "Project folder name", text=suggestion)
            if not ok:
                return
        try:
            if operation in ("New version", "Duplicate"):
                self.copy_job = self.pool.submit(self.store.copy, path, new_name, version=operation == "New version")
                self.info.setText("Copying project…")
                self.timer.start(100)
            elif operation == "Restore":
                self.show_result(self.store.restore(path, new_name))
            else:
                self.move_project(path, new_name, whole_group=operation == "Delete all")
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, operation, str(exc))
            self.refresh()

    def move_project(self, path, name, *, whole_group=False):
        family = next(group for group in self.groups.values() if path in group)
        affected = family if whole_group else [path]
        active = self.active_path in affected
        if self.player.path in affected:
            self.player.clear_project(removed=True)
        try:
            if name is None:
                self.store.delete_versions(affected)
                replacement = None
            else:
                replacement = self.store.rename(path, name)
        except (ValueError, OSError):
            if active and self.active_path.is_file():
                self.player.load_project(self.active_path)
            raise

        self.imported.difference_update(affected)
        for field in (self.generate.original, self.generate.instrumental, self.generate.lyrics):
            value = field.value()
            if not value or "://" in value:
                continue
            current = Path(value).absolute()
            for old in affected:
                if current.is_relative_to(old.parent.parent):
                    relative = current.relative_to(old.parent.parent)
                    field.edit.setText(str(replacement.parent.parent / relative) if replacement else "")
                    break
        self.recent = [replacement if p in affected else p for p in self.recent if p not in affected or replacement]
        if getattr(self.generate, "project", None) in [p.parent.parent for p in affected]:
            self.generate.project = replacement.parent.parent if replacement else None
            self.generate.folder.setEnabled(bool(replacement))
            self.generate.open.setEnabled(bool(replacement))
            self.generate.status.setText(f"Saved to {self.generate.project}" if replacement else "Moved to trash.")
        if active:
            self.active_path = None
            self.active_label.setText("No project selected")
            self.active_label.setToolTip("")
            self.nav[self.editor_page].setEnabled(False)
            self.export.clear_project()
        if replacement and self.search.text().casefold() not in name.casefold():
            self.search.clear()
        self.refresh()
        if active:
            target = replacement or next((p for p in family if p not in affected and p.is_file()), None)
            if target:
                self.activate(target)
                self.render()

    def poll(self):
        if self.copy_job and self.copy_job.done():
            job, self.copy_job = self.copy_job, None
            try:
                path = job.result()
            except Exception as exc:
                QMessageBox.warning(self, "Copy failed", str(exc))
                self.refresh()
            else:
                if self.projects.isVisible() and self.store.managed(path):
                    self.show_result(path)
                else:
                    self.refresh()
        for artwork, job in list(self.pending.items()):
            if job.done():
                del self.pending[artwork]
                if not job.exception():
                    artwork.cover.loadFromData(job.result())
                    artwork.update()
        if not self.pending and not self.copy_job:
            self.timer.stop()

    def resizeEvent(self, event):
        if self.columns != self.column_count():
            self.render()

    def column_count(self):
        return min(4, max(1, (self.width()-self.sidebar.width()-10)//285))

    def render(self):
        self.pending = {}
        self.columns = self.column_count()
        pane = QWidget()
        grid = QGridLayout(pane)
        grid.setAlignment(Qt.AlignTop)
        grid.setSpacing(16)
        query = self.search.text().casefold()
        trash = self.trash_button.isChecked()
        groups = {p: [p] for p in self.deleted} if trash else self.groups
        projects = []
        for group, versions in groups.items():
            matches = [p for p in versions if query in p.parent.parent.name.casefold()]
            if matches:
                preferred = self.active_path if self.active_path in matches else self.preferred.get(group)
                projects.append((preferred if preferred in matches else matches[0], versions))
        if self.sort.currentIndex():
            projects.sort(key=lambda pair: pair[0].parent.parent.name.casefold())
        else:
            projects.sort(key=lambda pair: -pair[1][0].stat().st_mtime if pair[1][0].exists() else 0)
        for col in range(self.columns):
            grid.setColumnStretch(col, 1)
        for i, (path, versions) in enumerate(projects):
            card = button("", lambda p=path: self.manage(p, "Restore") if trash else self.open_project(p))
            card.setObjectName("card")
            card.setToolTip(str(path))
            card.setFixedHeight(256)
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
            metadata = QLabel(("Active   ·   " if path == self.active_path else "") + detail, objectName="detail")
            metadata.setAttribute(Qt.WA_TransparentForMouseEvents)
            stack.addWidget(metadata)
            actions = QHBoxLayout()
            stack.addLayout(actions)
            if trash:
                actions.addWidget(button("Restore…", lambda p=path: self.manage(p, "Restore")))
            else:
                self.card_actions(actions, path, versions)
            grid.addWidget(card, *divmod(i, self.columns))
        if not projects:
            empty = "Trash is empty." if trash else "Create a project or open karaoke.words.json."
            grid.addWidget(QLabel("No matching projects." if query else empty))
        count = f"{len(projects)} in trash" if trash else f"{len(projects)} projects  ·  {sum(len(v) for _, v in projects)} versions"
        self.info.setText(("Copying project…    ·    " if self.copy_job else "") + count + f"    ·    {self.output}")
        self.scroll.setWidget(pane)
        self.timer.start(100)


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("KaraokeMaker")
        self.prefs = preferences()
        width, height = self.prefs.get("width"), self.prefs.get("height")
        if type(width) is int and type(height) is int and 640 <= width <= 16384 and 420 <= height <= 16384:
            self.resize(width, height)
        else:
            self.resize(1340, 800)
        self.editor = None
        self.library = Library(self)
        QVBoxLayout(self).addWidget(self.library)

    def open_project(self, path, line=None):
        lib = self.library
        if lib.stack.currentWidget() is lib.settings and not lib.settings.can_leave():
            lib.check_navigation()
            return
        path = Path(path).resolve()
        if self.editor and self.editor.path == path:
            lib.check_navigation()
            return
        if not self.close_editor():
            return
        resume = 0
        if lib.player.path == path:
            resume = lib.player.pending_position
            if resume is None:
                resume = lib.player.media.position()
        try:
            editor = Editor(path, lib.output, self.open_export, self.back, lib.export.options(),
                            versions=lambda current: next((v for v in lib.groups.values() if current in v), []))
        except Exception as exc:
            lib.show_page(lib.projects)
            QMessageBox.warning(self, "Cannot open project", str(exc))
            return
        self.editor = editor
        zoom, speed = self.prefs.get("zoom"), self.prefs.get("speed")
        if type(zoom) is int and 2 <= zoom <= 60:
            editor.zoom.setValue(zoom)
        if type(speed) is int and 0 <= speed < editor.speed.count():
            editor.speed.setCurrentIndex(speed)
        editor.adjust.setChecked(self.prefs.get("adjust") is not False)
        self.from_player = lib.stack.currentWidget() is lib.player
        lib.activate(path)
        lib.editor_page.layout().addWidget(editor)
        editor.saved.connect(lib.activate)
        if self.from_player:
            editor.back_button.setText("←  Player")
        if resume or line is not None:
            editor.restore_position(resume)
        lib.show_page(lib.editor_page)

    def open_export(self, path):
        if self.library.export.busy:
            QMessageBox.information(self, "Export", "Another export is running.")
            return
        self.library.activate(path)
        self.library.navigate(self.library.export)

    def back(self):
        self.library.navigate(self.library.player if self.from_player else self.library.projects)

    def remember_editor(self):
        self.prefs.update(zoom=self.editor.zoom.value(), speed=self.editor.speed.currentIndex(),
                          adjust=self.editor.adjust.isChecked())
        if self.editor.alignment and not self.editor.alignment.done():
            self.library.outstanding.append(self.editor.alignment)

    def save_preferences(self):
        lib = self.library
        geometry = self.normalGeometry()
        changes = {key: self.prefs[key] for key in ("zoom", "speed", "adjust") if key in self.prefs}
        try:
            update_preferences(**changes, width=geometry.width(), height=geometry.height(),
                               settings_tab=lib.settings.tabs.tabText(lib.settings.tabs.currentIndex()),
                               maximized=self.isMaximized(), collapsed=lib.collapsed,
                               sort=lib.sort.currentText(), details=lib.generate.details.isChecked(),
                               auto_open=lib.generate.auto.isChecked(),
                               destination=lib.generate.destination.currentText())
        except OSError as exc:
            QMessageBox.warning(self, "Preferences", f"Could not save interface preferences. {exc}")

    def close_editor(self):
        if not self.editor:
            return True
        position = self.editor.scrub.value()
        if not self.editor.leave():
            return False
        self.remember_editor()
        if self.library.player.path == self.editor.path:
            self.library.player.resume_at(position)
        self.editor.hide()
        self.editor.deleteLater()
        self.editor = None
        return True

    def closeEvent(self, event):
        if self.library.media_library.job and not self.library.sidebar.isEnabled():
            QMessageBox.information(self, "Media Library", "Cancel the operation or wait for it to finish.")
            event.ignore()
            return
        if self.library.copy_job:
            QMessageBox.information(self, "Copying project", "Wait for the project copy to finish.")
            event.ignore()
            return
        if self.library.jobs.active or self.library.export.busy:
            QMessageBox.information(self, "Processing", "Cancel the active job or wait for it to finish before closing.")
            event.ignore()
            return
        if not self.library.settings.can_leave():
            event.ignore()
            return
        if self.editor and not self.editor.leave():
            event.ignore()
            return
        if self.editor:
            self.remember_editor()
        self.save_preferences()
        self.library.player.clear_project()
        self.library.design.release()
        self.library.design.canvas.shutdown()
        self.library.player.audience.stage.shutdown()
        self.library.settings.close_diagnostics()
        self.library.pool.shutdown(wait=False, cancel_futures=True)


def main():
    app = QApplication(sys.argv)
    from karaoke_app.infrastructure.build_info import semver
    app.setApplicationVersion(semver())
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    window = Window()
    if window.prefs.get("maximized") is False:
        window.show()
    else:
        window.showMaximized()
    return app.exec()
