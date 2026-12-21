"""Manage local media and model cache entries from Settings."""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QFileDialog, QHeaderView, QLabel,
                               QMessageBox, QTableWidget, QTableWidgetItem, QVBoxLayout)

from karaoke_app.infrastructure import storage
from .forms import button, open_local, row


def size_text(size):
    for unit in ("B", "KiB", "MiB", "GiB"):
        if size < 1024 or unit == "GiB":
            return f"{size:.1f} {unit}"
        size /= 1024


class StorageDialog(QDialog):
    def __init__(self, parent, pool):
        super().__init__(parent)
        self.setWindowTitle("Cache and model storage")
        self.resize(850, 530)
        self.pool = pool
        self.job = None
        self.changed = False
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
        self.refresh = button("Refresh", self.scan)
        layout.addLayout(row(self.choose, self.reset, self.refresh))
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Type", "Video ID or model", "Disk space"])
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
        self.done_button = button("Close", self.reject)
        layout.addLayout(row(self.open, self.remove, self.done_button))
        self.table.itemSelectionChanged.connect(self.update_buttons)
        self.scan()

    def reject(self):
        if not self.job:
            super().reject()

    def update_buttons(self):
        index = self.table.currentRow()
        valid = not self.job and 0 <= index < len(self.entries) and bool(self.table.selectedItems())
        self.open.setEnabled(valid)
        self.remove.setEnabled(valid and self.entries[index].removable)
        self.reset.setEnabled(not self.job and bool(storage.private_root()))
        for b in (self.choose, self.refresh, self.done_button, self.table):
            b.setEnabled(not self.job)

    def scan(self, operation=None, argument=None):
        def work():
            if operation:
                operation(argument)
            return storage.model_roots(), storage.inventory()

        self.status.setText("Updating storage...")
        self.job = self.pool.submit(work)
        self.update_buttons()
        self.timer.start(100)

    def poll(self):
        if not self.job.done():
            return
        self.timer.stop()
        job, self.job = self.job, None
        self.table.setRowCount(0)
        self.entries = []
        try:
            roots, self.entries = job.result()
        except Exception as exc:
            self.status.setText(f"Storage unavailable. {exc}")
            self.update_buttons()
            return
        mode = "KaraokeMaker model storage" if storage.private_root() else "Shared model caches (read-only)"
        if storage.portable_enabled():
            mode = "Portable models (offline)"
        self.location.setText(f"{mode}\n{roots[0]}\n{roots[1]}")
        self.table.setRowCount(len(self.entries))
        models = media = 0
        for index, entry in enumerate(self.entries):
            if entry.kind in ("Audio", "Video"):
                media += entry.size
            else:
                models += entry.size
            for column, value in enumerate((entry.kind, entry.label, size_text(entry.size))):
                item = QTableWidgetItem(value)
                item.setToolTip(str(entry.folder))
                self.table.setItem(index, column, item)
        self.status.setText(f"YouTube {size_text(media)}   |   Models {size_text(models)}")
        self.update_buttons()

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
            self.changed = True
            self.scan(storage.change_store, folder)

    def open_folder(self):
        open_local(self, self.entries[self.table.currentRow()].folder)

    def confirm_remove(self):
        entry = self.entries[self.table.currentRow()]
        warning = ("Recalculation may require the original audio." if entry.kind == "Audio" else
                   "Previews may require another download." if entry.kind == "Video" else
                   "This model may download again the next time it is needed.")
        if QMessageBox.question(self, "Remove cached files",
                                f"Permanently remove {entry.kind} / {entry.label} ({size_text(entry.size)}) "
                                f"from {entry.folder}?\n{warning}", QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) == QMessageBox.Yes:
            self.changed = True
            self.scan(storage.remove_entry, entry)
