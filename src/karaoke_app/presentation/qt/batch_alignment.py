"""Compare bounded Forced Alignment proposals before applying a single edit."""
from collections import deque

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPlainTextEdit,
    QPushButton, QVBoxLayout,
)

from karaoke_app.application.services.batch_alignment import flagged_regions, propose_alignment
from karaoke_app.application.services.timing_editor import TimingEditor, display_time
from karaoke_app.core.confidence import valid_score
from karaoke_app.application.services.timing_accuracy import boundary_deltas_ms
from karaoke_app.core.config import load_config
from .forms import button


class BatchAlignmentDialog(QDialog):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.target = self.context()
        self.snapshot = TimingEditor(editor.model.lines, editor.model.duration)
        self.issues = dict(editor.timeline.issues)
        self.envelope = editor.timeline.tracks.get("Vocals")
        self.regions = flagged_regions(self.snapshot.lines, self.issues)
        self.proposals = {}
        self.errors = {}
        self.pending = deque()
        self.job = None
        self.started = False
        self.selection = None
        self.setWindowTitle("Realign flagged regions")
        self.resize(880, 610)
        layout = QVBoxLayout(self)
        self.status = QLabel("Choose regions to analyze. The preview leaves the draft unchanged.")
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.listing = QListWidget()
        layout.addWidget(self.listing, 2)
        self.labels = []
        for first, last in self.regions:
            words = self.words(first, last)
            label = f"{display_time(words[0][1]['start'])}   ·   " + " ".join(w["word"] for _, w in words)
            self.labels.append(label)
            item = QListWidgetItem(label)
            item.setCheckState(Qt.Checked)
            self.listing.addItem(item)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        layout.addWidget(self.details, 3)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        self.all_button = button("Select all", lambda: self.check_all(True))
        self.clear = button("Clear", lambda: self.check_all(False))
        actions.addWidget(self.all_button)
        actions.addWidget(self.clear)
        actions.addStretch()
        actions.addWidget(button("Cancel", self.reject))
        self.run = button("Analyze checked", self.start, True)
        self.apply_button = button("Apply checked", self.apply_changes, True)
        actions.addWidget(self.run)
        actions.addWidget(self.apply_button)
        for control in self.findChildren(QPushButton):
            control.setAutoDefault(False)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.finished.connect(self.stop)
        self.listing.currentRowChanged.connect(self.show_details)
        self.listing.itemChanged.connect(self.update_buttons)
        self.listing.setCurrentRow(0)
        self.update_buttons()

    def context(self):
        return self.editor.path, self.editor.revision, self.editor.selected_range()

    def words(self, first, last):
        return [((i, j), word) for i in range(first[0], last[0]+1)
                for j, word in enumerate(self.snapshot.lines[i]["words"]) if first <= (i, j) <= last]

    def eligible(self, row):
        return not self.started or (row in self.proposals and self.proposals[row].changed)

    def checked(self):
        return [i for i in range(len(self.regions)) if self.eligible(i)
                and self.listing.item(i).checkState() == Qt.Checked]

    def check_all(self, checked):
        self.listing.blockSignals(True)
        for i in range(len(self.regions)):
            self.listing.item(i).setCheckState(Qt.Checked if checked and self.eligible(i) else Qt.Unchecked)
        self.listing.blockSignals(False)
        self.update_buttons()

    def update_buttons(self):
        count = len(self.checked())
        ready = self.job is None and self.target == self.context()
        self.run.setVisible(not self.started)
        self.run.setEnabled(ready and count > 0)
        self.apply_button.setVisible(self.started)
        self.apply_button.setEnabled(ready and count > 0)
        self.apply_button.setText(f"Apply checked ({count})")
        self.all_button.setEnabled(ready)
        self.clear.setEnabled(ready)

    def show_details(self, row):
        def confidence(value):
            return f"{value:.1%}" if valid_score(value) else "—"

        if row < 0:
            return
        result = self.proposals.get(row)
        text = [self.errors[row]] if row in self.errors else []
        for n, (key, word) in enumerate(self.words(*self.regions[row])):
            a, b = word["start"], word["end"]
            text.append(f"Line {key[0]+1}, word {key[1]+1}   ·   {word['word']}")
            text.append(f"Before   {display_time(a)} – {display_time(b)}   ·   {self.issues[key]}")
            if result:
                x, y, *score = result.times[n]
                text.append(f"After      {display_time(x)} – {display_time(y)}   ·   "
                            f"{result.issues.get(key, 'Passed checks')}")
                start, end = boundary_deltas_ms(word, dict(start=x, end=y))
                text.append(f"Start {start:+d} ms   ·   End {end:+d} ms   ·   "
                            f"CTC {confidence(word.get('ctc_score'))} → {confidence(score[0] if score else None)}")
            text.append("")
        self.details.setPlainText("\n".join(text))

    def start(self):
        if self.started or not self.checked() or self.target != self.context():
            return
        self.cfg = load_config()
        selected = set(self.checked())
        self.pending.extend(sorted(selected))
        self.total = len(self.pending)
        self.started = True
        self.check_all(False)
        self.listing.blockSignals(True)
        for row, label in enumerate(self.labels):
            item = self.listing.item(row)
            item.setFlags(item.flags() & ~Qt.ItemIsUserCheckable)
            if row not in selected:
                item.setText("Skipped   ·   " + label)
        self.listing.blockSignals(False)
        self.advance()

    def advance(self):
        if self.pending:
            self.row = self.pending.popleft()
            self.status.setText(f"Aligning region {self.total-len(self.pending)} of {self.total}… "
                                "Cancel discards results and stops the queue.")
            self.job = self.editor.pool.submit(propose_alignment, self.snapshot, self.regions[self.row],
                                               self.editor.path, self.editor.vocals, self.envelope, self.cfg)
            self.timer.start(80)
        else:
            self.timer.stop()
            count = sum(p.changed for p in self.proposals.values())
            self.status.setText(f"Changed: {count}   ·   Unchanged: {len(self.proposals)-count}   ·   "
                                f"Failed: {len(self.errors)}. Check the results to keep.")
        self.update_buttons()

    def poll(self):
        if not self.job or not self.job.done():
            return
        job, self.job = self.job, None
        if self.target != self.context():
            self.stop()
            self.status.setText("Project or selection changed. Reopen the review.")
            self.update_buttons()
            return
        row = self.row
        item = self.listing.item(row)
        try:
            result = self.proposals[row] = job.result()
        except Exception as exc:
            self.errors[row] = f"Alignment failed. {str(exc)[:500]}"
            label = "Failed"
        else:
            label = f"Flagged {len(result.times)} → {len(result.issues)}" if result.changed else "Unchanged"
            if result.changed:
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
        item.setText(label + "   ·   " + self.labels[row])
        if len(self.proposals) + len(self.errors) == 1 or row == self.listing.currentRow():
            self.listing.setCurrentRow(row)
            self.show_details(row)
        self.advance()

    def stop(self):
        self.timer.stop()
        self.pending.clear()
        if self.job:
            self.job.cancel()
            self.job = None

    def apply_changes(self):
        if not self.started or self.job or self.target != self.context():
            return
        batch = [(*self.regions[i], self.proposals[i].times) for i in self.checked()]
        try:
            self.selection = self.editor.model.apply_alignment_batch(batch)
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        if self.selection is not None:
            self.accept()
