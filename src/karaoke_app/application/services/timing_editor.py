"""Editable timing snapshots and non-destructive project export."""
from copy import copy, deepcopy
from dataclasses import dataclass
from hashlib import sha256
from math import ceil, floor
from pathlib import Path
import re
import shutil
from tempfile import NamedTemporaryFile, TemporaryDirectory

from karaoke_app.core.confidence import valid_score
from karaoke_app.core.segments import segmented, retime_word
from karaoke_app.core.syllables import divide_word, suggest_syllables
from karaoke_app.infrastructure.transcript import migrated_draft_matches, project_data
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
        bounds = []
        for key in ("start", "end"):
            ratio = (word[key] - old_start) / length
            bounds.append(max(start, min(end, round(start + ratio * (end - start), 6))))
        word.update(retime_word(word, *bounds))
    line.update(start=start, end=end)


def _distribute(tokens, start, end):
    """Divide a changed span evenly, keeping both outer boundaries exact."""
    edges = [start] + [round(start + (end-start)*i/len(tokens), 6)
                       for i in range(1, len(tokens))] + [end]
    if not tokens or any(a >= b for a, b in zip(edges, edges[1:])):
        raise ValueError("The interval is too short for these words.")
    return [segmented(dict(word=token, start=a, end=b)) for token, a, b in zip(tokens, edges, edges[1:])]


def _timed_words(line, *, editing_line=False):
    words = line["words"]
    if words and not editing_line and line["text"].split() != [w["word"] for w in words]:
        raise ValueError("Text and timed words differ. Confirm the full line in Lyrics → Edit entire line first.")
    previous = line["start"]
    for word in words:
        if not previous <= word["start"] < word["end"] <= line["end"]:
            # Some legacy transcripts assign identical intervals to adjacent words.
            return _distribute([w["word"] for w in words], line["start"], line["end"])
        previous = word["end"]
    return words or _distribute(line["text"].split(), line["start"], line["end"])


def _rewrite(words, tokens, position=None):
    """Keep unchanged anchors. Insertions borrow one word, deletions return its time."""
    old = [w["word"] for w in words]
    if len(tokens) == len(old):
        return [w if w["word"] == t else segmented(dict(word=t, start=w["start"], end=w["end"]))
                for w, t in zip(words, tokens)]
    left = 0
    if position is None:
        while left < min(len(old), len(tokens)) and old[left] == tokens[left]:
            left += 1
    else:
        left = position
    right, stop = len(old), len(tokens)
    while right > left and stop > left and old[right-1] == tokens[stop-1]:
        right -= 1
        stop -= 1
    if left == right or left == stop:
        if right < len(old):
            right += 1
            stop += 1
        else:
            left -= 1
    changed = _distribute(tokens[left:stop], words[left]["start"], words[right-1]["end"])
    return words[:left] + changed + words[right:]


def _with_words(line, words):
    return dict(line, words=words, text=" ".join(w["word"] for w in words))


MARKER_KINDS = ("Verse", "Chorus", "Instrumental")


@dataclass(frozen=True)
class LyricMatch:
    index: int
    before: str
    after: str
    count: int


def _search_pattern(query, match_case, whole_words):
    if not isinstance(query, str) or not query.strip():
        raise ValueError("Enter text to find.")
    pattern = re.escape(query)
    if whole_words:
        pattern = rf"(?<!\w){pattern}(?!\w)"
    return re.compile(pattern, 0 if match_case else re.IGNORECASE)


def _replace_words(line, pattern, replacement):
    # Work backwards so earlier character offsets remain valid even for repeated phrases.
    text = line["text"]
    words = _timed_words(line)
    for match in reversed(list(pattern.finditer(text))):
        prefix = text[:match.start()]
        suffix = text[match.end():]
        updated = prefix + replacement + suffix
        tokens = updated.split()
        if not tokens:
            raise ValueError("A replacement cannot leave a line empty.")
        if len(tokens) == len(words):
            words = _rewrite(words, tokens)
        else:
            # Only complete tokens outside the matched span are safe timing anchors.
            left = len(prefix.split()) - int(bool(prefix) and not prefix[-1].isspace())
            right = len(suffix.split()) - int(bool(suffix) and not suffix[0].isspace())
            span = words[left:len(words)-right]
            changed = tokens[left:len(tokens)-right]
            if not changed:
                # Deleting a word leaves a pause instead of stretching its neighbor.
                words = words[:left] + words[len(words)-right:]
            else:
                words = words[:left] + _rewrite(span, changed) + words[len(words)-right:]
        text = updated
    return _with_words(line, words)


class TimingEditor:
    def __init__(self, lines, duration, markers=()):
        self.lines = deepcopy(lines)
        for line in self.lines:
            line["words"] = [segmented(w) for w in line.get("words", [])]
        self.duration = duration
        self.history = []
        self.redo_history = []
        self.markers = []
        if not isinstance(markers, (list, tuple)):
            raise ValueError("Invalid project markers.")
        for marker in markers:
            if not isinstance(marker, dict) or marker.get("kind") not in MARKER_KINDS:
                raise ValueError("Unknown section marker.")
            self.markers.append(dict(marker, time=self._marker_time(marker.get("time"))))
        self.markers.sort(key=lambda item: item["time"])
        if len({m["time"] for m in self.markers}) != len(self.markers):
            raise ValueError("Two section markers share the same position.")

    def _marker_time(self, at):
        if type(at) not in (int, float) or not 0 <= at < self.duration or round(at, 3) >= self.duration:
            raise ValueError("Place the marker before the end of the recording.")
        return round(at, 3)

    def set_marker(self, at, kind):
        """Set or remove a section at an absolute time on the backing track."""
        at = self._marker_time(at)
        after = [m for m in self.markers if m["time"] != at]
        if kind is not None:
            if kind not in MARKER_KINDS:
                raise ValueError("Unknown section marker.")
            after.append({"time": at, "kind": kind})
            after.sort(key=lambda item: item["time"])
        if after == self.markers:
            return False
        self.history.append((None, self.markers, after, (None, None, "marker", at, kind)))
        self.markers = after
        self.redo_history.clear()
        return True

    def marker_labels(self):
        counts = dict.fromkeys(MARKER_KINDS, 0)
        for marker in self.markers:
            kind = marker["kind"]
            counts[kind] += 1
            yield f"{kind} {counts[kind]}"

    def split_syllables(self, selection=None):
        changes = []
        for i, line in enumerate(self.lines):
            for j, word in enumerate(line["words"]):
                if selection and not selection[0] <= (i, j) <= selection[1]:
                    continue
                if len(word["syllables"]) > 1:
                    continue
                texts = suggest_syllables(word["word"])
                if len(texts) > 1 and word["end"]-word["start"] >= len(texts)*.001:
                    changes.append((i, j, divide_word(word, texts)))
        return self.set_syllables(changes)

    def set_syllables(self, changes):
        """Store the exact resulting segments so draft replay never reruns a heuristic."""
        replacements = {}
        applied = []
        for i, j, parts in changes:
            if not (0 <= i < len(self.lines) and 0 <= j < len(self.lines[i]["words"])):
                raise ValueError("Invalid syllable selection.")
            line = self.lines[i]
            word = line["words"][j]
            if parts == word["syllables"]:
                continue
            updated = segmented(dict(word, syllables=deepcopy(parts)))
            if i not in replacements:
                replacements[i] = dict(line, words=line["words"].copy())
            replacements[i]["words"][j] = updated
            applied.append((i, j, updated["syllables"]))
        if not applied:
            return 0
        first, stop = min(replacements), max(replacements)+1
        before = self.lines[first:stop]
        after = [replacements.get(i, self.lines[i]) for i in range(first, stop)]
        command = (*applied[0][:2], "syllables", applied)
        self.history.append((first, before, after, command))
        self.redo_history.clear()
        self.lines[first:stop] = after
        return len(applied)

    def find_lyrics(self, query, replacement, match_case=False, whole_words=False):
        pattern = _search_pattern(query, match_case, whole_words)
        results = []
        for index, line in enumerate(self.lines):
            text = line["text"]
            updated, count = pattern.subn(lambda _: replacement, text)
            if count:
                results.append(LyricMatch(index, text, " ".join(updated.split()), count))
        return results

    def replace_lyrics(self, query, replacement, match_case, whole_words, indices):
        pattern = _search_pattern(query, match_case, whole_words)
        if not isinstance(replacement, str) or any(
                type(i) is not int or not 0 <= i < len(self.lines) for i in indices):
            raise ValueError("Invalid replacement.")
        changes = {}
        for i in sorted(set(indices)):
            line = self.lines[i]
            updated_text = pattern.sub(lambda _: replacement, line["text"])
            if updated_text.split() == line["text"].split():
                continue
            try:
                if not 0 <= line["start"] < line["end"] <= self.duration:
                    raise ValueError("Fix the line timing first.")
                updated = _replace_words(line, pattern, replacement)
            except ValueError as exc:
                raise ValueError(f"Line {i+1}: {exc}") from exc
            if updated != line:
                changes[i] = updated
        if not changes:
            return None
        first, stop = min(changes), max(changes)+1
        before = self.lines[first:stop]
        after = [changes.get(i, self.lines[i]) for i in range(first, stop)]
        command = (first, None, "replace", query, replacement, match_case, whole_words, list(changes))
        self.history.append((first, before, after, command))
        self.redo_history.clear()
        self.lines[first:stop] = after
        return first, None

    def edit_text(self, index, word, action, text=""):
        if not 0 <= index < len(self.lines) or not isinstance(text, str):
            raise ValueError("Invalid lyric edit.")
        line = self.lines[index]
        if word is not None and not 0 <= word < len(line["words"]):
            raise ValueError("Select a word first.")
        if not 0 <= line["start"] < line["end"] <= self.duration:
            raise ValueError("Fix the line timing first.")
        before = self.lines[index:index+1]
        tokens = text.split()
        if action in ("line", "word", "before", "after") and not tokens:
            raise ValueError("Enter at least one word.")
        if action == "line" and not line["words"]:
            after = [_with_words(line, _distribute(tokens, line["start"], line["end"]))]
        elif action == "merge":
            before = self.lines[index:index+2]
            if len(before) != 2:
                raise ValueError("There is no following line.")
            following = before[1]
            if not line["start"] <= following["start"] < following["end"] <= self.duration:
                raise ValueError("Fix the next line timing first.")
            merged = _with_words(dict(line, end=max(line["end"], following["end"])),
                                 _timed_words(line) + _timed_words(following))
            after = [_with_words(merged, _timed_words(merged))]
        elif action == "split":
            if not word:
                raise ValueError("Select the first word of the new line.")
            words = _timed_words(line)
            after = [_with_words(dict(line, end=words[word-1]["end"]), words[:word]),
                     _with_words(dict(line, start=words[word]["start"]), words[word:])]
        else:
            words = _timed_words(line, editing_line=action == "line")
            position = None
            if action != "line":
                if word is None or action not in ("word", "before", "after", "delete"):
                    raise ValueError("Select a word first.")
                position = word + (action == "after")
                stop = position + (action in ("word", "delete"))
                replacement = [] if action == "delete" else tokens
                tokens = [w["word"] for w in words]
                tokens[position:stop] = replacement
            if not tokens and len(self.lines) == 1:
                raise ValueError("Keep at least one word in the project.")
            after = [_with_words(line, _rewrite(words, tokens, position))] if tokens else []
        if before == after:
            return None
        command = (index, word, "text", action, text)
        self.history.append((index, before, after, command))
        self.redo_history.clear()
        self.lines[index:index+len(before)] = after
        return self._selection_after(command, after)

    def _selection_after(self, command, after):
        index, word = command[:2]
        if command[2] == "paste":
            fragment = command[4]
            return index, 0, (index + len(fragment)-1, len(fragment[-1])-1)
        if command[2] == "shift":
            return index, word, command[3]
        if command[2] != "text":
            return index, word
        action = command[3]
        if action == "split":
            return index+1, 0
        if action in ("line", "merge") or not after:
            return min(index, len(self.lines)-1), None
        return index, min(word + (action == "after"), len(self.lines[index]["words"])-1)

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
                word.update(retime_word(word, a, b))
        elif word_index is None:
            _resize(line, start, end)
        else:
            words = line["words"]
            word = words[word_index]
            if word_index and words[word_index - 1]["end"] > start:
                previous = words[word_index - 1]
                if not adjust_neighbors or previous["start"] >= start:
                    raise ValueError("Start overlaps the previous word.")
                previous.update(retime_word(previous, previous["start"], start))
            if word_index + 1 < len(words) and words[word_index + 1]["start"] < end:
                following = words[word_index + 1]
                if not adjust_neighbors or following["end"] <= end:
                    raise ValueError("End overlaps the next word.")
                following.update(retime_word(following, end, following["end"]))
            if word_index == 0:
                line["start"] = start if line["start"] == word["start"] else min(start, line["start"])
            if word_index == len(words) - 1:
                line["end"] = end if line["end"] == word["end"] else max(end, line["end"])
            word.update(retime_word(word, start, end))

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

    def _range(self, first, last):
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
        return keys, words, *self._range_bounds(first, last)

    def _range_bounds(self, first, last):
        i, j = first
        k, m = last
        left = self.lines[i]["words"][j-1]["end"] if j else (self.lines[i-1]["end"] if i else 0)
        if m+1 < len(self.lines[k]["words"]):
            right = self.lines[k]["words"][m+1]["start"]
        else:
            right = self.lines[k+1]["start"] if k+1 < len(self.lines) else self.duration
        return max(0, left), min(self.duration, right)

    def shift_limits(self, first, last):
        """Return inclusive whole-millisecond limits for a rigid move, including line padding."""
        keys, words, left, right = self._range(first, last)
        previous = None
        for (row, col), word in zip(keys, words):
            line = self.lines[row]
            start = word["start"] if col else line["start"]
            end = word["end"] if col+1 < len(line["words"]) else line["end"]
            if not (line["start"] <= word["start"] < word["end"] <= line["end"]
                    and (previous is None or previous <= start)):
                raise ValueError("Fix overlapping or invalid timings inside the range first.")
            previous = end
        i, j = first
        start = words[0]["start"] if j else self.lines[i]["start"]
        # Tolerate floating-point noise at exact millisecond boundaries.
        low = ceil((left-start)*1000 - 1e-8)
        high = floor((right-previous)*1000 + 1e-8)
        if not low <= 0 <= high:
            raise ValueError("Fix overlaps with neighbors or recording boundaries first.")
        return low, high

    def shifted_lines(self, first, last, offset_ms):
        """Build a preview without touching the model or undo history."""
        i, j = first
        k, m = last
        left, right = self._range_bounds(first, last)

        def move(t):
            # Keep exact neighbor timestamps when a rounded move touches a boundary.
            return max(left, min(right, round(t + offset_ms / 1000, 12)))

        result = []
        for row in range(i, k+1):
            line = self.lines[row]
            words = line["words"].copy()
            begin = j if row == i else 0
            stop = m+1 if row == k else len(words)
            for col in range(begin, stop):
                word = words[col]
                words[col] = retime_word(word, move(word["start"]), move(word["end"]))
            result.append(dict(line, words=words,
                               start=move(line["start"]) if begin == 0 else line["start"],
                               end=move(line["end"]) if stop == len(words) else line["end"]))
        return result

    def shift_range(self, first, last, offset_ms):
        low, high = self.shift_limits(first, last)
        if type(offset_ms) is not int or not low <= offset_ms <= high:
            raise ValueError(f"Choose an offset between {low:+d} and {high:+d} ms.")
        if offset_ms == 0:
            return
        i, j = first
        stop = last[0]+1
        before = self.lines[i:stop]
        after = self.shifted_lines(first, last, offset_ms)
        self.history.append((i, before, after, (i, j, "shift", last, offset_ms)))
        self.redo_history.clear()
        self.lines[i:stop] = after

    def copy_fragment(self, first, last):
        """Snapshot selected words relative to the first onset, grouped by source line."""
        keys, words, _, _ = self._range(first, last)
        origin = previous = words[0]["start"]
        rows = []
        for (row, col), word in zip(keys, words):
            line = self.lines[row]
            if not rows or col == 0:
                if line["text"].split() != [w["word"] for w in line["words"]]:
                    raise ValueError("Confirm the lyrics in Edit entire line before copying.")
                rows.append([])
            if not previous <= word["start"] < word["end"]:
                raise ValueError("Fix overlapping or invalid word timings before copying.")
            parts = tuple(dict(p, start=round(p["start"]-origin, 12), end=round(p["end"]-origin, 12))
                          for p in word["syllables"])
            rows[-1].append((word["word"], round(word["start"]-origin, 12),
                             round(word["end"]-origin, 12), parts))
            previous = word["end"]
        return tuple(tuple(row) for row in rows)

    def paste_fragment(self, at, fragment):
        """Insert at the playhead without shifting or replacing existing words."""
        if not fragment or not 0 <= at < self.duration:
            raise ValueError("Choose a position within the recording.")
        inserted = []
        previous = at
        for row in fragment:
            if not row:
                raise ValueError("Empty lyric line in fragment.")
            words = []
            for entry in row:
                token, start, end = entry[:3]
                a, b = round(at+start, 12), round(at+end, 12)
                if not isinstance(token, str) or token.split() != [token] or not previous <= a < b:
                    raise ValueError("Invalid timed word in fragment.")
                if b > self.duration:
                    raise ValueError("The fragment would extend past the end of the recording.")
                word = dict(word=token, start=a, end=b)
                if len(entry) == 4:
                    word["syllables"] = [dict(p, start=round(at+p["start"], 12), end=round(at+p["end"], 12))
                                         for p in entry[3]]
                elif len(entry) != 3:
                    raise ValueError("Invalid fragment data.")
                words.append(segmented(word))
                previous = b
            inserted.append(_with_words(dict(start=words[0]["start"], end=previous), words))
        if inserted[0]["start"] != at:
            raise ValueError("The first word must start at the playhead.")

        # A rest can sit inside a line or span the padding of two adjacent lines.
        index = next((i for i, line in enumerate(self.lines) if line["end"] > at), len(self.lines))
        stop = index
        prefix, suffix = [], []
        while stop < len(self.lines) and self.lines[stop]["start"] < previous:
            line = self.lines[stop]
            words = line["words"]
            if not words or any(w["start"] < previous and w["end"] > at for w in words):
                raise ValueError(f"Choose a gap of at least {previous-at:.3f} s without lyrics.")
            if line["text"].split() != [w["word"] for w in words]:
                raise ValueError("Confirm the destination lyrics in Edit entire line first.")
            left = [w for w in words if w["end"] <= at]
            right = [w for w in words if w["start"] >= previous]
            if words != left + right or (left and suffix):
                raise ValueError("Fix the destination line timings before pasting.")
            if left:
                prefix.append(_with_words(dict(line, end=left[-1]["end"]), left))
            if right:
                suffix.append(_with_words(dict(line, start=right[0]["start"]), right))
            stop += 1

        after = prefix + inserted + suffix
        command = (index+len(prefix), None, "paste", at, fragment)
        self.history.append((index, self.lines[index:stop], after, command))
        self.redo_history.clear()
        self.lines[index:stop] = after
        return self._selection_after(command, after)

    def fragment(self, first, last):
        """Bound the search by unselected neighbors and a little context in gaps."""
        keys, words, left, right = self._range(first, last)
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
        for (row, col), (a, b, *score) in zip(keys, times):
            if score and (len(score) != 1 or not valid_score(score[0])):
                raise ValueError("Invalid alignment score.")
            if not previous <= a < b <= end:
                raise ValueError("Alignment overlaps another word or exceeds the selection.")
            line = after[row-i]
            line["words"][col] = retime_word(line["words"][col], a, b)
            line["words"][col].pop("ctc_score", None)
            if score:
                line["words"][col]["ctc_score"] = score[0]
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

    def alignment_preview(self, regions):
        """Validate on a private line list. apply_alignment copies every affected line."""
        trial = copy(self)
        trial.lines = self.lines.copy()
        trial.history, trial.redo_history = [], []
        previous = None
        for first, last, times in regions:
            first, last = tuple(first), tuple(last)
            if previous is not None and first <= previous:
                raise ValueError("Alignment regions overlap or are out of order.")
            trial.apply_alignment(first, last, times)
            previous = last
        return trial

    def apply_alignment_batch(self, regions):
        if not regions:
            return None
        trial = self.alignment_preview(regions)
        if not trial.history:
            return None
        first = tuple(regions[0][0])
        start, stop = first[0], regions[-1][1][0]+1
        before, after = self.lines[start:stop], trial.lines[start:stop]
        command = (*first, "alignment_batch", regions)
        self.history.append((start, before, after, command))
        self.redo_history.clear()
        self.lines[start:stop] = after
        return first

    def undo(self):
        edit = self.history.pop()
        first, before, after, command = edit
        self.redo_history.append(edit)
        if command[2] == "marker":
            self.markers = before
            return None
        index, word_index = command[:2]
        self.lines[first:first + len(after)] = before
        if command[2] == "paste":
            return min(first, len(self.lines)-1), None
        if command[2] == "shift":
            return index, word_index, command[3]
        return index, word_index

    def redo(self):
        edit = self.redo_history.pop()
        first, before, after, command = edit
        self.history.append(edit)
        if command[2] == "marker":
            self.markers = after
            return None
        self.lines[first:first + len(before)] = after
        return self._selection_after(command, after)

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
            if self.markers or any(edit[-1][2] == "marker" for edit in self.history):
                data["markers"] = self.markers
            data.update(lines=self.lines, audio=tracks)
            if any(edit[-1][2] != "marker" for edit in self.history):
                data["alignment_method"] = "Manual"
            write_json(transcript / "karaoke.words.json", project_data(data))
            lines = transcript_to_lines({"segments": self.lines})
            (transcript / "karaoke.lrc").write_text(build_lrc(lines), encoding="utf-8")
            name = re.sub(r" - Edited(?: \(\d+\))?$", "", original.name)
            link_version(project, source, "Edited")
            return publish_project(project, root, name + " - Edited")


class TimingDraft:
    """Keep the original transcript intact. Replay edits only against the same source."""

    def __init__(self, source):
        self.path = source.with_name("." + source.name + ".draft")
        self.source = source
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
        if not isinstance(data, dict) or (data.get("source") != self.digest and
                                         not migrated_draft_matches(self.source, data.get("source"))):
            raise ValueError("The original transcript has changed.")
        restored = TimingEditor(original.lines, original.duration, original.markers)
        try:
            for command in data["edits"]:
                if len(command) == 4 and command[2] == "alignment_batch":
                    restored.apply_alignment_batch(command[3])
                    continue
                if len(command) == 4 and command[2] == "syllables":
                    restored.set_syllables(command[3])
                    continue
                if len(command) == 8 and command[2] == "replace":
                    restored.replace_lyrics(*command[3:])
                    continue
                if len(command) == 5 and command[2] == "marker":
                    restored.set_marker(command[3], command[4])
                    continue
                if len(command) == 5 and command[2] == "paste":
                    restored.paste_fragment(command[3], command[4])
                    continue
                if len(command) == 5 and command[2] == "shift":
                    index, word, _, last, offset_ms = command
                    restored.shift_range((index, word), tuple(last), offset_ms)
                    continue
                if len(command) == 5 and command[2] == "text":
                    index, word, _, action, text = command
                    restored.edit_text(index, word, action, text)
                    continue
                if len(command) == 5 and command[2] == "align":
                    index, word, _, last, times = command
                    restored.apply_alignment((index, word), tuple(last), times)
                    continue
                index, word, start, end, adjust, marks = command
                if not 0 <= index < len(restored.lines) or (word is not None and word < 0):
                    raise ValueError("Invalid selection.")
                restored.change(index, word, start, end, adjust, marks)
        except (KeyError, IndexError, TypeError, ValueError, AttributeError) as exc:
            raise ValueError("Invalid timing draft.") from exc
        return restored
