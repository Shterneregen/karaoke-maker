"""Confirm optional downloads before starting a portable workflow."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QDialog, QLabel, QMessageBox, QProgressBar, QPushButton, QVBoxLayout

from karaoke_app.infrastructure import components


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
        self.label.setText("Cancelling download...")

    def install(self):
        total = sum(pkg.size for pkg in self.packages)
        done = 0
        for pkg in self.packages:
            def report(count):
                self.progress.emit(pkg.title, int(100 * (done + count) / total))
            report(0)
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
    missing = [p for p in packages if not p.ready()]
    if not missing:
        if manual:
            QMessageBox.information(parent, "Components", "These tools are already installed.")
        return True
    names = "\n".join(p.title for p in missing)
    size = sum(p.size for p in missing) / 1024**2
    prompt = f"Download {size:.1f} MiB from GitHub Releases into the portable tools folder?\n\n{names}"
    if QMessageBox.question(parent, "Install components", prompt) != QMessageBox.Yes:
        return False
    return InstallDialog(parent, missing).run()
