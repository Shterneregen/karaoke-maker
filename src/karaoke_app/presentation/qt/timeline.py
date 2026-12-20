"""Paint only the visible interval of the song."""
import math

from PySide6.QtCore import Qt, QRectF, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QWidget

from karaoke_app.infrastructure import components
from karaoke_app.application.services.timing_editor import display_time
from karaoke_app.core.syllables import move_boundary
from karaoke_app.infrastructure.media.fragment import convert_time, timing_maps


def aligned_vocals(path, duration, folder):
    """Sample the original vocal envelope at backing-track timestamps, newest map first."""
    samples = envelope(path)
    maps = timing_maps(folder)
    if not maps:
        return samples
    result = []
    for frame in range(math.ceil(duration * 100)):
        t = convert_time(frame / 100, maps)
        index = round(t * 100)
        result.append(samples[index] if 0 <= index < len(samples) else 0)
    return result


def vocal_edge(samples, seconds, edge):
    """Find a nearby sustained attack (start) or release (end) on the 10 ms grid."""
    center = round(seconds * 100)
    candidates = []
    for i in range(max(4, center-12), min(len(samples)-3, center+13)):
        before, after = samples[i-4:i], samples[i:i+4]
        quiet, loud = (before, after) if edge == 0 else (after, before)
        low, high = sum(quiet)/4, sum(loud)/4
        if high < 6 or high < 2 * low or abs(i/100 - seconds) > .120001:
            continue
        threshold = low + .3 * (high - low)
        if sum(value > threshold for value in loud) < 3:
            continue
        if quiet[-1 if edge == 0 else 0] <= threshold < loud[0 if edge == 0 else -1]:
            candidates.append((abs(i/100 - seconds), i/100))
    return min(candidates)[1] if candidates else seconds


def envelope(path):
    # Decode low-rate mono samples in a separate process, independent of WAV encoding.
    import subprocess
    result = subprocess.run(
        [components.media_tool("ffmpeg"), "-v", "error", "-i", str(path), "-ac", "1", "-ar", "4000", "-f", "u8", "-"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, timeout=60,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    data = result.stdout
    return [max(max(chunk) - 128, 128 - min(chunk)) for i in range(0, len(data), 40)
            if (chunk := data[i:i+40])]


class Timeline(QWidget):
    syllables_changed = Signal(int, int, object)
    boundary_preview = Signal(float)
    marker_clicked = Signal(int)
    selected = Signal(int, object)
    extended = Signal(int, int)
    seek = Signal(float)
    changed = Signal(float, float)
    shifted = Signal(int)
    range_started = Signal()
    shift_preview = Signal(int)
    zoomed = Signal(int)

    def __init__(self, model):
        super().__init__()
        self.model = model
        self.span = 12
        self.time = self.left = 0
        self.tracks = {}
        self.beats = []
        self.selection = (0, None)
        self.issues = {}
        self.interval = None
        self.drag = None
        self.range_drag = None
        self.syllable_drag = None
        self.syllable_height = 0
        self.preview_lines = {}
        self.snap = False
        self.setMinimumHeight(180)
        self.setMouseTracking(True)
        self.setToolTip("Drag a syllable divider to adjust timing. Shift+click words to select a range. "
                        "Drag a single block edge to resize. Scroll to zoom, Shift+scroll to pan.")

    def pan(self, left):
        self.left = max(0, min(left, self.model.duration - self.span))
        self.update()

    def follow(self, t):
        self.time = t
        if not self.drag and not self.left <= t < self.left + self.span * .93:
            self.pan(t - self.span * .25)
        self.update()

    def zoom(self, span, anchor=None):
        if anchor is None:
            anchor = max(self.left, min(self.time, self.left + self.span))
        fraction = (anchor - self.left) / self.span
        self.span = max(2, min(60, span))
        self.pan(anchor - fraction * self.span)
        self.zoomed.emit(self.span)

    def wheelEvent(self, event):
        delta = event.angleDelta().y() or event.angleDelta().x()
        if not delta or self.drag:
            return
        direction = 1 if delta > 0 else -1
        if event.modifiers() & Qt.ShiftModifier:
            self.pan(self.left - direction * self.span / 6)
        else:
            anchor = self.left + max(0, event.position().x() - 90) / self.scale
            self.zoom(self.span - direction * max(1, round(self.span / 5)), anchor)
        event.accept()

    @property
    def scale(self):
        return max(1, self.width() - 90) / self.span

    def x(self, t):
        return 90 + (t - self.left) * self.scale

    def show_syllables(self, visible):
        self.syllable_height = 38 if visible else 0
        self.setMinimumHeight(180 + self.syllable_height)
        self.update()

    def blocks(self):
        for i, line in enumerate(self.model.lines):
            line = self.preview_lines.get(i, line)
            if line["end"] < self.left or line["start"] > self.left + self.span:
                continue
            for j, item in [(None, line), *enumerate(line["words"])]:
                x = self.x(item["start"])
                y = self.height() - self.syllable_height - (76 if j is None else 38)
                yield (i, j), item, QRectF(x, y, max(2, self.x(item["end"]) - x - 1), 33)

    def syllable_at(self, pos):
        if not self.syllable_height or pos.x() < 90 or not 5 <= self.height()-pos.y() <= 38:
            return None
        for key, word, rect in self.blocks():
            if key[1] is None or not rect.left() <= pos.x() <= rect.right()+1:
                continue
            parts = word["syllables"]
            handles = [(abs(pos.x()-self.x(p["end"])), n+1) for n, p in enumerate(parts[:-1])]
            distance, index = min(handles, default=(7, None))
            return key, index if distance <= 6 else None
        return None

    def draw_syllables(self, p, word, active):
        y = self.height()-38
        parts = word["syllables"]
        def position(t):
            if active and self.drag and not (self.syllable_drag or self.range_drag) and word["end"] > word["start"]:
                fraction = (t-word["start"])/(word["end"]-word["start"])
                t = self.drag[0] + fraction*(self.drag[1]-self.drag[0])
            return self.x(t)

        for n, part in enumerate(parts):
            x = position(part["start"])
            right = position(part["end"])
            rect = QRectF(x, y, max(1, right-x-1), 33)
            p.setPen(QColor("#ffcf46" if active else "#4cb8ae"))
            p.setBrush(QColor("#205653" if len(parts) > 1 else "#20343f"))
            p.drawRoundedRect(rect, 3, 3)
            p.setPen(Qt.white)
            visible = rect.intersected(QRectF(90, y, self.width()-90, 33))
            text = p.fontMetrics().elidedText(part["text"], Qt.ElideRight, max(0, int(visible.width())-8))
            p.drawText(visible, Qt.AlignCenter, text)
            if n+1 < len(parts):
                p.fillRect(QRectF(right-2, y+5, 3, 23), QColor("#afffef"))

    def marker_flags(self):
        labels = list(self.model.marker_labels())
        for i, marker in enumerate(self.model.markers):
            x = self.x(marker["time"])
            right = self.width()
            if i+1 < len(labels):
                right = min(right, self.x(self.model.markers[i+1]["time"])-2)
            if x < self.width() and x >= 90:
                yield i, labels[i], QRectF(x, 24, max(2, min(132, right-x)), 22)

    def marker_at(self, pos):
        if 24 <= pos.y() <= 46:
            return next((i for i, _, rect in self.marker_flags() if rect.contains(pos)), None)

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#13151e"))
        p.setPen(QColor("#c5c6da"))
        top = 52 if self.model.markers else 27
        bottom = self.height() - self.syllable_height
        h = (bottom - top - 79) / max(1, len(self.tracks))
        if self.model.markers:
            p.drawText(8, 41, "Sections")
        for k, label in enumerate(self.tracks):
            p.drawText(8, int(top + 8 + h * (k + .5)), label)
        p.drawText(8, bottom-54, "Lines")
        p.drawText(8, bottom-16, "Words")
        if self.syllable_height:
            p.drawText(8, self.height()-16, "Syllables")
        p.setClipRect(90, 0, self.width()-90, self.height())
        step = next((s for s in (100, 200, 500, 1000, 2000, 5000, 10000, 30000)
                     if s * self.scale >= 90000), 60000)
        for ms in range(int(self.left*1000)//step*step, int((self.left+self.span)*1000)+1, step):
            t = ms / 1000
            x = round(self.x(t))
            p.setPen(QColor("#343847"))
            p.drawLine(x, 22, x, self.height())
            p.setPen(QColor("#bec2d7"))
            p.drawText(x+3, 18, display_time(t)[:-2 if step < 1000 else -4])
        selected_line, selected_word = self.selection
        line = self.model.lines[selected_line]
        item = line if selected_word is None else line["words"][selected_word]
        a, b = self.drag[:2] if self.drag else (item["start"], item["end"])
        if self.interval:
            (i, j), (k, m) = self.interval
            a = self.preview_lines.get(i, self.model.lines[i])["words"][j]["start"]
            b = self.preview_lines.get(k, self.model.lines[k])["words"][m]["end"]
        p.fillRect(QRectF(self.x(a), 23, (b-a)*self.scale, bottom-101), QColor(255, 207, 70, 24))
        for k, (label, samples) in enumerate(self.tracks.items()):
            mid = int(top + (k + .5)*h)
            p.setPen(QColor("#a77cfb" if label == "Vocals" else "#5ac4fc"))
            for x in range(90, self.width(), 2):
                i = int((self.left + (x-90)/self.scale)*100)
                a = min(int(h*.46), int(max(samples[i:i+1+int(200/self.scale)], default=0)*h/135))
                p.drawLine(x, mid-a, x, mid+a)
        p.setPen(QColor(84, 232, 183, 155))
        for beat in self.beats:
            if self.left <= beat <= self.left + self.span:
                x = round(self.x(beat))
                p.drawLine(x, top, x, bottom-79)
                p.drawLine(x-2, top, x+2, top)
        for key, item, rect in self.blocks():
            active = key == self.selection
            if active and self.drag and not self.range_drag and not self.syllable_drag:
                rect.setLeft(self.x(self.drag[0]))
                rect.setRight(self.x(self.drag[1]))
            in_range = self.in_range(key)
            flagged = key in self.issues
            fill = "#803345" if flagged else "#60491b" if active or in_range else "#463262"
            border = "#ffcf46" if active or in_range else "#ff879b" if flagged else "#9669c9"
            p.setBrush(QColor(fill))
            p.setPen(QColor(border))
            p.drawRoundedRect(rect, 4, 4)
            if flagged:
                p.fillRect(QRectF(rect.x(), rect.y()+2, rect.width(), 3), QColor("#ff879b"))
            p.setPen(Qt.white)
            label = item.get("word", item.get("text", ""))
            visible = rect.intersected(QRectF(90, 0, self.width()-90, self.height()))
            text = p.fontMetrics().elidedText(label, Qt.ElideRight, max(0, int(visible.width())-10))
            p.drawText(visible, Qt.AlignCenter, text)
            if self.syllable_height and key[1] is not None:
                self.draw_syllables(p, item, active or in_range)
        colors = {"Verse": "#79caff", "Chorus": "#c6a4ff", "Instrumental": "#65dec0"}
        for i, label, rect in self.marker_flags():
            color = QColor(colors[self.model.markers[i]["kind"]])
            p.setPen(color)
            x = round(rect.x())
            p.drawLine(x, 46, x, bottom-78)
            p.fillRect(rect, color)
            p.setPen(QColor("#101116"))
            text = p.fontMetrics().elidedText(label, Qt.ElideRight, max(0, int(rect.width())-8))
            p.drawText(rect, Qt.AlignCenter, text)
        p.setPen(QColor("#ffdb38"))
        x = round(self.x(self.time))
        p.drawLine(x, 20, x, self.height())
        p.end()

    @staticmethod
    def edge(rect, x):
        margin = min(6, rect.width() / 3)
        if x - rect.left() < margin:
            return 0
        if rect.right() - x < margin:
            return 1
        return None

    def in_range(self, key):
        return key[1] is not None and self.interval and self.interval[0] <= key <= self.interval[1]

    def cancel_range_drag(self):
        if self.range_drag or self.syllable_drag:
            self.syllable_drag = None
            self.drag = self.range_drag = None
            self.preview_lines.clear()
            self.update()

    def mousePressEvent(self, event):
        pos = event.position()
        if pos.x() < 90 or event.button() != Qt.LeftButton:
            return
        marker = self.marker_at(pos)
        if marker is not None:
            self.marker_clicked.emit(marker)
            return
        hit = self.syllable_at(pos)
        if hit:
            key, edge = hit
            self.range_started.emit()
            self.selected.emit(*key)
            if edge is not None:
                i, j = key
                word = self.model.lines[i]["words"][j]
                self.syllable_drag = i, j, edge
                self.drag = [word["start"], word["end"]]
                self.origin = pos.x()
            return
        for key, item, rect in self.blocks():
            if rect.contains(pos):
                if key[1] is not None and event.modifiers() & Qt.ShiftModifier:
                    self.extended.emit(*key)
                    return
                self.edge_index = self.edge(rect, pos.x())
                self.origin = pos.x()
                self.original = item["start"], item["end"]
                self.drag = list(self.original)
                if self.in_range(key):
                    self.range_drag = key
                    self.offset_ms = 0
                    self.moved = False
                    try:
                        self.limits = self.model.shift_limits(*self.interval)
                    except ValueError:
                        self.limits = (0, 0)
                    self.range_started.emit()
                    return
                self.selected.emit(*key)
                return
        self.seek.emit(min(self.model.duration, self.left + (pos.x()-90)/self.scale))

    def mouseMoveEvent(self, event):
        x = event.position().x()
        if self.drag:
            if self.syllable_drag:
                i, j, edge = self.syllable_drag
                line = self.model.lines[i]
                words = line["words"].copy()
                original = words[j]["syllables"][edge-1]["end"]
                at = original + round((x-self.origin)/self.scale, 3)
                if self.snap and not event.modifiers() & Qt.AltModifier:
                    target = vocal_edge(self.tracks.get("Vocals", []), at, 0)
                    parts = words[j]["syllables"]
                    if parts[edge-1]["start"] < target < parts[edge]["end"]:
                        at = target
                try:
                    words[j] = move_boundary(words[j], edge, at)
                except ValueError:
                    return
                self.preview_lines[i] = dict(line, words=words)
                self.boundary_preview.emit(words[j]["syllables"][edge-1]["end"])
                self.update()
                return
            if self.range_drag:
                self.moved |= abs(x - self.origin) >= 3
                if self.moved:
                    low, high = self.limits
                    delta = round((x - self.origin) * 1000 / self.scale)
                    self.offset_ms = max(low, min(delta, high))
                    lines = self.model.shifted_lines(*self.interval, self.offset_ms)
                    self.preview_lines = dict(enumerate(lines, self.interval[0][0]))
                    self.shift_preview.emit(self.offset_ms)
                    self.update()
                return
            delta = round((x - self.origin) / self.scale, 3)
            a, b = self.original
            if self.edge_index is None:
                delta = max(-a, min(delta, self.model.duration - b))
                self.drag = [a + delta, b + delta]
            elif self.edge_index == 0:
                self.drag[0] = max(0, min(a + delta, b - .001))
            else:
                self.drag[1] = min(self.model.duration, max(b + delta, a + .001))
            if (self.snap and self.selection[1] is not None and self.edge_index is not None
                    and not event.modifiers() & Qt.AltModifier):
                edge = self.edge_index
                target = vocal_edge(self.tracks.get("Vocals", []), self.drag[edge], edge)
                if 0 <= target <= self.model.duration and (target < b if edge == 0 else target > a):
                    self.drag[edge] = target
            self.update()
            return
        hit = self.syllable_at(event.position())
        if hit:
            self.setCursor(Qt.SizeHorCursor if hit[1] is not None else Qt.PointingHandCursor)
            return
        if self.marker_at(event.position()) is not None:
            self.setCursor(Qt.PointingHandCursor)
            return
        for key, _, rect in self.blocks():
            if x >= 90 and rect.contains(event.position()):
                resize = not self.in_range(key) and self.edge(rect, x) is not None
                self.setCursor(Qt.SizeHorCursor if resize else Qt.OpenHandCursor)
                return
        self.setCursor(Qt.ArrowCursor)

    def mouseReleaseEvent(self, event):
        if self.drag and event.button() == Qt.LeftButton:
            if self.syllable_drag:
                i, j, _ = self.syllable_drag
                line = self.preview_lines.get(i)
                self.cancel_range_drag()
                if line:
                    self.syllables_changed.emit(i, j, line["words"][j]["syllables"])
                return
            if self.range_drag:
                key = self.range_drag
                self.cancel_range_drag()
                if self.moved:
                    self.shifted.emit(self.offset_ms)
                else:
                    self.selected.emit(*key)
                return
            a, b = self.drag
            self.drag = None
            if (a, b) != self.original:
                self.changed.emit(a, b)
            self.update()
