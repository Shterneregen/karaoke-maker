"""Editable timing snapshots and non-destructive project export."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import re
import shutil
from tempfile import NamedTemporaryFile, TemporaryDirectory

from karaoke_app.core.helpers import build_lrc, ensure_dir, read_json, transcript_to_lines, write_json
from karaoke_app.infrastructure.media.instrumental import copy_maps
from karaoke_app.infrastructure.media.pipeline import publish_project
from karaoke_app.infrastructure.projects import link_version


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

    def change(self, index, word_index, start, end, adjust_neighbors=False, marks=None):
        if not 0 <= start < end <= self.duration:
            raise ValueError("Start must precede end and both must be inside the recording.")
        # Only the selected line and its immediate neighbors can change.
        first = max(0, index - 1)
        before = self.lines[first:index + 2]
        after = deepcopy(before)
        line = after[index - first]
        if marks is not None:
            if (word_index is not None or len(marks) != len(line["words"]) + 1
                    or marks[0] != start or marks[-1] != end
                    or not all(a < b for a, b in zip(marks, marks[1:]))):
                raise ValueError("Tap each word in order, then mark the end of the line.")
            line.update(start=start, end=end)
            for word, a, b in zip(line["words"], marks, marks[1:]):
                word.update(start=a, end=b)
        elif word_index is None:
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
            command = (index, word_index, start, end, adjust_neighbors, marks)
            self.history.append((first, before, after, command))
            self.lines[first:index + 2] = after

    def fragment(self, first, last):
        """Bound the search by unselected neighbors and a little context in gaps."""
        i, j = first
        k, m = last
        if not (0 <= i <= k < len(self.lines) and first <= last
                and 0 <= j < len(self.lines[i]["words"]) and 0 <= m < len(self.lines[k]["words"])):
            raise ValueError("Select timed words first.")
        if any(not line["words"] for line in self.lines[i:k+1]):
            raise ValueError("The selection includes a line without timed words.")
        keys = [(row, col) for row in range(i, k+1) for col in range(len(self.lines[row]["words"]))
                if first <= (row, col) <= last]
        words = [self.lines[row]["words"][col] for row, col in keys]
        left = self.lines[i]["words"][j-1]["end"] if j else (self.lines[i-1]["end"] if i else 0)
        if m+1 < len(self.lines[k]["words"]):
            right = self.lines[k]["words"][m+1]["start"]
        else:
            right = self.lines[k+1]["start"] if k+1 < len(self.lines) else self.duration
        start = max(0, left, words[0]["start"] - .35)
        end = min(self.duration, right, words[-1]["end"] + .35)
        if start >= end:
            raise ValueError("Include overlapping neighbors in the selection.")
        return keys, [word["word"] for word in words], start, end

    def apply_alignment(self, first, last, times):
        keys, _, start, end = self.fragment(first, last)
        if len(keys) != len(times):
            raise ValueError("Incomplete alignment.")
        i, k = first[0], last[0]
        before = self.lines[i:k+1]
        after = deepcopy(before)
        previous = start
        for (row, col), (a, b) in zip(keys, times):
            if not previous <= a < b <= end:
                raise ValueError("Alignment overlaps another word or exceeds the selection.")
            line = after[row-i]
            line["words"][col].update(start=a, end=b)
            if col == 0:
                line["start"] = a
            if col == len(line["words"])-1:
                line["end"] = b
            previous = b
        if before != after:
            command = (i, first[1], "align", last, times)
            self.history.append((i, before, after, command))
            self.redo_history.clear()
            self.lines[i:k+1] = after

    def undo(self):
        edit = self.history.pop()
        first, before, _, command = edit
        index, word_index = command[:2]
        self.lines[first:first + len(before)] = before
        self.redo_history.append(edit)
        return index, word_index

    def redo(self):
        edit = self.redo_history.pop()
        first, _, after, command = edit
        index, word_index = command[:2]
        self.lines[first:first + len(after)] = after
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
            vocals = next((original / "stems").rglob("vocals.wav"), None)
            tracks = {}
            if vocals:
                shutil.copyfile(vocals, stems / "vocals.wav")
                tracks["vocals"] = "stems/vocals.wav"
            if vocals and vocals.samefile(audio):
                tracks["instrumental"] = tracks["vocals"]
            else:
                shutil.copyfile(audio, stems / "instrumental.wav")
                tracks["instrumental"] = "stems/instrumental.wav"
            copy_maps(original / "alignment", project / "alignment")
            data.pop("segments", None)
            data.update(lines=self.lines, audio=tracks, alignment_method="Manual")
            write_json(transcript / "karaoke.words.json", data)
            lines = transcript_to_lines({"segments": self.lines})
            (transcript / "karaoke.lrc").write_text(build_lrc(lines), encoding="utf-8")
            name = re.sub(r" - Edited(?: \(\d+\))?$", "", original.name)
            link_version(project, source, "Edited")
            return publish_project(project, root, name + " - Edited")


class TimingDraft:
    """Keep the original transcript intact. Replay edits only against the same source."""

    def __init__(self, source):
        self.path = source.with_name("." + source.name + ".draft")
        self.digest = sha256(source.read_bytes()).hexdigest()

    def write(self, model):
        if not model.history:
            self.path.unlink(missing_ok=True)
            return
        data = {"source": self.digest, "edits": [edit[-1] for edit in model.history]}
        with NamedTemporaryFile(dir=self.path.parent, delete=False) as file:
            temp = Path(file.name)
        try:
            write_json(temp, data)
            temp.replace(self.path)
        finally:
            temp.unlink(missing_ok=True)

    def restore(self, original):
        data = read_json(self.path)
        if not isinstance(data, dict) or data.get("source") != self.digest:
            raise ValueError("The original transcript has changed.")
        restored = TimingEditor(original.lines, original.duration)
        try:
            for command in data["edits"]:
                if len(command) == 5 and command[2] == "align":
                    index, word, _, last, times = command
                    restored.apply_alignment((index, word), tuple(last), times)
                    continue
                index, word, start, end, adjust, marks = command
                if not 0 <= index < len(original.lines) or (word is not None and word < 0):
                    raise ValueError("Invalid selection.")
                restored.change(index, word, start, end, adjust, marks)
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ValueError("Invalid timing draft.") from exc
        return restored
