"""Confirm optional downloads before starting a portable workflow."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event

from PySide6.QtCore import QEventLoop, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QGridLayout, QHeaderView, QLabel, QMessageBox,
    QProgressBar, QProgressDialog, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from karaoke_app.infrastructure import components, network, portable_models, storage, youtube_tools
from karaoke_app.infrastructure.portable_runtime import CPU, CUDA, ProcessingRuntime
from .storage import size_text
from .forms import button, check, combo, row


class InstallDialog(QDialog):
    progress = Signal(str, int)

    def __init__(self, parent, packages, *, remove=False, downloads_only=False):
        super().__init__(parent)
        self.remove = remove
        self.downloads_only = downloads_only
        self.setWindowTitle("Remove component" if remove else "Install components")
        if isinstance(packages[0], portable_models.Model):
            self.setWindowTitle("Remove model" if remove else "Prepare model")
        self.setMinimumWidth(420)
        self.cancel = Event()
        self.packages = packages
        self.label = QLabel("Preparing download...")
        self.bar = QProgressBar()
        self.stop = QPushButton("Cancel")
        self.stop.clicked.connect(self.reject)
        layout = QVBoxLayout(self)
        for widget in (self.label, self.bar, self.stop):
            layout.addWidget(widget)
        if remove:
            self.stop.hide()
            self.bar.setRange(0, 0)
            self.label.setText("Removing component files...")
        self.progress.connect(self.update_progress)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)

    def update_progress(self, text, value):
        if not self.cancel.is_set():
            self.label.setText(text)
            self.bar.setValue(value)

    def reject(self):
        if self.remove:
            return
        self.cancel.set()
        self.stop.setEnabled(False)
        self.label.setText("Cancelling installation...")

    def install(self):
        if self.remove:
            if isinstance(self.packages[0], portable_models.Model):
                return self.packages[0].remove()
            return components.remove(self.packages[0], downloads_only=self.downloads_only)
        total = sum(pkg.size for pkg in self.packages)
        done = 0
        for pkg in self.packages:
            label = pkg.title
            current = 0

            def report(count):
                nonlocal current
                current = count
                self.progress.emit(label, min(99, int(100 * (done + count) / total)))

            def status(text):
                nonlocal label
                label = text
                report(current)

            report(0)
            if isinstance(pkg, portable_models.Model):
                pkg.install(report, self.cancel.is_set, status)
            elif isinstance(pkg, ProcessingRuntime):
                pkg.install(report, self.cancel.is_set, status, repair=pkg.folder.exists())
            else:
                components.install(pkg, report, self.cancel.is_set, repair=pkg.folder.exists())
            done += pkg.size

    def poll(self):
        if self.task.done():
            self.timer.stop()
            self.done(int(not self.cancel.is_set() and self.task.exception() is None))

    def run(self):
        with ThreadPoolExecutor(max_workers=1) as pool:
            self.task = pool.submit(network.run_with_routes, network.snapshot(), self.install)
            self.timer.start(100)
            accepted = self.exec()
        error = self.task.exception()
        if error and not self.cancel.is_set():
            QMessageBox.warning(self.parent(), "Component operation failed", str(error))
        self.deleteLater()
        return bool(accepted)


def check_javascript(parent):
    pool = ThreadPoolExecutor(max_workers=1)
    task = pool.submit(youtube_tools.javascript)
    pool.shutdown(wait=False)
    progress = QProgressDialog("Checking JavaScript…", "Cancel", 0, 0, parent)
    progress.setModal(True)
    progress.setMinimumDuration(350)
    progress.setValue(0)
    loop = QEventLoop()
    timer = QTimer(progress)
    timer.timeout.connect(lambda: loop.quit() if task.done() else None)
    progress.canceled.connect(loop.quit)
    if not task.done():
        timer.start(40)
        loop.exec()
    timer.stop()
    progress.hide()
    progress.deleteLater()
    return task.result() if task.done() and not progress.wasCanceled() else None


def ensure_tools(parent, packages, *, manual=False):
    missing = []
    reason = ""
    for package in packages:
        if isinstance(package, components.DenoPackage):
            if not manual:
                js = check_javascript(parent)
                if js is None:
                    return False
                if js.path and (not js.managed or js.managed >= youtube_tools.deno_version(package)):
                    continue
                reason = js.detail + "\n\n"
            missing.append(package)
        elif components.config.PORTABLE and (manual or not package.ready()):
            if not manual and ((package is CPU and CUDA.ready()) or
                               (package is components.YTDLP and youtube_tools.updated())):
                continue
            missing.append(package)
    if not missing:
        return True
    names = "\n".join(p.title for p in missing)
    size = sum(p.size for p in missing) / 1024**2
    action = "Repair" if any(p.folder.exists() for p in missing) else "Install"
    if any(isinstance(p, components.DenoPackage) and p.ready() for p in missing):
        action = "Update"
    prompt = (f"{action} the following components? Download up to {size:.1f} MiB. "
              f"Saved downloads will be reused when possible.\n\n{names}")
    if action in ("Repair", "Update"):
        prompt += "\n\nSetup will replace the component folder after validation."
    for package in missing:
        if isinstance(package, ProcessingRuntime):
            prompt += (f"\n\nAllow {package.required_space // 1024**3} GiB free for setup. "
                       "Model weights download separately on first use.")
    if CUDA in missing:
        prompt += ("\n\nRequires a compatible NVIDIA GPU and driver. Auto will prefer CUDA after "
                   "verification. Existing CPU files will stay in place.")
    if QMessageBox.question(parent, "Install components", reason + prompt) != QMessageBox.Yes:
        return False
    return InstallDialog(parent, missing).run()


class ComponentManager(QWidget):
    """Portable installation actions. Both modes use the same diagnostics in Settings."""
    changed = Signal()

    def __init__(self, parent, allowed=lambda: True):
        super().__init__(parent)
        self.allowed = allowed
        self.rows = []
        if not components.config.PORTABLE:
            return
        grid = QGridLayout(self)
        self.sizes = {}
        self.removals = {}
        self.discards = {}
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.show_sizes)
        for index, pkg in enumerate((components.MEDIA, *components.YOUTUBE, CPU, CUDA)):
            row = index * 2
            state = QLabel()
            install = QPushButton()
            install.clicked.connect(lambda checked=False, item=pkg: self.install(item))
            remove = QPushButton()
            remove.clicked.connect(lambda checked=False, item=pkg: self.remove(item))
            self.removals[pkg] = remove
            discard = QPushButton("Discard")
            discard.setToolTip("Delete the saved download and keep the installed copy")
            discard.clicked.connect(lambda checked=False, item=pkg: self.remove(item, downloads_only=True))
            self.discards[pkg] = discard
            self.sizes[pkg] = (QLabel(), QLabel())
            name = "Managed Deno" if pkg is components.DENO else pkg.title
            title = QLabel(name + (" (fallback)" if pkg is components.YTDLP else ""), wordWrap=True)
            grid.addWidget(title, row, 0, 1, 4)
            grid.addWidget(state, row, 4, 1, 2)
            widgets = (QLabel(f"Download\n{size_text(pkg.size)}"), *self.sizes[pkg], install, remove, discard)
            for column, widget in enumerate(widgets):
                grid.addWidget(widget, row + 1, column)
            self.rows.append((pkg, state, install))
        self.refresh()

    def refresh(self):
        pool = ThreadPoolExecutor(max_workers=1)
        self.scans = {}
        for pkg, state, install in self.rows:
            present = pkg.folder.exists()
            cache = components.cache_folder(pkg)
            try:
                components.check_folder(cache)
                saved = cache.is_dir() and any(cache.iterdir())
            except (OSError, ValueError):
                saved = False
            state.setText("Installed" if pkg.ready() else "Incomplete" if present else "Not installed")
            install.setText("Resume" if saved else "Repair" if present else "Install")
            remove = self.removals[pkg]
            self.discards[pkg].setVisible(present and saved)
            remove.setEnabled(present or saved)
            remove.setText("Remove" if present else "Discard")
            installed, downloaded = self.sizes[pkg]
            for label, folder, title in ((installed, pkg.folder, "Installed size"), (downloaded, cache, "Saved download")):
                label.setText(f"{title}\n...")
                self.scans[label] = (title, pool.submit(components.disk_usage, folder))
        pool.shutdown(wait=False)
        self.timer.start(100)

    def show_sizes(self):
        for label, (title, task) in list(self.scans.items()):
            if task.done():
                value = "Unknown" if task.exception() else size_text(task.result())
                label.setText(f"{title}\n{value}")
                del self.scans[label]
        if not self.scans:
            self.timer.stop()

    def install(self, pkg):
        if self.allowed():
            ensure_tools(self, (pkg,), manual=True)
            self.refresh()
            self.changed.emit()

    def remove(self, pkg, *, downloads_only=False):
        if not self.allowed():
            return
        downloads_only = downloads_only or not pkg.folder.exists()
        title = "managed Deno" if pkg is components.DENO else pkg.title
        prompt = (f"Remove {title} and its saved downloads?\n\n{pkg.folder}\n\n"
                  "You can reinstall it later." if not downloads_only
                  else f"Discard saved downloads for {title}?")
        if QMessageBox.question(self, "Remove component", prompt,
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            InstallDialog(self, [pkg], remove=True, downloads_only=downloads_only).run()
            self.refresh()
            self.changed.emit()


class ModelManager(QWidget):
    changed = Signal()
    selected = Signal(str, str)

    def __init__(self, parent, allowed=lambda: True):
        super().__init__(parent)
        self.allowed = allowed
        self.portable = components.config.PORTABLE
        layout = QVBoxLayout(self)
        self.models = portable_models.catalog()
        self.offline = check("Use only portable models for local processing", storage.portable_enabled())
        self.offline.clicked.connect(self.switch)
        if self.portable:
            layout.addWidget(self.offline)
        else:
            self.offline.hide()
        layout.addWidget(QLabel("Prepare the Demucs and Whisper models selected in Settings. "
                                "For forced alignment, add the song language. "
                                + ("Enabling offline mode stops automatic model downloads." if self.portable else
                                   "Change the model location under Cached files."),
                                wordWrap=True))
        self.location = QLabel(wordWrap=True, objectName="detail")
        layout.addWidget(self.location)
        self.filter = combo(["All models", "Demucs", "Whisper", "Alignment", "Ready", "Shared", "Partial", "Available"])
        self.filter.currentIndexChanged.connect(self.filter_models)
        layout.addWidget(self.filter)
        self.table = QTableWidget(len(self.models), 5)
        self.table.setMinimumHeight(285)
        self.table.setHorizontalHeaderLabels(["Model", "Full size", "Installed", "Partial", "Status"])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for column in range(1, 5):
            self.table.setColumnWidth(column, 125)
        self.table.setStyleSheet("QTableWidget {background:#191c28; gridline-color:#393949; selection-background-color:#513478} QHeaderView::section {background:#292638; color:#dfd7ff; padding:4px}")
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        layout.addWidget(self.table)
        self.status = QLabel(wordWrap=True)
        layout.addWidget(self.status)
        self.install = button("Download", self.download, True)
        self.remove = button("Remove...", self.delete_model)
        self.use = button("Use for processing", self.choose_model)
        layout.addLayout(row(self.install, self.use, self.remove))
        self.table.itemSelectionChanged.connect(self.update_buttons)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.refresh()

    def choose_model(self):
        item = self.models[self.table.currentRow()]
        self.selected.emit(item.family, item.name)

    def filter_models(self):
        value = self.filter.currentText()
        for i, model in enumerate(self.models):
            status = self.table.item(i, 4)
            self.table.setRowHidden(i, value not in ("All models", model.family, status.text() if status else ""))
        if not self.table.selectedItems() or self.table.isRowHidden(self.table.currentRow()):
            self.table.clearSelection()
            for i in range(len(self.models)):
                if not self.table.isRowHidden(i):
                    self.table.selectRow(i)
                    break
        self.update_buttons()

    def switch(self, enabled):
        if not self.allowed():
            self.offline.setChecked(storage.portable_enabled())
            return
        try:
            storage.set_portable_models(enabled)
            self.changed.emit()
        except (ValueError, OSError) as exc:
            self.offline.setChecked(storage.portable_enabled())
            QMessageBox.warning(self, "Model storage unavailable", str(exc))
        self.refresh()

    def refresh(self):
        self.offline.setChecked(storage.portable_enabled())
        self.location.setText(str(storage.manager_root()))
        self.status.setText("Checking models...")
        self.inventory = []
        self.update_buttons()
        self.table.setEnabled(False)
        self.offline.setEnabled(False)
        pool = ThreadPoolExecutor(max_workers=1)
        root = storage.manager_root()
        models = self.models
        def inspect():
            return [model.inspect(root) for model in models], [m.shared_available() for m in models]

        self.task = pool.submit(inspect)
        pool.shutdown(wait=False)
        self.timer.start(100)

    def poll(self):
        if not self.task.done():
            return
        self.timer.stop()
        self.offline.setEnabled(True)
        if self.task.exception():
            self.status.setText(str(self.task.exception()))
            return
        self.inventory, self.shared = self.task.result()
        for index, (model, (ready, used, saved)) in enumerate(zip(self.models, self.inventory)):
            state = "Ready" if ready else "Partial" if saved or used else "Shared" if self.shared[index] else "Available"
            for col, value in enumerate((model.title, size_text(model.size), size_text(used), size_text(saved), state)):
                item = QTableWidgetItem(value)
                if col == 4:
                    colors = {"Ready": "#76e5b4", "Partial": "#ffd580", "Shared": "#acbbff"}
                    item.setForeground(QColor(colors.get(state, "#b9bfd2")))
                self.table.setItem(index, col, item)
        self.table.setEnabled(True)
        self.filter_models()
        if self.portable:
            self.status.setText("Offline model cache active." if storage.portable_enabled()
                                else "Enable portable models above to use these files. Existing caches stay in place.")
        else:
            self.status.setText("Managed model folder active." if storage.private_root() else
                                "Shared caches are read-only. Download to enable the managed folder shown above.")
        self.update_buttons()

    def update_buttons(self):
        index = self.table.currentRow()
        valid = 0 <= index < len(self.inventory) and not self.table.isRowHidden(index) and bool(self.table.selectedItems())
        self.use.setEnabled(valid)
        self.install.setEnabled(valid)
        ready, used, saved = self.inventory[index] if valid else (False, 0, 0)
        self.install.setText("Verify / repair" if ready else "Resume" if used or saved else "Download")
        if valid and not (used or saved) and self.shared[index]:
            self.install.setText("Copy from shared cache")
        self.remove.setEnabled(bool(used or saved))

    def download(self):
        if not self.allowed():
            return
        model = self.models[self.table.currentRow()]
        activate = not self.portable and not storage.private_root()
        prompt = (f"Prepare {model.title} in {storage.manager_root()}?\n\n"
                  f"Verified files from the shared cache will be copied when available. "
                  f"Download up to {size_text(model.size)} for missing or damaged files.")
        if activate:
            prompt += ("\n\nAfter successful setup, this will switch future jobs to this managed folder. "
                       "Other models may need to download again. Shared files stay in place.")
        if QMessageBox.question(self, "Prepare model", prompt) == QMessageBox.Yes:
            if InstallDialog(self, [model]).run() and activate:
                try:
                    storage.change_store(storage.manager_root().parent)
                except (ValueError, OSError) as exc:
                    QMessageBox.warning(self, "Model storage unavailable", str(exc))
            self.changed.emit()
            self.refresh()

    def delete_model(self):
        if not self.allowed():
            return
        model = self.models[self.table.currentRow()]
        if QMessageBox.question(self, "Remove model",
                                f"Remove {model.title} and its partial downloads from {storage.manager_root()}?",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            InstallDialog(self, [model], remove=True).run()
            self.refresh()
            self.changed.emit()
