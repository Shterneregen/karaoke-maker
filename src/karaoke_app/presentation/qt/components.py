"""Confirm optional downloads before starting a portable workflow."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QDialog, QGridLayout, QLabel, QMessageBox, QProgressBar, QPushButton, QVBoxLayout

from karaoke_app.infrastructure import components
from karaoke_app.infrastructure.portable_runtime import CPU, CUDA, ProcessingRuntime
from .storage import size_text


class InstallDialog(QDialog):
    progress = Signal(str, int)

    def __init__(self, parent, packages, *, remove=False, downloads_only=False):
        super().__init__(parent)
        self.remove = remove
        self.downloads_only = downloads_only
        self.setWindowTitle("Remove component" if remove else "Install components")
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
            repair = pkg.folder.exists()
            if isinstance(pkg, ProcessingRuntime):
                pkg.install(report, self.cancel.is_set, status, repair=repair)
            else:
                components.install(pkg, report, self.cancel.is_set, repair=repair)
            done += pkg.size

    def poll(self):
        if self.task.done():
            self.timer.stop()
            self.done(int(not self.cancel.is_set() and self.task.exception() is None))

    def run(self):
        with ThreadPoolExecutor(max_workers=1) as pool:
            self.task = pool.submit(self.install)
            self.timer.start(100)
            accepted = self.exec()
        error = self.task.exception()
        if error and not self.cancel.is_set():
            QMessageBox.warning(self.parent(), "Component operation failed", str(error))
        self.deleteLater()
        return bool(accepted)


def ensure_tools(parent, packages, *, manual=False):
    if not components.config.PORTABLE:
        return True
    missing = [p for p in packages if manual or (not p.ready() and not (p is CPU and CUDA.ready()))]
    if not missing:
        return True
    names = "\n".join(p.title for p in missing)
    size = sum(p.size for p in missing) / 1024**2
    action = "Repair" if any(p.folder.exists() for p in missing) else "Install"
    prompt = (f"{action} the following components? Download up to {size:.1f} MiB. "
              f"Saved downloads will be reused when possible.\n\n{names}")
    if action == "Repair":
        prompt += "\n\nSetup will replace the component folder after validation."
    for package in missing:
        if isinstance(package, ProcessingRuntime):
            prompt += (f"\n\nAllow {package.required_space // 1024**3} GiB free for setup. "
                       "Model weights download separately on first use.")
    if CUDA in missing:
        prompt += ("\n\nRequires a compatible NVIDIA GPU and driver. Auto will prefer CUDA after "
                   "verification. Existing CPU files will stay in place.")
    if QMessageBox.question(parent, "Install components", prompt) != QMessageBox.Yes:
        return False
    return InstallDialog(parent, missing).run()


class ComponentManager(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Component Manager")
        grid = QGridLayout(self)
        self.rows = []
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
            title = QLabel(pkg.title, wordWrap=True)
            grid.addWidget(title, row, 0, 1, 4)
            grid.addWidget(state, row, 4, 1, 2)
            widgets = (QLabel(f"Download\n{size_text(pkg.size)}"), *self.sizes[pkg], install, remove, discard)
            for column, widget in enumerate(widgets):
                grid.addWidget(widget, row + 1, column)
            self.rows.append((pkg, state, install))
        footer = len(self.rows) * 2
        grid.addWidget(QLabel("Repair replaces the installed copy after verification. "
                              "Retry to resume interrupted downloads.", wordWrap=True), footer, 0, 1, 4)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        grid.addWidget(close, footer, 4, 1, 2)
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
        ensure_tools(self, (pkg,), manual=True)
        self.refresh()

    def remove(self, pkg, *, downloads_only=False):
        downloads_only = downloads_only or not pkg.folder.exists()
        prompt = (f"Remove {pkg.title} and its saved downloads?\n\n{pkg.folder}\n\n"
                  "You can reinstall it later." if not downloads_only
                  else f"Discard saved downloads for {pkg.title}?")
        if QMessageBox.question(self, "Remove component", prompt,
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            InstallDialog(self, [pkg], remove=True, downloads_only=downloads_only).run()
            self.refresh()
