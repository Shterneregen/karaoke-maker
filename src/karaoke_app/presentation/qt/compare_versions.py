"""Side-by-side lyric and timing review without switching the active project."""
from copy import deepcopy

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QHeaderView, QHBoxLayout,
    QLabel, QSizePolicy, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from karaoke_app.application.services.timing_accuracy import measure_timing_accuracy
from karaoke_app.application.services.timing_editor import display_time
from karaoke_app.application.services.version_comparison import compare_versions
from .forms import button


def _table():
    table = QTableWidget(0, 4)
    table.setHorizontalHeaderLabels(["Change", "From", "To", "Δ start / end (ms)"])
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.verticalHeader().hide()
    header = table.horizontalHeader()
    for column in (1, 2):
        header.setSectionResizeMode(column, QHeaderView.Stretch)
    table.setColumnWidth(0, 142)
    table.setColumnWidth(3, 160)
    table.setStyleSheet("""
        QTableWidget {background:#191c28; gridline-color:#393949; selection-background-color:#513478}
        QTableWidget::item {padding:5px}
        QTableWidget::item:selected {background:#513478; color:white}
        QHeaderView::section {background:#292638; color:#dfd7ff; padding:6px; border:none}
    """)
    return table


def _fill(table, rows, key):
    def describe(index, item):
        if item is None:
            return "—"
        times = f"{display_time(item['start'])} – {display_time(item['end'])}"
        label = item[key]
        if key == "word" and len(item.get("syllables", [])) > 1:
            label = " | ".join(f"{p['text']} ({round((p['end']-p['start'])*1000)} ms)"
                               for p in item["syllables"])
        return f"{index+1}   ·   {times}\n{label}"

    table.setRowCount(0)
    table.setRowCount(len(rows))
    for row, diff in enumerate(rows):
        delta = "—" if diff.delta is None else " / ".join(f"{n:+d}" if n else "0" for n in diff.delta)
        values = (diff.change, describe(diff.left, diff.before), describe(diff.right, diff.after), delta)
        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            if column == 0:
                colors = {"Added": "#76e5b4", "Removed": "#ff93a5", "Timing": "#83cfff",
                          "Text": "#ffda85", "Unchanged": "#aaaec6"}
                item.setForeground(QColor(colors.get(value, "#d5b1ff")))
            table.setItem(row, column, item)
    table.resizeRowsToContents()


class CompareVersionsDialog(QDialog):
    def __init__(self, editor, versions):
        super().__init__(editor)
        self.setWindowTitle("Compare versions")
        self.resize(1050, 660)
        self.pool = editor.pool
        self.job = None
        self.differences = []
        self.sources = list(dict.fromkeys([editor.path, *versions]))
        names = [path.parent.parent.name for path in self.sources]
        if editor.model.history:
            self.sources.insert(0, deepcopy(editor.model.lines))
            names.insert(0, names[0] + " (unsaved edits)")
        layout = QVBoxLayout(self)
        choices = QHBoxLayout()
        self.left, self.right = QComboBox(), QComboBox()
        for label, box in (("From", self.left), ("To", self.right)):
            choices.addWidget(QLabel(label))
            box.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            box.addItems(names)
            choices.addWidget(box, 1)
        self.left.setCurrentIndex(min(1, len(names)-1))
        layout.addLayout(choices)
        controls = QHBoxLayout()
        self.summary = QLabel()
        self.summary.setTextFormat(Qt.PlainText)
        self.summary.setWordWrap(True)
        controls.addWidget(self.summary, 1)
        self.only_changes = QCheckBox("Changed lines only")
        self.only_changes.setChecked(True)
        controls.addWidget(self.only_changes)
        layout.addLayout(controls)
        self.reviewed = QCheckBox("Use From as manually reviewed timings (same audio timeline)")
        layout.addWidget(self.reviewed)
        self.accuracy = QLabel()
        self.accuracy.setWordWrap(True)
        self.accuracy.setTextFormat(Qt.PlainText)
        layout.addWidget(self.accuracy)
        self.lines = _table()
        layout.addWidget(self.lines, 3)
        self.detail = QLabel("Words in the selected line")
        layout.addWidget(self.detail)
        self.words = _table()
        layout.addWidget(self.words, 2)
        footer = QHBoxLayout()
        footer.addWidget(QLabel("Time shift from left to right   ·   + later   ·   − earlier"), 1)
        footer.addWidget(button("Close", self.reject))
        layout.addLayout(footer)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.finished.connect(self.stop)
        self.left.currentIndexChanged.connect(self.compare)
        self.right.currentIndexChanged.connect(self.compare)
        self.only_changes.toggled.connect(self.populate)
        self.reviewed.toggled.connect(self.show_accuracy)
        self.lines.currentCellChanged.connect(self.show_words)
        self.compare()

    def stop(self):
        self.timer.stop()
        if self.job:
            self.job.cancel()
            self.job = None

    def compare(self):
        self.stop()
        self.differences = []
        self.reviewed.setChecked(False)
        self.reviewed.setEnabled(False)
        self.accuracy.hide()
        self.populate()
        a, b = self.left.currentIndex(), self.right.currentIndex()
        if len(self.sources) < 2:
            self.summary.setText("Make edits or create a linked version in Projects to compare this song.")
        elif a == b:
            self.summary.setText("Choose two different versions.")
        else:
            self.summary.setText("Comparing lyrics and timings…")
            self.job = self.pool.submit(compare_versions, self.sources[a], self.sources[b])
            self.timer.start(40)

    def poll(self):
        if not self.job or not self.job.done():
            return
        self.timer.stop()
        try:
            self.differences = self.job.result()
        except Exception as exc:
            self.summary.setText(f"Could not compare versions. {exc}")
            return
        changes = [d.change for d in self.differences if d.change != "Unchanged"]
        self.reviewed.setEnabled(True)
        added, removed = changes.count("Added"), changes.count("Removed")
        self.summary.setText(
            f"{len(changes)-added-removed} modified   ·   {added} added   ·   {removed} removed"
            if changes else "Lyrics and timings match to the millisecond.")
        self.populate()

    def show_accuracy(self, checked):
        self.accuracy.setVisible(checked)
        if not checked:
            return
        # Use the full comparison snapshot, including unchanged and rewrapped lines.
        try:
            report = measure_timing_accuracy(
                (d.before for d in self.differences if d.before is not None),
                (d.after for d in self.differences if d.after is not None),
            )
        except ValueError as exc:
            self.accuracy.setText(f"Cannot measure timing errors. {exc}")
            return

        def describe(label, stats):
            return (f"{label}   ·   Mean absolute error {stats.mae_ms:.1f} ms   ·   "
                    f"Bias {stats.bias_ms:+.1f} ms   ·   P95 {stats.p95_ms} ms   ·   "
                    f"Max {stats.maximum_ms} ms   ·   Within 100 ms {stats.within_100_ms_percent:.1f}%")

        self.accuracy.setText(f"Timing errors   ·   Words measured {report.word_count}\n"
                              + describe("Start", report.start) + "\n" + describe("End", report.end))

    def populate(self):
        self.visible = [d for d in self.differences
                        if not self.only_changes.isChecked() or d.change != "Unchanged"]
        _fill(self.lines, self.visible, "text")
        if self.visible:
            self.lines.selectRow(0)
        else:
            self.show_words(-1)

    def show_words(self, row):
        words = self.visible[row].words if row >= 0 else ()
        _fill(self.words, words, "word")
        self.detail.setText("Words in the selected line" if words or row < 0 else "No word timings for this line")
