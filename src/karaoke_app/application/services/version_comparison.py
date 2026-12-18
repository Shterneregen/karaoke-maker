"""Read-only comparison of project transcripts and editor snapshots."""
from dataclasses import dataclass
from math import isfinite
from pathlib import Path

from karaoke_app.application.services.timing_accuracy import boundary_deltas_ms
from karaoke_app.infrastructure.transcript import read_project


@dataclass(frozen=True)
class Difference:
    left: int | None
    right: int | None
    before: dict | None
    after: dict | None
    change: str
    delta: tuple[int, int] | None
    words: tuple = ()


def _pairs(before, after, key):
    """Align in song order. Prefer exact lyrics, then closer starts for repeated lyrics."""
    # Keep one cost row and one byte per cell for the path back through the edits.
    gap = 1000
    previous = [j * gap for j in range(len(after) + 1)]
    steps = []
    for i, old in enumerate(before, 1):
        row = [i * gap]
        moves = bytearray()
        for j, new in enumerate(after, 1):
            seconds = abs(old["start"] - new["start"])
            distance = 100 * seconds / (1 + seconds)
            substitution = 0 if old[key] == new[key] else 1250
            pair = previous[j-1] + substitution + distance
            remove = previous[j] + gap
            insert = row[-1] + gap
            best = min(pair, remove, insert)
            moves.append(0 if best == pair else 1 if best == remove else 2)
            row.append(best)
        previous = row
        steps.append(moves)
    i, j = len(before), len(after)
    pairs = []
    while i or j:
        move = steps[i-1][j-1] if i and j else (1 if i else 2)
        if move != 2:
            i -= 1
        if move != 1:
            j -= 1
        pairs.append((i if move != 2 else None, j if move != 1 else None))
    return reversed(pairs)


def _divisions(word):
    parts = word.get("syllables", [])
    if len(parts) <= 1:
        return ()
    return tuple((p["text"], round(p["start"]*1000), round(p["end"]*1000)) for p in parts)


def compare_lines(before, after, key="text"):
    for i, j in _pairs(before, after, key):
        old = before[i] if i is not None else None
        new = after[j] if j is not None else None
        words = ()
        if key == "text":
            words = tuple(compare_lines(old["words"] if old else [], new["words"] if new else [], "word"))
        delta = None
        if old is None:
            change = "Added"
        elif new is None:
            change = "Removed"
        else:
            delta = boundary_deltas_ms(old, new)
            text = old[key] != new[key] or any(w.change.startswith("Text") for w in words)
            timing = any(delta) or any(w.delta is None or any(w.delta) for w in words)
            changes = []
            if text:
                changes.append("Text")
            if timing:
                changes.append("Timing")
            elif any(w.change == "Syllables" for w in words) or (key == "word" and _divisions(old) != _divisions(new)):
                changes.append("Syllables")
            change = " + ".join(changes) or "Unchanged"
        yield Difference(i, j, old, new, change, delta, words)


def compare_versions(left, right):
    def load(source):
        lines = read_project(source)["lines"] if isinstance(source, Path) else source
        for line in lines:
            for item in (line, *line["words"]):
                if not all(isfinite(item[k]*1000) for k in ("start", "end")):
                    raise ValueError("Invalid timestamp in transcript.")
        return lines

    return list(compare_lines(load(left), load(right)))
