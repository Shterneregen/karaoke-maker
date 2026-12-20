from bisect import bisect_left, bisect_right
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from html import escape
from time import monotonic
import wave

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap, QShortcut
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoSink
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QHBoxLayout, QInputDialog, QLabel, QMenu,
    QListWidget, QMessageBox, QSizePolicy, QSlider, QSpinBox, QVBoxLayout, QWidget,
)

from karaoke_app.application.services.timing_editor import MARKER_KINDS, TimingDraft, TimingEditor, display_time, parse_time
from karaoke_app.application.services.timing_quality import selection_confidence, timing_issues
from karaoke_app.infrastructure.media.fragment import align_fragment, align_syllables
from karaoke_app.infrastructure.media.instrumental import analyze_beats
from karaoke_app.core.config import APP_DIR, load_config
from karaoke_app.core.syllables import divide_word
from karaoke_app.infrastructure.media.player import load_recording_with_markers
from karaoke_app.infrastructure.media.video import VideoOptions, project_links
from karaoke_app.infrastructure.components import MEDIA
from karaoke_app.infrastructure.portable_runtime import CPU
from .timeline import Timeline, aligned_vocals, envelope
from .components import ensure_tools
from .forms import button
from .find_replace import FindReplaceDialog
from .lyric_review import LyricReviewDialog
from .compare_versions import CompareVersionsDialog
from .batch_alignment import BatchAlignmentDialog
from .design_canvas import DesignCanvas


def cached_clip(path):
    try:
        link = project_links(path).get("Original YouTube")
    except (OSError, ValueError, AttributeError):
        return None
    if link:
        clip = APP_DIR / "downloads/youtube" / link.split("=")[-1] / "video.mp4"
        if clip.is_file():
            return clip


class EditorCaptions(DesignCanvas):
    """Render the shared karaoke rows over the editor's existing video preview."""

    def __init__(self, options):
        super().__init__(monitor=True)
        style = replace(options.appearance, position="Center", countdown=False)
        self.options = replace(options, appearance=style)
        self.setMinimumSize(0, 0)
        self.setFixedHeight(90)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            p.fillRect(self.rect(), QColor(0, 0, 0, 155))
            p.setRenderHint(QPainter.Antialiasing)
            style = self.options.appearance
            scale = min(self.width()/1920, self.height()/(2*style.size + 44))
            center = style.row_geometry("", 0)[0]
            if style.next_line:
                center += (style.size + 22)/2
            p.translate(self.width()/2, self.height()/2)
            p.scale(scale, scale)
            p.translate(-960, -center)
            self.lyrics(p)
        finally:
            p.end()


class Editor(QWidget):
    saved = Signal(object)

    def __init__(self, path, output, open_export, back, options=VideoOptions(), versions=None):
        super().__init__()
        self.versions = versions
        self.path, self.output, self.open_export = path, output, open_export
        lines, self.audio, markers = load_recording_with_markers(path)
        with wave.open(str(self.audio)) as f:
            self.model = TimingEditor(lines, f.getnframes()/f.getframerate(), markers)
        self.draft = TimingDraft(path)
        self.draft_available = True
        self.draft_timer = QTimer(self)
        self.draft_timer.setSingleShot(True)
        self.draft_timer.timeout.connect(self.autosave)
        self.marks = None
        self.alignment = None
        self.revision = 0
        self.vocal_review = None
        self.vocals = next((path.parent.parent / "stems").rglob("vocals.wav"), None)
        self.player = QMediaPlayer(self)
        self.sound = QAudioOutput(self)
        self.player.setAudioOutput(self.sound)
        self.video = QMediaPlayer(self)
        self.sink = QVideoSink(self)
        self.video.setVideoSink(self.sink)
        self.until = None
        self.preview_timer = QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.setTimerType(Qt.PreciseTimer)
        self.preview_timer.timeout.connect(self.finish_preview)
        # Coalesce rapid scrubbing and consecutive edits before seeking the decoders.
        self.seek_timer = QTimer(self)
        self.seek_timer.setSingleShot(True)
        self.seek_timer.timeout.connect(self.apply_seek)

        layout = QVBoxLayout(self)
        header = QHBoxLayout()
        layout.addLayout(header)
        self.back_button = button("←  Projects", back)
        header.addWidget(self.back_button)
        self.title = QLabel(path.parent.parent.name)
        self.title.setMinimumWidth(1)
        header.addWidget(self.title, 1)
        self.marker_menu = button("Markers", lambda: None)
        menu = QMenu(self.marker_menu)
        for kind in MARKER_KINDS:
            menu.addAction(f"Mark {kind} here", lambda section=kind: self.mark_section(section))
        menu.addSeparator()
        self.remove_marker = menu.addAction("Remove current marker", self.delete_marker)
        self.marker_menu.setMenu(menu)
        self.marker_menu.setToolTip("Set a section at the playhead. Marking the same time changes its type.")
        header.addWidget(self.marker_menu)
        self.prev_marker = button("‹", lambda: self.step_marker(-1))
        self.prev_marker_key = QShortcut("Alt+Left", self)
        self.prev_marker_key.activated.connect(self.prev_marker.click)
        self.prev_marker.setToolTip("Previous marker (Alt+Left)")
        header.addWidget(self.prev_marker)
        self.marker_list = QComboBox()
        self.marker_list.setPlaceholderText("Jump to section")
        self.marker_list.setMinimumWidth(150)
        self.marker_list.setMaximumWidth(240)
        self.marker_list.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.marker_list.activated.connect(self.jump_marker)
        header.addWidget(self.marker_list, 1)
        self.next_marker = button("›", lambda: self.step_marker(1))
        self.next_marker_key = QShortcut("Alt+Right", self)
        self.next_marker_key.activated.connect(self.next_marker.click)
        self.next_marker.setToolTip("Next marker (Alt+Right)")
        header.addWidget(self.next_marker)
        self.draft_status = QLabel(objectName="detail")
        header.addWidget(self.draft_status)
        self.undo = button("↶  Undo", self.revert)
        self.undo.setShortcut("Ctrl+Z")
        header.addWidget(self.undo)
        self.redo = button("↷  Redo", self.repeat_edit)
        self.redo.setShortcut("Ctrl+Y")
        header.addWidget(self.redo)
        self.save_button = button("Save copy", self.save)
        self.save_button.setShortcut("Ctrl+S")
        header.addWidget(self.save_button)
        header.addWidget(button("Export MP4", self.export, True))

        body = QHBoxLayout()
        layout.addLayout(body, 3)
        center = QVBoxLayout()
        body.addLayout(center, 7)
        side = QVBoxLayout()
        body.addLayout(side, 4)
        lyric_tools = QHBoxLayout()
        side.addLayout(lyric_tools)
        self.line_count = QLabel(objectName="detail")
        lyric_tools.addWidget(self.line_count, 1)
        self.edit_button = button("Edit line", lambda: self.edit_text("line" if self.word is None else "word"))
        self.edit_button.setShortcut("F2")
        self.edit_button.setToolTip("Edit the selected line or word (F2)")
        lyric_tools.addWidget(self.edit_button)
        self.text_tools = button("Lyrics", lambda: None)
        menu = QMenu(self.text_tools)
        self.text_actions = {}
        self.copied_fragment = None
        menu.addAction("Find and replace…\tCtrl+H", self.find_replace)
        menu.addAction("Compare versions…", self.compare_versions)
        menu.addAction("Review missing and repeated words…", self.review_words)
        self.find_shortcut = QShortcut("Ctrl+H", self)
        self.find_shortcut.activated.connect(self.find_replace)
        menu.addSeparator()
        self.copy_action = menu.addAction("Copy timed fragment\tCtrl+C", self.copy_fragment)
        self.paste_action = menu.addAction("Paste at playhead\tCtrl+V", self.paste_fragment)
        self.paste_action.setEnabled(False)
        self.copy_shortcut = QShortcut("Ctrl+C", self)
        self.copy_shortcut.activated.connect(self.copy_fragment)
        self.paste_shortcut = QShortcut("Ctrl+V", self)
        self.paste_shortcut.setAutoRepeat(False)
        self.paste_shortcut.activated.connect(self.paste_fragment)
        for key, label in (("line", "Edit entire line…"), ("before", "Insert before word…"),
                           ("after", "Insert after word…"), ("delete", "Delete word"),
                           ("split", "Split before word"), ("merge", "Merge with next line")):
            self.text_actions[key] = menu.addAction(label, lambda op=key: self.edit_text(op))
        self.text_tools.setMenu(menu)
        self.text_tools.setToolTip("Copy timed lyrics (Ctrl+C), paste at the playhead (Ctrl+V) or edit words.")
        lyric_tools.addWidget(self.text_tools)
        self.lyrics = QListWidget()
        self.lyrics.setWordWrap(True)
        self.lyrics.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.lyrics.itemClicked.connect(lambda item: self.select(self.lyrics.row(item)))
        side.addWidget(self.lyrics, 1)
        self.screen = QLabel()
        self.screen.setMinimumSize(300, 160)
        self.screen.setAlignment(Qt.AlignCenter)
        self.screen.setObjectName("screen")
        self.screen.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        center.addWidget(self.screen, 1)
        overlay = QVBoxLayout(self.screen)
        overlay.addStretch()
        self.caption = EditorCaptions(options)
        overlay.addWidget(self.caption)
        self.tap_prompt = QLabel(objectName="caption")
        self.tap_prompt.setWordWrap(True)
        self.tap_prompt.setAlignment(Qt.AlignCenter)
        self.tap_prompt.hide()
        overlay.addWidget(self.tap_prompt)
        self.animation = QTimer(self)
        self.animation.setTimerType(Qt.PreciseTimer)
        self.animation.setInterval(16)
        self.animation.timeout.connect(self.animate_caption)
        # Convert frames on the UI thread after the decoder releases its locks.
        self.sink.videoFrameChanged.connect(self.frame, Qt.QueuedConnection)
        self.scrub = QSlider(Qt.Horizontal)
        self.scrub.setRange(0, round(self.model.duration*1000))
        self.scrub.actionTriggered.connect(lambda _: self.seek(self.scrub.sliderPosition()/1000))
        center.addWidget(self.scrub)
        controls = QHBoxLayout()
        center.addLayout(controls)
        self.play = button("▶", self.toggle, True)
        self.space = QShortcut("Space", self)
        self.space.setAutoRepeat(False)
        self.space.activated.connect(self.space_pressed)
        self.escape = QShortcut("Esc", self)
        self.escape.activated.connect(self.escape_pressed)
        controls.addWidget(self.play)
        self.next_line = button("Next", lambda: self.step(1))
        self.previous_line = button("Prev", lambda: self.step(-1))
        controls.addWidget(self.previous_line)
        controls.addWidget(self.next_line)
        self.clock = QLabel()
        controls.addWidget(self.clock)
        self.speed = QComboBox()
        for rate in (.5, .75, .9, 1, 1.25, 1.5, 2):
            self.speed.addItem(f"{rate:g}×", rate)
        self.speed.setCurrentIndex(3)
        self.speed.setToolTip("Preview speed")
        self.speed.currentIndexChanged.connect(self.set_speed)
        controls.addWidget(self.speed)
        volume = QSlider(Qt.Horizontal)
        volume.setToolTip("Volume")
        volume.setRange(0, 100)
        volume.setValue(100)
        volume.valueChanged.connect(lambda v: self.sound.setVolume(v/100))
        controls.addWidget(volume)

        inspector = QHBoxLayout()
        side.addLayout(inspector)
        self.selection_label = QLabel(objectName="detail")
        inspector.addWidget(self.selection_label)
        self.choice = QComboBox()
        self.choice.setMinimumWidth(90)
        self.choice.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.choice.activated.connect(lambda j: self.select(self.index, j-1 if j else None))
        inspector.addWidget(self.choice, 1)
        self.confidence = QLabel(objectName="detail")
        self.confidence.setWordWrap(True)
        self.confidence.setToolTip(
            "Whisper estimates word recognition probability. CTC averages aligned letter scores.\n"
            "Each mean covers only scored words in the selection (scored/total).\n"
            "These saved scores do not measure boundary accuracy or affect Sync checks.")
        side.addWidget(self.confidence)
        times = QHBoxLayout()
        side.addLayout(times)
        self.start, self.end = QDoubleSpinBox(), QDoubleSpinBox()
        for label, box in (("Start", self.start), ("End", self.end)):
            box.setDecimals(3)
            box.setRange(0, self.model.duration)
            box.setSingleStep(.01)
            box.setSuffix(" s")
            times.addWidget(QLabel(label, objectName="detail"))
            times.addWidget(box, 1)
        self.adjust = QCheckBox("Adjust neighbors")
        self.adjust.setChecked(True)
        options = QHBoxLayout()
        side.addLayout(options)
        options.addWidget(self.adjust)
        self.offset_label = QLabel("Offset")
        options.addWidget(self.offset_label)
        limit = round(self.model.duration * 1000)
        self.offset = QSpinBox(minimum=-limit, maximum=limit, suffix=" ms")
        self.offset.setToolTip("Negative moves earlier, positive moves later. Step by 1 ms.")
        options.addWidget(self.offset)
        self.loop = QCheckBox("Loop preview")
        options.addWidget(self.loop)
        actions = QHBoxLayout()
        side.addLayout(actions)
        self.preview_button = button("▶  Preview selection", self.preview)
        self.preview_button.setEnabled(False)
        actions.addWidget(self.preview_button)
        self.timing_menu = button("Shift", lambda: None)
        menu = QMenu(self.timing_menu)
        for ms in (-250, -50, 50, 250):
            menu.addAction(f"{ms:+d} ms", lambda checked=False, offset=ms: self.nudge(offset))
        menu.addSeparator()
        menu.addAction("Enter start and end…", self.enter_times)
        self.timing_menu.setMenu(menu)
        actions.addWidget(self.timing_menu)
        self.apply_button = button("Apply timing", lambda: self.change(self.start.value(), self.end.value()), True)
        actions.addWidget(self.apply_button)
        self.shift_button = button("Shift range", lambda: self.shift_range(self.offset.value()), True)
        actions.addWidget(self.shift_button)
        self.timeline = Timeline(self.model)
        self.timeline.selected.connect(self.select)
        self.timeline.extended.connect(self.extend)
        self.timeline.seek.connect(self.seek)
        self.timeline.marker_clicked.connect(self.jump_marker)
        self.timeline.changed.connect(self.change)
        self.timeline.syllables_changed.connect(self.apply_syllables)
        self.timeline.boundary_preview.connect(lambda t: self.status.setText("Boundary " + display_time(t)))
        self.timeline.range_started.connect(self.pause_range)
        self.timeline.shift_preview.connect(self.show_shift)
        self.timeline.shifted.connect(self.shift_range)
        review = QHBoxLayout()
        layout.addLayout(review)
        self.quality = QLabel()
        review.addWidget(self.quality)
        self.next_issue = button("Next issue", self.review_next)
        review.addWidget(self.next_issue)
        self.retry_flagged = button("Realign flagged…", self.batch_alignment)
        review.addWidget(self.retry_flagged)
        self.reason = QLabel(objectName="detail")
        self.reason.setMinimumWidth(1)
        review.addWidget(self.reason, 1)
        self.realign = button("Force align", self.start_alignment)
        review.addWidget(self.realign)
        tools = QHBoxLayout()
        layout.addLayout(tools)
        self.status = QLabel("Timeline")
        self.status.setMinimumWidth(1)
        tools.addWidget(self.status, 1)
        self.syllable_button = button("Syllables", lambda: None)
        menu = QMenu(self.syllable_button)
        self.split_selection = menu.addAction("Split selection automatically", self.auto_syllables)
        menu.addAction("Split entire song automatically", lambda: self.auto_syllables(True))
        menu.addSeparator()
        self.align_parts = menu.addAction("Force align syllables", lambda: self.start_alignment(syllables=True))
        self.align_song = menu.addAction("Force align syllables in entire song",
                                         lambda: self.start_alignment(syllables=True, whole_song=True))
        menu.setToolTipsVisible(True)
        menu.addSeparator()
        self.edit_divisions = menu.addAction("Edit word divisions…", self.edit_syllables)
        self.join_parts = menu.addAction("Join syllables", lambda: self.edit_syllables(True))
        menu.addSeparator()
        self.show_parts = menu.addAction("Show syllable track")
        self.show_parts.setCheckable(True)
        self.show_parts.toggled.connect(self.timeline.show_syllables)
        self.syllable_button.setMenu(menu)
        self.syllable_button.setToolTip("Suggest divisions for unsplit words or edit a selected word.")
        tools.addWidget(self.syllable_button)
        self.beat_times = []
        self.beats = QCheckBox("Beats")
        self.beats.setToolTip("Analyze the playback track and show beat guides without moving lyrics.")
        self.beats.toggled.connect(self.toggle_beats)
        tools.addWidget(self.beats)
        self.snap = QCheckBox("Snap to vocals")
        self.snap.setEnabled(False)
        self.snap.setToolTip("Requires an isolated vocals.wav track.")
        self.snap.toggled.connect(self.set_snap)
        tools.addWidget(self.snap)
        self.tap = button("Tap sync", self.start_taps)
        self.tap.setToolTip("Play from 2 seconds before the selected line. Tap Space for each word and once at the end.")
        self.tap.setEnabled(False)
        tools.addWidget(self.tap)
        self.mark_button = button("Mark [Space]", self.mark)
        self.mark_button.hide()
        tools.addWidget(self.mark_button)
        self.span_label = QLabel("12 s")
        tools.addWidget(self.span_label)
        self.zoom = QSlider(Qt.Horizontal)
        self.zoom.setRange(2, 60)
        self.zoom.setValue(50)
        self.zoom.setMaximumWidth(185)
        self.zoom.valueChanged.connect(lambda value: self.timeline.zoom(62-value))
        self.timeline.zoomed.connect(self.show_zoom)
        tools.addWidget(self.zoom)
        tools.addWidget(button("Reset", lambda: self.timeline.zoom(12)))
        layout.addWidget(self.timeline, 2)

        self.recover()
        self.show_parts.setChecked(any(len(w["syllables"]) > 1 for line in self.model.lines for w in line["words"]))
        self.refresh()
        self.initial_position = None
        self.select(0)
        self.player.positionChanged.connect(self.update_position)
        self.player.playbackStateChanged.connect(self.sync)
        self.player.errorOccurred.connect(lambda: self.status.setText(self.player.errorString()))
        self.play.setEnabled(False)
        self.player.mediaStatusChanged.connect(self.loaded)
        self.player.setSource(QUrl.fromLocalFile(str(self.audio)))
        # Avoid starting the video decoder for brief visits on the way to export.
        self.video_start = QTimer(self)
        self.video_start.setSingleShot(True)
        self.video_start.timeout.connect(self.start_video)
        self.video_start.start(350)
        self.pool = ThreadPoolExecutor(max_workers=2)
        vocals = self.vocals
        self.jobs = {}
        if vocals:
            self.jobs["Vocals"] = self.pool.submit(aligned_vocals, vocals, self.model.duration,
                                                   path.parent.parent / "alignment")
        if vocals != self.audio:
            self.jobs["Music"] = self.pool.submit(envelope, self.audio)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(100)

    def start_video(self):
        clip = cached_clip(self.path)
        if clip:
            self.video.mediaStatusChanged.connect(self.video_ready)
            self.video.setSource(QUrl.fromLocalFile(str(clip)))

    def video_ready(self, status):
        if status == QMediaPlayer.LoadedMedia:
            self.video.mediaStatusChanged.disconnect(self.video_ready)
            self.sync(self.player.playbackState())

    def toggle_beats(self, enabled):
        if enabled and not self.beat_times:
            if not ensure_tools(self, (CPU,)):
                self.beats.setChecked(False)
                return
            self.beats.setEnabled(False)
            self.beats.setText("Finding beats…")
            self.beat_target = self.path, self.revision
            self.jobs["Beats"] = self.pool.submit(analyze_beats, self.audio)
            self.timer.start(100)
            return
        self.timeline.beats = self.beat_times if enabled else []
        self.timeline.update()

    def finish_beats(self, job):
        self.beats.setEnabled(True)
        self.beats.setText("Beats")
        if self.beat_target != (self.path, self.revision):
            self.beats.setChecked(False)
            self.status.setText("Project changed. Run beat analysis again.")
        elif job.exception():
            self.beats.setChecked(False)
            self.status.setText(str(job.exception())[:120])
            self.status.setToolTip(str(job.exception()))
        else:
            bpm, self.beat_times = job.result()
            self.beats.setText(f"Beats · {bpm:g} BPM")
            self.toggle_beats(self.beats.isChecked())

    def poll(self):
        for label, job in list(self.jobs.items()):
            if job.done():
                del self.jobs[label]
                if label == "Beats":
                    self.finish_beats(job)
                    continue
                if job.exception():
                    self.status.setText(f"{label} waveform unavailable.")
                    self.status.setToolTip(str(job.exception()))
                else:
                    self.timeline.tracks[label] = job.result()
                    if label == "Vocals" and job.result():
                        self.snap.setEnabled(True)
                        self.snap.setToolTip("Snap word edges within 120 ms of a vocal transition. Hold Alt to bypass.")
                        self.check_quality()
                        self.populate_words()
                        self.selection_info()
                    self.timeline.update()
        if self.alignment and self.alignment.done():
            self.finish_alignment()
        if not self.jobs and not self.alignment:
            self.timer.stop()

    def frame(self, frame):
        if not frame.isValid():
            return
        if self.video.isPlaying() and frame.startTime() >= 0 and self.video.position() - frame.startTime()/1000 > 250:
            return
        image = frame.toImage().scaled(self.screen.size(), Qt.KeepAspectRatioByExpanding)
        self.screen.setPixmap(QPixmap.fromImage(image))

    def restore_position(self, ms):
        self.initial_position = ms/1000
        index = self.line_at(self.initial_position)
        self.select(index)
        self.seek(self.initial_position)

    def loaded(self, status):
        if status == QMediaPlayer.LoadedMedia:
            self.player.mediaStatusChanged.disconnect(self.loaded)
            self.play.setEnabled(True)
            self.preview_button.setEnabled(True)
            self.tap.setEnabled(True)
            self.seek(self.start.value() if self.initial_position is None else self.initial_position)

    def show_zoom(self, span):
        self.span_label.setText(f"{span} s")
        self.zoom.blockSignals(True)
        self.zoom.setValue(62-span)
        self.zoom.blockSignals(False)

    def step(self, direction):
        index = max(0, min(len(self.model.lines)-1, self.lyrics.currentRow() + direction))
        self.select(index)

    def refresh_markers(self):
        self.marker_times = [marker["time"] for marker in self.model.markers]
        self.marker_list.clear()
        for at, label in zip(self.marker_times, self.model.marker_labels()):
            self.marker_list.addItem(f"{label}   {display_time(at)}")
        self.marker_list.setEnabled(bool(self.marker_times))
        self.track_marker(self.timeline.time)
        self.timeline.update()

    def track_marker(self, at):
        following = bisect_right(self.marker_times, at)
        self.marker_list.setCurrentIndex(following-1)
        self.prev_marker.setEnabled(bisect_left(self.marker_times, at) > 0)
        self.next_marker.setEnabled(following < len(self.marker_times))
        self.remove_marker.setEnabled(following > 0)
        if following:
            self.remove_marker.setText("Remove " + self.marker_list.currentText())
        else:
            self.remove_marker.setText("Remove current marker")

    def mark_section(self, kind):
        try:
            if self.model.set_marker(self.timeline.time, kind):
                self.edited(markers_only=True)
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.status.setText(f"{kind} at {display_time(self.timeline.time)}")

    def delete_marker(self):
        index = self.marker_list.currentIndex()
        if index >= 0 and self.model.set_marker(self.marker_times[index], None):
            self.edited(markers_only=True)
            self.status.setText("Marker removed. Ctrl+Z to undo.")

    def step_marker(self, direction):
        at = self.timeline.time
        index = (bisect_left(self.marker_times, at)-1 if direction < 0
                 else bisect_right(self.marker_times, at))
        self.jump_marker(index)

    def jump_marker(self, index):
        if self.timeline.drag or not 0 <= index < len(self.marker_times):
            return
        at = self.marker_times[index]
        if not self.play.isEnabled():
            self.initial_position = at
        self.seek(at)
        self.timeline.pan(at - self.timeline.span * .25)
        self.status.setText(self.marker_list.currentText())

    def set_speed(self):
        rate = self.speed.currentData()
        self.player.setPlaybackRate(rate)
        self.video.setPlaybackRate(rate)
        if self.until is not None:
            self.preview_timer.start(max(0, round((self.until-self.player.position()) / rate)))

    def sync(self, state):
        playing = state == QMediaPlayer.PlayingState
        if playing:
            self.position_stamp = monotonic()
            self.animation.start()
        else:
            self.animation.stop()
            self.caption.time = self.timeline.time
            self.caption.update()
        self.play.setText("Ⅱ" if playing else "▶")
        if not self.video.source().isEmpty():
            if abs(self.video.position() - self.player.position()) > 120:
                self.video.setPosition(self.player.position())
            if playing:
                self.video.play()
            else:
                self.video.pause()

    def toggle(self):
        if self.marks is not None:
            self.cancel_taps()
            return
        self.preview_timer.stop()
        self.until = None
        if self.player.isPlaying():
            self.player.pause()
        else:
            if self.seek_timer.isActive():
                self.apply_seek()
            self.player.play()

    def seek(self, t):
        self.cancel_taps()
        self.preview_timer.stop()
        self.until = None
        self.target_ms = round(t*1000)
        self.seek_timer.start(35)
        self.show_position(self.target_ms)

    def apply_seek(self):
        self.seek_timer.stop()
        ms = self.target_ms
        if self.player.position() != ms:
            self.player.setPosition(ms)
        if not self.video.source().isEmpty():
            self.video.setPosition(ms)

    def update_position(self, ms):
        if self.seek_timer.isActive():
            return
        if self.until is not None and ms >= self.until:
            # Seek outside the decoder callback, including at the end of the track.
            self.preview_timer.start(0)
        self.show_position(ms)

    def line_at(self, seconds):
        return min(len(self.model.lines)-1, bisect_right(self.caption.ends, seconds))

    def animate_caption(self):
        if (self.marks is not None or self.seek_timer.isActive()
                or self.player.mediaStatus() != QMediaPlayer.BufferedMedia):
            return
        elapsed = min(.1, monotonic() - self.position_stamp)
        self.caption.time = self.timeline.time + elapsed * self.speed.currentData()
        self.caption.update()

    def show_position(self, ms):
        if not self.scrub.isSliderDown():
            self.scrub.setValue(ms)
        t = ms/1000
        self.clock.setText(display_time(t) + " / " + display_time(self.model.duration)[:-4])
        self.timeline.follow(t)
        self.track_marker(t)
        if self.marks is not None:
            if ms >= round(self.model.duration*1000):
                self.cancel_taps()
                self.status.setText("End of track. Tap sync cancelled.")
            else:
                return
        i = self.line_at(t)
        self.lyrics.setCurrentRow(i)
        self.previous_line.setEnabled(i > 0)
        self.next_line.setEnabled(i < len(self.model.lines)-1)
        self.position_stamp = monotonic()
        self.caption.time = t
        self.caption.update()

    def refresh(self, markers_only=False):
        self.refresh_markers()
        self.undo.setEnabled(bool(self.model.history))
        self.redo.setEnabled(bool(self.model.redo_history))
        self.save_button.setEnabled(bool(self.model.history))
        if markers_only:
            return
        self.caption.set_lines(self.model.lines, self.model.duration)
        self.caption.time = self.timeline.time
        count = len(self.model.lines)
        self.line_count.setText(f"{count} line" if count == 1 else f"{count} lines")
        self.check_quality()

    def check_quality(self):
        vocals = self.timeline.tracks.get("Vocals")
        issues = timing_issues(self.model.lines, self.model.duration, vocals)
        self.timeline.issues = issues
        flagged_lines = {i for i, _ in issues}
        current = self.lyrics.currentRow()
        self.lyrics.clear()
        for i, line in enumerate(self.model.lines):
            marker = "  !  " if i in flagged_lines else "    "
            self.lyrics.addItem(display_time(line["start"])[:-4] + marker + line["text"])
        if current >= 0:
            self.lyrics.setCurrentRow(current)
        count = sum(len(line["words"]) for line in self.model.lines)
        score = f"{(count-len(issues))/count:.0%}" if count else "—"
        mode = "Sync checks" if vocals else "Timing only"
        self.quality.setText(f"{mode}  {score}   ·   {len(issues)} of {count} flagged")
        self.quality.setToolTip("Share of words passing timing checks. Vocal activity is checked when available. "
                                "This is a review aid, not a measured alignment accuracy.")
        self.next_issue.setEnabled(bool(issues))
        self.retry_flagged.setEnabled(bool(issues and self.vocals))
        self.retry_flagged.setToolTip("Compare new timings for flagged words before applying."
                                      if self.vocals else "Requires vocals.wav. Recalculate timings in Player first.")
        self.timeline.update()

    def review_next(self):
        issues = self.timeline.issues
        if not issues:
            return
        current = (self.index, -1 if self.word is None else self.word)
        self.select(*next((key for key in issues if key > current), next(iter(issues))))
        if self.timeline.span > 5:
            self.timeline.zoom(5, self.start.value())
        self.timeline.pan(self.start.value() - self.timeline.span * .25)

    def selected_range(self):
        if self.timeline.interval:
            return self.timeline.interval
        if self.word is not None:
            return (self.index, self.word), (self.index, self.word)
        return (self.index, 0), (self.index, len(self.model.lines[self.index]["words"])-1)

    def selection_info(self):
        first, last = self.selected_range()
        self.confidence.setText("Model confidence   ·   " + selection_confidence(self.model.lines, first, last))
        range_selected = bool(self.timeline.interval)
        single = self.word is not None and not range_selected
        scope = "range" if range_selected else "word" if single else "line"
        self.split_selection.setText(f"Split {scope} automatically")
        self.split_selection.setEnabled(first <= last)
        self.edit_divisions.setEnabled(single)
        self.join_parts.setEnabled(single and len(self.model.lines[self.index]["words"][self.word]["syllables"]) > 1)
        self.edit_button.setEnabled(not range_selected)
        self.copy_action.setEnabled(first <= last)
        self.text_actions["line"].setEnabled(not range_selected)
        self.edit_button.setText("Edit line" if self.word is None else "Edit word")
        for key in ("before", "after", "delete"):
            self.text_actions[key].setEnabled(not range_selected and self.word is not None)
        self.text_actions["split"].setEnabled(not range_selected and bool(self.word))
        self.text_actions["merge"].setEnabled(not range_selected and self.index+1 < len(self.model.lines))
        only_word = len(self.model.lines[self.index]["words"]) == 1
        self.text_actions["delete"].setText("Delete line" if only_word else "Delete word")
        if only_word and len(self.model.lines) == 1:
            self.text_actions["delete"].setEnabled(False)
        for control in (self.start, self.end, self.apply_button):
            control.setEnabled(not range_selected)
        self.adjust.setVisible(not range_selected)
        self.apply_button.setVisible(not range_selected)
        self.timing_menu.setVisible(not range_selected)
        for control in (self.offset_label, self.offset, self.shift_button):
            control.setVisible(range_selected)
        issues = [reason for key, reason in self.timeline.issues.items() if first <= key <= last]
        hint = "Shift+click another word to select a range"
        if range_selected:
            try:
                low, high = self.model.shift_limits(first, last)
                hint = (f"Drag selected words or shift by {low:+d} to {high:+d} ms."
                        if low != high else "No gap available. Include adjacent words to move this range.")
                movable = low != high
            except ValueError as exc:
                hint = str(exc)
                movable = False
            self.offset.setEnabled(movable)
            self.shift_button.setEnabled(movable)
            self.shift_button.setToolTip(hint)
        message = issues[0] if issues else hint
        if len(issues) > 1:
            message += f" (+{len(issues)-1})"
        self.reason.setText(message)
        self.reason.setToolTip(message + "\n" + hint)
        self.realign.setEnabled(bool(self.vocals and first <= last and not self.alignment))
        self.align_parts.setText(f"Force align syllables in {scope}")
        self.align_parts.setEnabled(self.realign.isEnabled())
        self.align_song.setEnabled(bool(self.vocals and not self.alignment))
        for action in (self.align_parts, self.align_song):
            action.setToolTip("Use vocals to retime existing divisions and suggest missing ones. Keeps word edges."
                              if self.vocals else "Requires vocals.wav. Recalculate timings in Player first.")
        self.realign.setToolTip("Run Forced Alignment on the selection. Undo with Ctrl+Z." if self.vocals
                                 else "Requires vocals.wav. Recalculate timings in Player with the original song first.")
        if not self.alignment:
            scope = "range" if range_selected else "line" if self.word is None else "word"
            self.realign.setText(f"Force align {scope}")

    def pause_range(self):
        self.cancel_taps()
        self.player.pause()
        self.preview_timer.stop()
        self.until = None

    def extend(self, row, col):
        self.pause_range()
        anchor = (self.index, self.word if self.word is not None else 0)
        first, last = sorted((anchor, (row, col)))
        try:
            keys, _, _, _ = self.model.fragment(first, last)
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.timeline.interval = first, last
        self.offset.setValue(0)
        self.start.setValue(self.model.lines[first[0]]["words"][first[1]]["start"])
        self.end.setValue(self.model.lines[last[0]]["words"][last[1]]["end"])
        self.selection_label.setText(f"{len(keys)} WORDS" if len(keys) > 1 else "1 WORD")
        self.selection_info()
        self.timeline.update()

    def show_shift(self, offset_ms):
        self.status.setText(f"Range offset {offset_ms:+d} ms")

    def escape_pressed(self):
        if self.timeline.syllable_drag:
            self.timeline.cancel_range_drag()
            self.status.setText("Syllable edit cancelled.")
        elif self.timeline.range_drag:
            self.timeline.cancel_range_drag()
            self.status.setText("Range move cancelled.")
        else:
            self.cancel_taps()

    def shift_range(self, offset_ms):
        if not self.timeline.interval:
            return
        first, last = self.timeline.interval
        try:
            self.model.shift_range(first, last, offset_ms)
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        if offset_ms:
            self.edited()
            self.select(*first, last)
            self.show_shift(offset_ms)
        else:
            self.status.setText("Range unchanged. Check available space.")

    def batch_alignment(self):
        if self.alignment or self.timeline.drag or not self.vocals or not self.timeline.issues:
            return
        self.pause_range()
        if not ensure_tools(self, (MEDIA, CPU)):
            return
        dialog = BatchAlignmentDialog(self)
        if dialog.exec() and dialog.selection is not None:
            self.edited()
            self.select(*dialog.selection)
            self.status.setText("Applied checked regions. Ctrl+Z to undo the batch.")
        dialog.deleteLater()

    def start_alignment(self, *, syllables=False, whole_song=False):
        if self.alignment or not self.vocals:
            return
        first, last = self.selected_range()
        if syllables:
            batch = [(i, j, deepcopy(word)) for i, line in enumerate(self.model.lines)
                     for j, word in enumerate(line["words"]) if whole_song or first <= (i, j) <= last]
            worker, args = align_syllables, (batch, load_config())
            label = "syllables"
        else:
            try:
                _, words, start, end = self.model.fragment(first, last)
            except ValueError as exc:
                self.status.setText(str(exc))
                return
            worker, args = align_fragment, (words, start, end)
            label = str(len(words))
        self.pause_range()
        target = self.path, self.revision, first, last, syllables
        if not ensure_tools(self, (MEDIA, CPU)) or target[:2] != (self.path, self.revision):
            return
        self.alignment_target = target
        self.alignment = self.pool.submit(worker, self.path, self.vocals, *args)
        self.selection_info()
        self.realign.setText(f"Aligning {label}…")
        self.status.setText("Aligning syllables to vocals…" if syllables else "Forced Alignment in progress")
        self.timer.start(100)

    def finish_alignment(self):
        job, self.alignment = self.alignment, None
        path, revision, first, last, syllables = self.alignment_target
        self.selection_info()
        if (self.path != path or self.revision != revision or self.selected_range() != (first, last)
                or self.marks is not None or self.timeline.drag):
            self.status.setText("Selection or project changed. Alignment discarded.")
            return
        before = len(self.model.history)
        try:
            if syllables:
                changes, skipped = job.result()
                count = self.model.set_syllables(changes)
                if count:
                    self.edited()
                    self.selection_info()
                    self.show_parts.setChecked(True)
                message = f"Updated {count} words. Skipped {skipped} with weak or invalid timings."
                self.status.setText(message + (" Ctrl+Z to undo." if count else ""))
                return
            self.model.apply_alignment(first, last, job.result())
        except Exception as exc:
            self.status.setText(f"Alignment failed: {str(exc)[:100]}")
            self.status.setToolTip(str(exc))
            return
        if len(self.model.history) == before:
            self.status.setText("Timings unchanged.")
            return
        self.edited()
        was_range = self.timeline.interval
        self.select(first[0], first[1] if was_range else self.word)
        if was_range:
            self.extend(*last)
        self.status.setText("Aligned selection. Ctrl+Z to undo.")

    def set_snap(self, enabled):
        self.timeline.snap = enabled

    def space_pressed(self):
        if self.marks is not None:
            self.mark()
        elif self.play.isEnabled():
            self.toggle()

    def start_taps(self):
        if self.marks is not None:
            self.cancel_taps()
            return
        line = self.model.lines[self.index]
        if not line["words"]:
            self.status.setText("This line has no timed words.")
            return
        self.player.pause()
        self.seek(max(0, line["start"] - 2))
        self.apply_seek()
        self.marks = []
        self.tap.setText("Cancel [Esc]")
        self.mark_button.show()
        self.setFocus()
        self.lyrics.setCurrentRow(self.index)
        self.prompt_tap()
        self.player.play()

    def prompt_tap(self):
        words = self.model.lines[self.index]["words"]
        i = len(self.marks)
        prompt = f"{i+1}/{len(words)}  {words[i]['word']}" if i < len(words) else "End of line"
        self.status.setText(f"Space  ·  {prompt}")
        parts = [escape(word["word"]) for word in words]
        if i < len(parts):
            parts[i] = f'<b><font color="#ffdb30">{parts[i]}</font></b>'
        else:
            parts.append('<font color="#ffdb30">[End]</font>')
        self.caption.hide()
        self.tap_prompt.setText(" ".join(parts))
        self.tap_prompt.show()

    def cancel_taps(self):
        if self.marks is None:
            return
        self.marks = None
        self.tap_prompt.hide()
        self.caption.show()
        self.player.pause()
        self.tap.setText("Tap sync")
        self.mark_button.hide()
        self.status.setText("Timeline")
        self.show_position(self.player.position())

    def mark(self):
        if self.marks is None:
            return
        t = min(self.model.duration, self.player.position()/1000)
        if self.marks and t <= self.marks[-1]:
            return
        self.marks.append(t)
        self.setFocus()
        if len(self.marks) <= len(self.model.lines[self.index]["words"]):
            self.prompt_tap()
            return
        marks = self.marks
        self.cancel_taps()
        try:
            self.model.change(self.index, None, marks[0], marks[-1], self.adjust.isChecked(), marks)
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.edited()
        self.select(self.index)

    def recover(self):
        if not self.draft.path.exists():
            return
        try:
            recovered = self.draft.restore(self.model)
            choice = QMessageBox.question(self, "Recover edits",
                "Restore autosaved lyrics and timings? Discard permanently deletes the draft.",
                QMessageBox.Yes | QMessageBox.Discard, QMessageBox.Yes)
            if choice == QMessageBox.Discard:
                self.draft.path.unlink(missing_ok=True)
            else:
                self.model = self.timeline.model = recovered
                self.draft_status.setText("Draft restored")
        except (ValueError, OSError) as exc:
            self.draft_available = False
            self.draft_status.setText("Autosave off · incompatible draft")
            self.draft_status.setToolTip(str(exc))

    def edited(self, markers_only=False):
        if not markers_only:
            self.revision += 1
        self.refresh(markers_only)
        if not self.draft_available:
            return
        if not self.model.history:
            self.autosave()
        elif not self.draft_timer.isActive():
            self.draft_status.setText("Unsaved")
            self.draft_timer.start(1000)

    def autosave(self):
        self.draft_timer.stop()
        try:
            self.draft.write(self.model)
            self.draft_status.setText("Draft saved" if self.model.history else "")
        except OSError as exc:
            self.draft_status.setText("Autosave failed")
            self.draft_status.setToolTip(str(exc))

    def clear_draft(self):
        self.draft_timer.stop()
        if not self.draft_available:
            return
        try:
            self.draft.path.unlink(missing_ok=True)
            self.draft_status.clear()
        except OSError as exc:
            self.draft_status.setText("Draft retained")
            self.draft_status.setToolTip(str(exc))

    def select(self, index, word=None, last=None):
        self.timeline.cancel_range_drag()
        self.player.pause()
        self.index, self.word = index, word
        self.selection_label.setText(f"LINE {index+1:02}")
        self.timeline.selection = index, word
        self.timeline.interval = None
        line = self.model.lines[index]
        self.populate_words()
        item = line if word is None else line["words"][word]
        self.start.setValue(item["start"])
        self.end.setValue(item["end"])
        self.selection_info()
        self.seek(item["start"])
        if last is not None:
            self.extend(*last)

    def populate_words(self):
        self.choice.clear()
        self.choice.addItem("Entire line")
        self.choice.addItems([("!  " if (self.index, j) in self.timeline.issues else "") + w["word"]
                              for j, w in enumerate(self.model.lines[self.index]["words"])])
        self.choice.setCurrentIndex(0 if self.word is None else self.word+1)

    def preview(self):
        if self.start.value() >= self.end.value():
            self.preview_timer.stop()
            self.until = None
            self.player.pause()
            self.status.setText("Start must precede end.")
            return
        self.seek(self.start.value())
        self.apply_seek()
        self.until = round(self.end.value()*1000)
        self.player.play()
        duration = self.until - round(self.start.value()*1000)
        self.preview_timer.start(max(1, round(duration / self.speed.currentData())))

    def finish_preview(self):
        if self.until is None:
            return
        if self.loop.isChecked():
            self.preview()
        else:
            self.player.pause()
            self.seek(self.until / 1000)

    def copy_fragment(self):
        if self.timeline.drag or self.marks is not None:
            self.status.setText("Finish dragging or tap sync before copying.")
            return
        try:
            fragment = self.model.copy_fragment(*self.selected_range())
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.copied_fragment = fragment
        self.paste_action.setEnabled(True)
        length = fragment[-1][-1][2]
        self.status.setText(f"Copied {length:.3f} s. Move the playhead to a gap and press Ctrl+V.")

    def paste_fragment(self):
        if not self.copied_fragment:
            self.status.setText("Copy a line, word or range with Ctrl+C first.")
            return
        if self.timeline.drag or self.marks is not None:
            self.status.setText("Finish dragging or tap sync before pasting.")
            return
        at = self.timeline.time
        self.pause_range()
        try:
            selection = self.model.paste_fragment(at, self.copied_fragment)
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.edited()
        self.select(*selection)
        self.status.setText(f"Pasted at {display_time(at)}. Ctrl+Z to undo.")

    def compare_versions(self):
        if self.timeline.drag or self.marks is not None:
            self.status.setText("Finish the current edit before comparing versions.")
            return
        self.player.pause()
        self.preview_timer.stop()
        self.until = None
        dialog = CompareVersionsDialog(self, self.versions(self.path) if self.versions else [])
        dialog.exec()
        dialog.deleteLater()

    def auto_syllables(self, whole_song=False):
        if self.timeline.drag:
            return
        self.pause_range()
        try:
            count = self.model.split_syllables(None if whole_song else self.selected_range())
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        if count:
            self.edited()
            self.selection_info()
            self.show_parts.setChecked(True)
            self.status.setText(f"Split {count} {'word' if count == 1 else 'words'}. Drag a divider to adjust.")
        else:
            self.status.setText("No new divisions suggested. Select a word to edit its divisions.")

    def edit_syllables(self, join=False):
        if self.word is None or self.timeline.interval or self.timeline.drag:
            return
        self.pause_range()
        word = self.model.lines[self.index]["words"][self.word]
        texts = [word["word"]]
        if not join:
            value, ok = QInputDialog.getText(self, "Edit word divisions",
                                             "Insert | between syllables. Keep spelling and punctuation.",
                                             text="|".join(p["text"] for p in word["syllables"]))
            if not ok:
                return
            texts = value.split("|")
        try:
            parts = divide_word(word, texts)
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.apply_syllables(self.index, self.word, parts)

    def apply_syllables(self, i, j, parts):
        if self.model.set_syllables([(i, j, parts)]):
            self.edited()
            self.selection_info()
            self.show_parts.setChecked(True)
            self.status.setText("Syllables updated. Ctrl+Z to undo.")

    def review_words(self):
        if self.timeline.drag or self.alignment:
            self.status.setText("Finish dragging or alignment before reviewing lyrics.")
            return
        self.pause_range()
        dialog = LyricReviewDialog(self)
        if dialog.exec() and dialog.selection is not None:
            self.edited()
            self.select(*dialog.selection)
            self.status.setText("Lyrics updated. Ctrl+Z to undo.")
        dialog.deleteLater()

    def find_replace(self):
        if self.timeline.drag:
            return
        self.cancel_taps()
        self.player.pause()
        self.preview_timer.stop()
        self.until = None
        dialog = FindReplaceDialog(self, self.model)
        if dialog.exec():
            self.edited()
            self.select(*dialog.selection)
            count = len(dialog.checked)
            self.status.setText(f"Updated {count} {'line' if count == 1 else 'lines'}. Ctrl+Z to undo.")
        dialog.deleteLater()

    def edit_text(self, action):
        self.cancel_taps()
        self.player.pause()
        line = self.model.lines[self.index]
        text = ""
        if action in ("line", "word", "before", "after"):
            current = line["words"][self.word]["word"] if self.word is not None else ""
            if action == "line":
                title, text = "Edit line", line["text"]
            elif action == "word":
                title, text = "Edit word", current
            else:
                title = f"Insert {action} “{current}”"
            text, accepted = QInputDialog.getText(self, title, f"Line {self.index+1} · Lyrics", text=text)
            if not accepted:
                return
        try:
            selection = self.model.edit_text(self.index, self.word, action, text)
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        if selection is not None:
            self.edited()
            self.select(*selection)
            self.status.setText("Lyrics updated. Ctrl+Z to undo.")

    def nudge(self, ms):
        self.change(round(self.start.value() + ms/1000, 3), round(self.end.value() + ms/1000, 3))

    def enter_times(self):
        current = f"{display_time(self.start.value())}  {display_time(self.end.value())}"
        value, accepted = QInputDialog.getText(self, "Apply timing",
                                               "Start and end in seconds or mm:ss.sss, separated by a space",
                                               text=current)
        if not accepted:
            return
        try:
            start, end = map(parse_time, value.split())
        except (ValueError, OverflowError):
            self.status.setText("Enter two times, for example 01:10.000 01:12.500.")
            return
        self.change(start, end)

    def change(self, start, end):
        try:
            self.model.change(self.index, self.word, start, end, self.adjust.isChecked())
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.status.setText("Timeline")
        self.edited()
        self.select(self.index, self.word)

    def revert(self):
        selection = self.model.undo()
        self.edited(markers_only=selection is None)
        if selection is not None:
            self.select(*selection)
        else:
            self.status.setText("Marker change undone.")

    def repeat_edit(self):
        selection = self.model.redo()
        self.edited(markers_only=selection is None)
        if selection is not None:
            self.select(*selection)
        else:
            self.status.setText("Marker change redone.")

    def save(self):
        self.cancel_taps()
        try:
            project = self.model.save(self.path, self.audio, self.output)
        except Exception as exc:
            QMessageBox.warning(self, "Save copy", str(exc))
            return False
        self.clear_draft()
        self.path = project / "transcript/karaoke.words.json"
        self.vocals = next((project / "stems").rglob("vocals.wav"), None)
        self.draft = TimingDraft(self.path)
        if not self.draft_available:
            self.draft_status.clear()
            self.draft_available = True
        self.title.setText(project.name)
        self.model.history.clear()
        self.model.redo_history.clear()
        self.refresh()
        self.status.setText("Saved " + project.name)
        self.saved.emit(self.path)
        return True

    def export(self):
        if self.model.history and not self.save():
            return
        self.player.pause()
        self.open_export(self.path)

    def leave(self):
        self.cancel_taps()
        if self.model.history:
            choice = QMessageBox.question(self, "Unsaved edits", "Save changes to a new project?",
                                          QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
            if choice == QMessageBox.Cancel or (choice == QMessageBox.Save and not self.save()):
                return False
            if choice == QMessageBox.Discard:
                self.clear_draft()
        self.draft_timer.stop()
        self.timer.stop()
        self.animation.stop()
        self.seek_timer.stop()
        self.preview_timer.stop()
        self.video_start.stop()
        self.pool.shutdown(wait=False, cancel_futures=True)
        # Stop decoder callbacks before tearing down the preview and switching pages.
        self.player.playbackStateChanged.disconnect(self.sync)
        self.player.positionChanged.disconnect(self.update_position)
        self.sink.videoFrameChanged.disconnect(self.frame)
        self.video.setVideoSink(None)
        self.video.setSource(QUrl())
        self.player.setSource(QUrl())
        return True
