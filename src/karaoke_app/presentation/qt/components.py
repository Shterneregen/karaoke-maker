"""Confirm optional downloads before starting a portable workflow."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QDialog, QGridLayout, QLabel, QMessageBox, QProgressBar, QPushButton, QVBoxLayout

from karaoke_app.infrastructure import components
from karaoke_app.infrastructure.portable_runtime import CPU, CUDA, ProcessingRuntime


class InstallDialog(QDialog):
    progress = Signal(str, int)

    def __init__(self, parent, packages):
        super().__init__(parent)
        self.setWindowTitle("Install components")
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
        self.progress.connect(self.update_progress)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)

    def update_progress(self, text, value):
        if not self.cancel.is_set():
            self.label.setText(text)
            self.bar.setValue(value)

    def reject(self):
        self.cancel.set()
        self.stop.setEnabled(False)
        self.label.setText("Cancelling installation...")

    def install(self):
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
            if isinstance(pkg, ProcessingRuntime):
                pkg.install(report, self.cancel.is_set, status)
            else:
                components.install(pkg, report, self.cancel.is_set)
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
            QMessageBox.warning(self.parent(), "Installation failed", str(error))
        self.deleteLater()
        return bool(accepted)


def ensure_tools(parent, packages, *, manual=False):
    if not components.config.PORTABLE:
        return True
    missing = [p for p in packages if not p.ready() and not (p is CPU and not manual and CUDA.ready())]
    if not missing:
        return True
    names = "\n".join(p.title for p in missing)
    size = sum(p.size for p in missing) / 1024**2
    prompt = f"Download and install {size:.1f} MiB in the portable folder?\n\n{names}"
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
        for column, title in enumerate(("Component", "Download", "Status")):
            grid.addWidget(QLabel(title), 0, column)
        self.rows = []
        for row, pkg in enumerate((components.MEDIA, *components.YOUTUBE, CPU, CUDA), 1):
            state = QLabel()
            install = QPushButton("Install")
            install.clicked.connect(lambda checked=False, item=pkg: self.install(item))
            grid.addWidget(QLabel(pkg.title), row, 0)
            grid.addWidget(QLabel(f"{pkg.size / 1024**2:.1f} MiB"), row, 1)
            grid.addWidget(state, row, 2)
            grid.addWidget(install, row, 3)
            self.rows.append((pkg, state, install))
        grid.addWidget(QLabel("Choose CPU or optional NVIDIA CUDA processing. Each includes Python and ML libraries."),
                       len(self.rows) + 1, 0, 1, 4)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        grid.addWidget(close, len(self.rows) + 2, 3)
        self.refresh()

    def refresh(self):
        for pkg, state, install in self.rows:
            ready = pkg.ready()
            state.setText("Installed" if ready else "Not installed")
            install.setEnabled(not ready)

    def install(self, pkg):
        ensure_tools(self, (pkg,), manual=True)
        self.refresh()
