"""Review possible omissions and repeats one explicit edit at a time."""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QListWidget, QVBoxLayout

from karaoke_app.application.services.lyric_review import review_words
from karaoke_app.application.services.timing_editor import display_time
from karaoke_app.core.config import load_config
from karaoke_app.infrastructure.media.fragment import recognize_vocals
from .forms import button


class LyricReviewDialog(QDialog):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.target = editor.path, editor.revision
        self.job = None
        self.selection = None
        self.setWindowTitle("Review missing and repeated words")
        self.resize(760, 500)
        layout = QVBoxLayout(self)
        intro = QLabel("Text checks flag adjacent repeats. Compare with vocals to check for missing words. "
                       "Whisper can mishear lyrics and repeats may be intentional.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.scan = button("Compare with vocals", self.analyze)
        self.scan.setEnabled(bool(editor.vocals))
        layout.addWidget(self.scan)
        self.status = QLabel()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.results = QListWidget()
        self.results.setWordWrap(True)
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        layout.addWidget(self.results)
        self.results.currentRowChanged.connect(self.update_action)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        actions.addStretch()
        close = button("Cancel", self.reject)
        self.apply_button = button("Apply selected change", self.apply_change, True)
        for control in (close, self.apply_button, self.scan):
            control.setAutoDefault(False)
        actions.addWidget(close)
        actions.addWidget(self.apply_button)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.finished.connect(self.stop)
        self.populate()

    def current(self):
        return self.target == (self.editor.path, self.editor.revision)

    def populate(self, observations=()):
        self.results.clear()
        lines = self.editor.model.lines
        self.suggestions = review_words(lines, observations)
        for item in self.suggestions:
            time = display_time(lines[item.line]["words"][item.word]["start"])
            self.results.addItem(f"Line {item.line+1}   ·   {time}   ·   {item.reason}\n"
                                 f"Before    {item.before}\nAfter       {item.after}")
        source = "Text and vocals" if observations else "Text only"
        message = f"{source}   ·   Suggestions: {len(self.suggestions)}"
        if not self.editor.vocals:
            message += "   ·   Missing vocals.wav. Recalculate timings in Player to obtain vocals."
        self.status.setText(message)
        self.update_action(self.results.currentRow())

    def update_action(self, row):
        self.apply_button.setEnabled(row >= 0 and self.job is None and self.current())

    def analyze(self):
        if self.job or not self.current():
            return
        cfg = load_config()
        try:
            stamp = self.editor.vocals.stat().st_mtime_ns
        except OSError as exc:
            self.status.setText(f"Cannot read vocals. {exc}")
            return
        # Reuse only the recognition pass. Rebuild proposals against the current draft.
        key = (self.editor.path, self.editor.vocals, stamp, cfg.language, cfg.whisper_model,
               cfg.device, cfg.compute_type)
        cached = self.editor.vocal_review
        if cached and cached[0] == key and not cached[1].cancelled():
            self.job = cached[1]
        else:
            self.job = self.editor.pool.submit(recognize_vocals, self.editor.path, self.editor.vocals, cfg)
            self.editor.vocal_review = key, self.job
        self.scan.setEnabled(False)
        self.apply_button.setEnabled(False)
        self.status.setText("Comparing vocals with Whisper… Closing leaves lyrics unchanged.")
        self.timer.start(80)

    def stop(self):
        self.timer.stop()
        if self.job:
            self.job.cancel()
            self.job = None

    def poll(self):
        if not self.job or not self.job.done():
            return
        job = self.job
        self.stop()
        if not self.current():
            self.status.setText("Project or lyrics changed. Reopen the review.")
            return
        try:
            self.populate(job.result())
        except Exception as exc:
            self.editor.vocal_review = None
            self.status.setText(f"Could not check vocals. {str(exc)[:240]}")
            self.scan.setEnabled(True)
            self.update_action(self.results.currentRow())

    def apply_change(self):
        row = self.results.currentRow()
        if row < 0 or self.job or not self.current():
            return
        item = self.suggestions[row]
        try:
            self.selection = self.editor.model.edit_text(item.line, item.word, item.action, item.text)
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        if self.selection is not None:
            self.accept()
