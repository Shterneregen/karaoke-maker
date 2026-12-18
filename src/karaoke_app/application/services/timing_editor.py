"""Editable timing snapshots and non-destructive project export."""
from copy import deepcopy
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory

from karaoke_app.core.helpers import build_lrc, ensure_dir, read_json, transcript_to_lines, write_json
from karaoke_app.infrastructure.media.instrumental import copy_maps
from karaoke_app.infrastructure.media.pipeline import publish_project


def parse_time(value: str) -> float:
    value = value.strip().replace(",", ".")
    if not re.fullmatch(r"(?:\d+:)?\d+(?:\.\d+)?", value):
        raise ValueError("Enter seconds or mm:ss.sss.")
    minutes, colon, seconds = value.rpartition(":")
    if colon and float(seconds) >= 60:
        raise ValueError("Seconds after the colon must be below 60.")
    return int(minutes or 0) * 60 + float(seconds)


def display_time(seconds: float) -> str:
    minutes, ms = divmod(round(seconds * 1000), 60000)
    return f"{minutes:02}:{ms // 1000:02}.{ms % 1000:03}"


def _resize(line, start, end):
    """Keep the relative position of each word inside a resized line."""
    if end <= start:
        raise ValueError("The change would remove a neighboring line.")
    old_start = line["start"]
    length = line["end"] - old_start
    for word in line["words"]:
        if length <= 0:
            raise ValueError("This line has no usable timing interval.")
        for key in ("start", "end"):
            ratio = (word[key] - old_start) / length
            word[key] = max(start, min(end, round(start + ratio * (end - start), 6)))
        if word["start"] >= word["end"]:
            raise ValueError("The interval is too short for the words in this line.")
    line.update(start=start, end=end)


class TimingEditor:
    def __init__(self, lines, duration):
        self.lines = deepcopy(lines)
        self.duration = duration
        self.history = []
        self.redo_history = []

    def change(self, index, word_index, start, end, adjust_neighbors=False):
        if not 0 <= start < end <= self.duration:
            raise ValueError("Start must precede end and both must be inside the recording.")
        # Only the selected line and its immediate neighbors can change.
        first = max(0, index - 1)
        before = self.lines[first:index + 2]
        after = deepcopy(before)
        line = after[index - first]
        if word_index is None:
            _resize(line, start, end)
        else:
            words = line["words"]
            word = words[word_index]
            if word_index and words[word_index - 1]["end"] > start:
                previous = words[word_index - 1]
                if not adjust_neighbors or previous["start"] >= start:
                    raise ValueError("Start overlaps the previous word.")
                previous["end"] = start
            if word_index + 1 < len(words) and words[word_index + 1]["start"] < end:
                following = words[word_index + 1]
                if not adjust_neighbors or following["end"] <= end:
                    raise ValueError("End overlaps the next word.")
                following["start"] = end
            if word_index == 0:
                line["start"] = start if line["start"] == word["start"] else min(start, line["start"])
            if word_index == len(words) - 1:
                line["end"] = end if line["end"] == word["end"] else max(end, line["end"])
            word.update(start=start, end=end)

        if index and after[0]["end"] > line["start"]:
            if not adjust_neighbors:
                raise ValueError("The selected line overlaps the previous line.")
            _resize(after[0], after[0]["start"], line["start"])
        if index + 1 < len(self.lines) and after[-1]["start"] < line["end"]:
            if not adjust_neighbors:
                raise ValueError("The selected line overlaps the next line.")
            _resize(after[-1], line["end"], after[-1]["end"])
        if before != after:
            self.redo_history.clear()
            self.history.append((first, before, after, index, word_index))
            self.lines[first:index + 2] = after

    def undo(self):
        edit = self.history.pop()
        first, before, _, index, word_index = edit
        self.lines[first:index + 2] = before
        self.redo_history.append(edit)
        return index, word_index

    def redo(self):
        edit = self.redo_history.pop()
        first, _, after, index, word_index = edit
        self.lines[first:index + 2] = after
        self.history.append(edit)
        return index, word_index

    def save(self, source: Path, audio: Path, output: Path) -> Path:
        data = read_json(source)
        original = source.parent.parent
        root = ensure_dir(output).resolve()
        with TemporaryDirectory(dir=root, prefix=".timings-") as work:
            project = Path(work) / "project"
            stems = ensure_dir(project / "stems")
            transcript = ensure_dir(project / "transcript")
            shutil.copyfile(audio, stems / "instrumental.wav")
            tracks = {"instrumental": "stems/instrumental.wav"}
            vocals = next((original / "stems").rglob("vocals.wav"), None)
            if vocals:
                shutil.copyfile(vocals, stems / "vocals.wav")
                tracks["vocals"] = "stems/vocals.wav"
            copy_maps(original / "alignment", project / "alignment")
            data.pop("segments", None)
            data.update(lines=self.lines, audio=tracks, alignment_method="Manual")
            write_json(transcript / "karaoke.words.json", data)
            lines = transcript_to_lines({"segments": self.lines})
            (transcript / "karaoke.lrc").write_text(build_lrc(lines), encoding="utf-8")
            name = re.sub(r" - Edited(?: \(\d+\))?$", "", original.name)
            return publish_project(project, root, name + " - Edited")
