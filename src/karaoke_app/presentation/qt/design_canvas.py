"""Lightweight 16:9 preview using the exporter's 1920 × 1080 layout coordinates."""
from bisect import bisect_right
from math import ceil

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen, QTransform
from PySide6.QtWidgets import QSizePolicy, QWidget

from karaoke_app.core.subtitles import COUNT_IN_MS, COUNT_OUT_MS, alternating_cues, lyric_text, timed_segments


class DesignCanvas(QWidget):
    moved = Signal(int, int)

    def __init__(self, *, monitor=False):
        super().__init__()
        self.monitor = monitor
        self.setMinimumSize(320, 180)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.options = None
        self.frame = None
        self.samples = []
        self.set_lines([], 1)
        self.drag_offset = None
        if not monitor:
            self.setCursor(Qt.SizeAllCursor)

    def set_lines(self, lines, duration):
        self.lines = lines
        self.ends = [line["end"] for line in lines]
        self.cues = alternating_cues(lines)
        self.ends_cs = [round(end*100) for end in self.ends]
        self.duration = max(.001, duration)
        self.time = 0
        self.update()

    def viewport(self):
        scale = min(self.width()/1920, self.height()/1080)
        return QRectF((self.width()-1920*scale)/2, (self.height()-1080*scale)/2, 1920*scale, 1080*scale)

    def mousePressEvent(self, event):
        rect = self.viewport()
        if not self.monitor and event.button() == Qt.LeftButton and self.options and rect.contains(event.position()):
            y = (event.position().y()-rect.top())*1080/rect.height()
            x = (event.position().x()-rect.left())*1920/rect.width()
            style = self.options.appearance
            self.drag_offset = x-style.center_x, y-style.row_geometry("", 0)[0]

    def mouseMoveEvent(self, event):
        if self.drag_offset is not None:
            rect = self.viewport()
            x = (event.position().x()-rect.left())*1920/rect.width() - self.drag_offset[0]
            y = (event.position().y()-rect.top())*1080/rect.height() - self.drag_offset[1]
            self.moved.emit(max(240, min(1680, round(x))), max(80, min(855, round(y))))

    def mouseReleaseEvent(self, event):
        self.drag_offset = None

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            if self.monitor:
                # The operator keeps a centered, readable view without a second video decoder.
                gradient = QLinearGradient(0, 0, self.width(), self.height())
                gradient.setColorAt(0, QColor("#372461"))
                gradient.setColorAt(1, QColor("#0c1930"))
                p.fillRect(self.rect(), gradient)
                scale = min(self.width()/1920, self.height()/540)
                p.translate(self.width()/2, self.height()/2)
                p.scale(scale, scale)
                p.translate(-960, -540)
                p.setRenderHint(QPainter.Antialiasing)
                self.lyrics(p)
                return
            p.fillRect(self.rect(), QColor("#090a10"))
            if not self.options:
                return
            rect = self.viewport()
            p.translate(rect.topLeft())
            p.scale(rect.width()/1920, rect.height()/1080)
            p.setClipRect(QRectF(0, 0, 1920, 1080))
            p.setRenderHint(QPainter.Antialiasing)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            self.background(p)
            self.lyrics(p)
            a = self.options.appearance
            if a.progress:
                base = QColor(a.text)
                base.setAlpha(68)
                p.fillRect(0, 1071, 1920, 9, base)
                p.fillRect(0, 1071, round(1920*self.time/self.duration), 9, QColor(a.highlight))
        finally:
            p.end()

    def background(self, p):
        options = self.options
        if self.frame is not None and not self.frame.isNull():
            p.fillRect(0, 0, 1920, 1080, Qt.black)
            scale = min(1920/self.frame.width(), 1080/self.frame.height())
            w, h = self.frame.width()*scale, self.frame.height()*scale
            p.drawImage(QRectF((1920-w)/2, (1080-h)/2, w, h), self.frame)
        elif options.source in ("Solid color", "Visualizer"):
            p.fillRect(0, 0, 1920, 1080, QColor(options.background))
            if options.source == "Visualizer":
                cursor = round(self.time*100)
                for i, level in enumerate(self.samples[cursor:cursor+120]):
                    h = level*6
                    p.fillRect(i*16, 1080-h, 12, h, QColor("#375cbd"))
        else:
            gradient = QLinearGradient(0, 0, 1920, 1080)
            gradient.setColorAt(0, QColor(options.background))
            gradient.setColorAt(1, QColor("#594189"))
            p.fillRect(0, 0, 1920, 1080, gradient)
        p.fillRect(0, 0, 1920, 1080, QColor(0, 0, 0, round(options.darken*2.55)))

    def lyrics(self, p):
        cs = round(self.time*100, 6)
        i = bisect_right(self.ends_cs, cs)
        a = self.options.appearance
        if a.alternating:
            for index in range(max(0, i-2), min(len(self.lines), i+2)):
                cue = self.cues[index]
                opacity = cue.opacity(cs)
                if opacity:
                    self.draw_row(p, self.lines[index], cue.slot, singing=cs >= cue.start,
                                  opacity=opacity)
        if i >= len(self.lines):
            return
        line = self.lines[i]
        slot = self.cues[i].slot if a.alternating else 0
        start = self.cues[i].start
        if cs < start:
            last = self.ends_cs[i-1] if i else 0
            if start-cs <= 300:
                if not a.alternating:
                    self.draw_row(p, line, slot)
                if a.countdown and start-last >= 300:
                    digit = ceil((start-cs)/100)
                    ms = (cs-start+digit*100)*10
                    p.save()
                    p.setOpacity(min(1., ms/COUNT_IN_MS, (1000-ms)/COUNT_OUT_MS))
                    self.draw_text(p, str(digit), a.countdown_y, 104, True)
                    p.restore()
            elif i and a.countdown and start-last >= 800 and cs >= last+50:
                self.draw_row(p, {"text": "Instrumental"}, slot, dim=True)
            return
        if a.alternating:
            return
        self.draw_row(p, line, slot, singing=True)
        if a.next_line and i+1 < len(self.lines) and self.lines[i+1]["start"]-line["end"] < 5:
            self.draw_row(p, self.lines[i+1], 1-slot, dim=True)

    def draw_row(self, p, line, slot, singing=False, dim=False, opacity=1.):
        a = self.options.appearance
        timed = singing and a.mode != "Line" and line.get("words")
        text = lyric_text(line, a.mode) if singing or a.alternating else line["text"]
        y, size = a.row_geometry(line["text"], slot, dim)
        p.save()
        p.setOpacity(1 - 0x44/255 if dim else opacity)
        self.draw_text(p, text, y, size, singing, line if timed else None, a.center_x)
        p.restore()

    def draw_text(self, p, text, y, size, singing, line=None, center=960):
        a = self.options.appearance
        font = QFont(a.font)
        font.setBold(True)
        # ASS sizes describe the line height. Scale a large outline to keep
        # fractional font sizes even when the preview widget is very small.
        font.setPixelSize(256)
        font.setHintingPreference(QFont.PreferNoHinting)
        metrics = QFontMetricsF(font)
        scale = size / metrics.height()
        x = center - metrics.horizontalAdvance(text)*scale/2
        path = QPainterPath()
        path.addText(0, (metrics.ascent()-metrics.descent())/2, font, text)
        path = QTransform.fromScale(scale, scale).map(path).translated(x, y)
        if a.shadow:
            p.fillPath(path.translated(a.shadow, a.shadow), QColor(0, 0, 0, 102))
        if a.stroke:
            pen = QPen(QColor(a.outline), 2*a.stroke)
            pen.setJoinStyle(Qt.RoundJoin)
            p.strokePath(path, pen)
        if not line:
            p.fillPath(path, QColor(a.highlight if singing else a.text))
            return

        # Paint each pixel once so the highlight fades with the rest of the line.
        cs = round(self.time*100, 6)
        offset = 0
        left = right = 0.
        for token, begin, end, space in timed_segments(line, a.mode):
            if cs < begin:
                break
            # The ASS karaoke tag includes the space before the next word.
            stop = min(len(text), offset + len(token) + len(space))
            if cs >= end:
                offset = stop
                if a.mode != "Word":
                    right = 1920 if stop == len(text) else x + metrics.horizontalAdvance(text[:stop])*scale
                continue
            start = x + metrics.horizontalAdvance(text[:offset])*scale
            finish = x + metrics.horizontalAdvance(text[:stop])*scale
            if a.mode == "Word":
                left, right = start, finish
            else:
                right = start + (finish-start)*(cs-begin)/(end-begin)
            break
        for lo, hi, color in ((0, left, a.text), (left, right, a.highlight), (right, 1920, a.text)):
            if hi > lo:
                p.save()
                p.setClipRect(QRectF(lo, 0, hi-lo, 1080), Qt.IntersectClip)
                p.fillPath(path, QColor(color))
                p.restore()
