"""Manage local media and model cache entries from Settings."""
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QAbstractItemView, QWidget, QFileDialog, QHeaderView, QLabel,
                               QMessageBox, QTableWidget, QTableWidgetItem, QVBoxLayout)

from karaoke_app.infrastructure import storage
from .forms import button, open_local, row


def size_text(size):
    for unit in ("B", "KiB", "MiB", "GiB"):
        if size < 1024 or unit == "GiB":
            return f"{size:.1f} {unit}"
        size /= 1024


class CachePanel(QWidget):
    updated = Signal()

    def __init__(self, parent, pool, *, models, allowed):
        super().__init__(parent)
        self.models = models
        self.allowed = allowed
        self.pool = pool
        self.job = None
        self.entries = []
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        layout = QVBoxLayout(self)
        self.location = QLabel(wordWrap=True)
        self.location.setTextFormat(Qt.PlainText)
        self.location.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.location)
        self.choose = button("Choose model location...", self.choose_folder)
        self.reset = button("Use shared caches", lambda: self.switch(None))
        self.clear = button("Clear saved downloads...", self.clear_downloads)
        self.clear.setVisible(not models)
        self.clear.setEnabled(False)
        self.refresh = button("Refresh", self.scan)
        layout.addLayout(row(self.choose, self.reset, self.clear, self.refresh))
        self.choose.setVisible(models)
        self.reset.setVisible(models)
        self.table = QTableWidget(0, 3)
        self.table.setMinimumHeight(240)
        self.table.setHorizontalHeaderLabels(["Type", "Model" if models else "Recording", "Disk space"])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 145)
        self.table.setColumnWidth(2, 128)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setStyleSheet("""
            QTableWidget {background:#191c28; gridline-color:#393949; selection-background-color:#513478}
            QHeaderView::section {background:#292638; color:#dfd7ff; padding:6px; border:none}
        """)
        layout.addWidget(self.table)
        self.status = QLabel(wordWrap=True)
        self.status.setTextFormat(Qt.PlainText)
        layout.addWidget(self.status)
        self.open = button("Open folder", self.open_folder)
        self.remove = button("Remove selected...", self.confirm_remove)
        layout.addLayout(row(self.open, self.remove))
        self.table.itemSelectionChanged.connect(self.update_buttons)
        self.update_buttons()

    def update_buttons(self):
        index = self.table.currentRow()
        valid = not self.job and 0 <= index < len(self.entries) and bool(self.table.selectedItems())
        self.open.setEnabled(valid)
        self.remove.setEnabled(valid and self.entries[index].removable)
        self.reset.setEnabled(not self.job and bool(storage.private_root()))
        for b in (self.choose, self.refresh, self.table):
            b.setEnabled(not self.job)

    def scan(self, operation=None, *args):
        if self.job or (operation and not self.allowed()):
            return
        self.mutating = bool(operation)
        models = self.models

        def work():
            if operation:
                operation(*args)
            if models:
                return storage.model_roots(), list(storage.model_entries())
            return storage.space_summary(), list(storage.library_entries())

        self.clear.setEnabled(False)
        self.status.setText("Updating storage...")
        self.job = self.pool.submit(work)
        self.update_buttons()
        self.timer.start(100)

    def poll(self):
        if not self.job.done():
            return
        self.timer.stop()
        job, self.job = self.job, None
        if self.mutating:
            self.updated.emit()
        self.table.setRowCount(0)
        self.entries = []
        try:
            roots, self.entries = job.result()
        except Exception as exc:
            self.status.setText(f"Storage unavailable. {exc}")
            self.update_buttons()
            return
        if self.models:
            mode = "Managed model storage" if storage.private_root() else "Shared model caches (read-only)"
            if storage.portable_enabled():
                mode = "Portable models (offline)"
            self.location.setText(f"{mode}\n{roots[0]}\n{roots[1]}")
        else:
            self.clear.setEnabled(bool(roots.get("Saved downloads") or roots.get("Partial models")))
            self.location.setText("    |    ".join(f"{key}  {size_text(value)}" for key, value in roots.items()))
        self.table.setRowCount(len(self.entries))
        models = media = 0
        for index, entry in enumerate(self.entries):
            if not self.models:
                media += entry.size
            else:
                models += entry.size
            for column, value in enumerate((entry.kind, entry.label, size_text(entry.size))):
                item = QTableWidgetItem(value)
                item.setToolTip(str(entry.folder))
                self.table.setItem(index, column, item)
        if self.models:
            self.status.setText(f"Model files: {size_text(models)}")
        else:
            self.status.setText(f"Media: {size_text(media)}    |    Total listed: {size_text(sum(roots.values()) + media)}")
        self.update_buttons()

    def clear_downloads(self):
        if QMessageBox.question(self, "Clear saved downloads",
                                "Discard interrupted component and model downloads? "
                                "Installed components, model weights and YouTube media will stay in place.",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            self.scan(storage.clear_saved_downloads)

    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose parent folder for KaraokeMaker-models")
        if folder:
            self.switch(folder)

    def switch(self, folder):
        target = f"{folder}/KaraokeMaker-models" if folder else "the shared model caches"
        if QMessageBox.question(self, "Change model location",
                                f"Use {target} for future jobs? Existing files stay in place. "
                                "Missing weights may download again.", QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) == QMessageBox.Yes:
            self.scan(storage.change_store, folder)

    def open_folder(self):
        open_local(self, self.entries[self.table.currentRow()].folder)

    def confirm_remove(self):
        entry = self.entries[self.table.currentRow()]
        warning = ("Recalculation may require the original audio." if entry.kind == "Audio" else
                   "Previews may require another download." if entry.kind == "Video" else
                   "Saved title and cover will be removed." if entry.kind == "Metadata" else
                   "Saved subtitle files will be removed." if entry.kind.startswith("Subtitles") else
                   "This model may download again the next time it is needed.")
        if QMessageBox.question(self, "Remove cached files",
                                f"Permanently remove {entry.kind} / {entry.label} ({size_text(entry.size)}) "
                                f"from {entry.folder}?\n{warning}", QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) == QMessageBox.Yes:
            self.scan(storage.remove_entry, entry)
