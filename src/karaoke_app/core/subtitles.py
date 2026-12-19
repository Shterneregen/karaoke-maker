"""Generate libass karaoke events on a resolution-independent 1080p canvas."""
from dataclasses import dataclass
import re

from karaoke_app.core.segments import highlight_segments

COUNT_IN_MS = 80
COUNT_OUT_MS = 140


@dataclass(frozen=True)
class Appearance:
    font: str = "Segoe UI"
    size: int = 72
    text: str = "#FFFFFF"
    highlight: str = "#FFDC55"
    outline: str = "#080A10"
    position: str = "Bottom"
    mode: str = "Progressive"
    next_line: bool = True
    countdown: bool = True
    progress: bool = True
    vertical: int = 480
    horizontal: int = 960
    stroke: int = 3
    shadow: int = 2
    layout: str = "Alternating"

    @property
    def alternating(self):
        return self.next_line and (self.layout == "Alternating" or self.mode == "Classic")

    @property
    def center_x(self):
        return self.horizontal if self.position == "Custom" else 960

    @property
    def countdown_y(self):
        if self.position == "Custom":
            return 720 if self.vertical < 465 else 300
        return 540 if self.position == "Top" else 345

    def row_geometry(self, text, slot, dim=False):
        base = {"Top": 155, "Center": 480, "Bottom": 855, "Custom": self.vertical}[self.position]
        y = base + slot * (self.size + 22)
        width = sum(1 if ord(ch) > 0x2fff else .62 for ch in text)
        available = 1710 - 2*abs(self.center_x - 960)
        size = min(int(self.size * (.75 if dim else 1)), int(available / max(1, width)))
        return y, max(1, size)


@dataclass(frozen=True)
class RowCue:
    """Centiseconds shared by the Qt preview and libass, including the silent lead-in."""
    slot: int
    show: int
    start: int
    end: int
    fade_in: int
    fade_out: int

    def opacity(self, cs):
        if cs < self.show or cs >= self.end + self.fade_out:
            return 0.
        if cs >= self.end:
            return 1 - (cs-self.end) / self.fade_out
        if cs < self.show + self.fade_in:
            return (cs-self.show) / self.fade_in
        return 1.


def alternating_cues(lines):
    """Keep each phrase in its own row. Shorten fades before fast entrances."""
    cues = []
    for i, line in enumerate(lines):
        start, end = (round(line[key]*100) for key in ("start", "end"))
        show = max(0, start-300)
        if i and start - cues[-1].end < 500:
            show = cues[-1].start
        if i >= 2:
            previous = cues[-2]
            # Fill the vacant row during short rests, without revealing the next
            # verse during an instrumental break.
            if start - cues[-1].end < 500 and cues[-1].start - previous.end < 300:
                show = max(previous.end, cues[-1].show)
            show = max(show, previous.end + previous.fade_out)
        fade_out = 12
        if i+2 < len(lines):
            next_start = round(lines[i+2]["start"]*100)
            end = min(end, next_start)
            fade_out = max(0, min(12, (next_start-end)//2))
        cues.append(RowCue(i % 2, min(start, show), start, end,
                           max(0, min(12, start-show)), fade_out))
    return cues


def lyric_text(line, mode):
    if mode != "Line" and line.get("words"):
        return " ".join(w["word"] for w in line["words"])
    return line["text"]


def color(hex_value: str) -> str:
    if not re.fullmatch("#[0-9a-fA-F]{6}", hex_value):
        raise ValueError("Colors must use #RRGGBB.")
    return "&H00" + hex_value[5:7] + hex_value[3:5] + hex_value[1:3]


def timestamp(cs: int) -> str:
    minutes, rest = divmod(cs, 6000)
    return f"{minutes // 60}:{minutes % 60:02}:{rest // 100:02}.{rest % 100:02}"


def escape(text: str) -> str:
    # Prevent lyrics from introducing override tags, newlines or ASS escapes.
    return " ".join(text.split()).translate(str.maketrans({"\\": "＼", "{": "｛", "}": "｝"}))


def timed_segments(line, mode):
    """Round and clamp segment boundaries once for both renderers, in centiseconds."""
    cursor = round(line["start"] * 100)
    limit = round(line["end"] * 100)
    for token, begin, finish, space in highlight_segments(line["words"], mode):
        start = max(cursor, min(limit, round(begin * 100)))
        end = max(start, min(limit, round(finish * 100)))
        yield token, start, end, space
        cursor = end


def timed_text(line: dict, mode: str) -> str:
    if mode == "Line" or not line.get("words"):
        return escape(line["text"])
    cursor = round(line["start"] * 100)
    result = []
    for token, start, end, space in timed_segments(line, mode):
        if start > cursor:
            result.append(r"{\k%d}" % (start - cursor) + "\u200b")
        result.append(r"{\kf%d}" % (end - start) + escape(token) + space)
        cursor = end
    return "".join(result).rstrip()


def make_ass(lines: list[dict], duration: float, style: Appearance) -> str:
    if not lines or duration <= 0:
        raise ValueError("Select a project with timed lyrics.")
    if not 24 <= style.size <= 120 or not style.font.strip() or re.search(r"[,{}\r\n]", style.font):
        raise ValueError("Choose a font and a size from 24 to 120.")
    if not (240 <= style.horizontal <= 1680 and 80 <= style.vertical <= 855
            and 0 <= style.stroke <= 12 and 0 <= style.shadow <= 16):
        raise ValueError("Invalid text position, outline or shadow.")
    active, normal, border = color(style.highlight), color(style.text), color(style.outline)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
ScaledBorderAndShadow: yes
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Sing,{style.font},{style.size},{active},{normal},{border},&H99000000,-1,0,0,0,100,100,0,0,1,{style.stroke},{style.shadow},5,50,50,0,1
Style: Read,{style.font},{style.size},{normal},{normal},{border},&H99000000,-1,0,0,0,100,100,0,0,1,{style.stroke},{style.shadow},5,50,50,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"""
    events = [header]
    total = round(duration * 100)

    def event(start, end, name, content):
        start, end = max(0, start), min(total, end)
        if start < end:
            events.append(f"Dialogue: 0,{timestamp(start)},{timestamp(end)},{name},,0,0,0,,{content}")

    def row(line, slot, content, dim=False):
        y, size = style.row_geometry(line["text"], slot, dim)
        alpha = r"\alpha&H44&" if dim else ""
        return r"{\pos(%d,%d)\fs%d%s}" % (style.center_x, y, size, alpha) + content

    cues = alternating_cues(lines) if style.alternating else []
    last = 0
    for i, line in enumerate(lines):
        start, end = (round(line[key] * 100) for key in ("start", "end"))
        slot = 0
        if cues:
            cue = cues[i]
            slot, end = cue.slot, cue.end
            text = escape(lyric_text(line, style.mode))
            event(cue.show, start, "Read", row(line, slot, r"{\fad(%d,0)}" % (cue.fade_in*10) + text))
            tail = "Read" if style.mode == "Word" and line.get("words") else "Sing"
            event(end, end+cue.fade_out, tail, row(line, slot, r"{\fad(0,%d)}" % (cue.fade_out*10) + text))
        elif start > last:
            event(max(last, start - 300), start, "Read", row(line, slot, escape(line["text"])))
        if style.countdown and start - last >= 300:
            if i and start - last >= 800:
                event(last + 50, start - 300, "Read", row({"text": "Instrumental"}, slot, "Instrumental", True))
            y = style.countdown_y
            for n in (3, 2, 1):
                event(start - n * 100, start - (n - 1) * 100, "Sing",
                      r"{\pos(960,%d)\fs104\fad(%d,%d)}%d" % (y, COUNT_IN_MS, COUNT_OUT_MS, n))
        if style.mode == "Word" and line.get("words"):
            tokens = [escape(word["word"]) for word in line["words"]]
            cursor = start
            for index, (_, begin, stop, _) in enumerate(timed_segments(line, style.mode)):
                stop = min(end, stop)
                event(cursor, min(end, begin), "Read", row(line, slot, " ".join(tokens)))
                marked = tokens.copy()
                marked[index] = r"{\1c%s&}%s{\1c%s&}" % (active, tokens[index], normal)
                event(begin, stop, "Read", row(line, slot, " ".join(marked)))
                cursor = max(stop, begin)
            event(cursor, end, "Read", row(line, slot, " ".join(tokens)))
        else:
            event(start, end, "Sing", row(line, slot, timed_text(line, style.mode)))
        if not cues and style.next_line and i + 1 < len(lines):
            following = lines[i + 1]
            if following["start"] - line["end"] < 5:
                event(start, end, "Read", row(following, 1 - slot, escape(following["text"]), True))
        last = end
    if style.progress:
        bar = r"m 0 0 l 1920 0 1920 9 0 9"
        event(0, total, "Read", r"{\an7\pos(0,1071)\bord0\shad0\alpha&HBB&\p1}" + bar)
        event(0, total, "Sing", r"{\an7\move(-1920,1071,0,1071)\bord0\shad0\p1}" + bar)
    return "\n".join(events) + "\n"
