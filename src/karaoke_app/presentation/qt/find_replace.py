"""Review literal replacements before committing a single lyric edit."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QPushButton, QVBoxLayout,
)

from karaoke_app.application.services.timing_editor import display_time
from .forms import button


class FindReplaceDialog(QDialog):
    def __init__(self, parent, model):
        super().__init__(parent)
        self.model = model
        self.selection = None
        self.setWindowTitle("Find and replace lyrics")
        self.resize(720, 510)
        layout = QVBoxLayout(self)
        fields = QFormLayout()
        self.query = QLineEdit()
        self.replacement = QLineEdit()
        self.query.setPlaceholderText("Word or phrase")
        self.replacement.setPlaceholderText("Leave empty to remove matches")
        fields.addRow("Find", self.query)
        fields.addRow("Replace with", self.replacement)
        layout.addLayout(fields)
        options = QHBoxLayout()
        self.case = QCheckBox("Match case")
        self.whole = QCheckBox("Whole words")
        options.addWidget(self.case)
        options.addWidget(self.whole)
        options.addStretch()
        options.addWidget(button("Select all", lambda: self.check_all(Qt.Checked)))
        options.addWidget(button("Clear", lambda: self.check_all(Qt.Unchecked)))
        layout.addLayout(options)
        self.results = QListWidget()
        self.results.setWordWrap(True)
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        layout.addWidget(self.results)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.PlainText)
        layout.addWidget(self.summary)
        actions = QHBoxLayout()
        actions.addStretch()
        actions.addWidget(button("Cancel", self.reject))
        self.apply_button = button("Replace checked lines", self.apply_changes, True)
        actions.addWidget(self.apply_button)
        layout.addLayout(actions)
        # Enter in a search field must never apply a batch edit.
        for control in self.findChildren(QPushButton):
            control.setAutoDefault(False)
        self.excluded = set()
        self.query.textChanged.connect(self.new_search)
        self.case.toggled.connect(self.new_search)
        self.whole.toggled.connect(self.new_search)
        self.replacement.textChanged.connect(self.preview)
        self.results.itemChanged.connect(self.update_summary)
        self.preview()

    def parameters(self):
        return (self.query.text(), self.replacement.text(), self.case.isChecked(), self.whole.isChecked())

    def new_search(self):
        self.excluded.clear()
        self.preview()

    def preview(self):
        self.results.clear()
        self.matches = self.model.find_lyrics(*self.parameters()) if self.query.text().strip() else []
        for match in self.matches:
            time = display_time(self.model.lines[match.index]["start"])
            item = QListWidgetItem(f"Line {match.index+1}   ·   {time}   ·   {match.count}×\n"
                                   f"    {match.before}\n→  {match.after or '[empty line]'}")
            item.setCheckState(Qt.Unchecked if match.index in self.excluded else Qt.Checked)
            self.results.addItem(item)
        self.update_summary()

    def check_all(self, state):
        self.results.blockSignals(True)
        for row in range(self.results.count()):
            self.results.item(row).setCheckState(state)
        self.results.blockSignals(False)
        self.update_summary()

    def update_summary(self):
        self.excluded = {m.index for row, m in enumerate(self.matches)
                         if self.results.item(row).checkState() != Qt.Checked}
        self.checked = [m.index for m in self.matches
                        if m.index not in self.excluded and m.before.split() != m.after.split()]
        empty = any(not m.after and m.index not in self.excluded for m in self.matches)
        self.apply_button.setEnabled(bool(self.checked) and not empty)
        if not self.query.text().strip():
            message = "Enter text to preview changes across the song."
        elif not self.matches:
            message = "No matches."
        elif empty:
            message = "A line would be empty. Uncheck it or enter replacement text."
        else:
            message = (f"Matches: {sum(m.count for m in self.matches)}   ·   Lines: {len(self.matches)}"
                       f"   ·   Lines to change: {len(self.checked)}")
        self.summary.setText(message)

    def apply_changes(self):
        try:
            self.selection = self.model.replace_lyrics(*self.parameters(), self.checked)
        except ValueError as exc:
            self.summary.setText(str(exc))
            return
        if self.selection is not None:
            self.accept()
