"""Measure word boundaries on a shared audio timeline against reviewed lyrics."""
from dataclasses import dataclass
from math import ceil, isfinite
from statistics import mean


@dataclass(frozen=True)
class BoundaryErrors:
    mae_ms: float
    bias_ms: float
    p95_ms: int
    maximum_ms: int
    within_100_ms_percent: float


@dataclass(frozen=True)
class TimingAccuracy:
    word_count: int
    start: BoundaryErrors
    end: BoundaryErrors


def _words(lines):
    words = []
    for index, line in enumerate(lines, 1):
        items = line["words"]
        if not items:
            raise ValueError(f"Line {index} has no word timings.")
        if line.get("text") and line["text"].split() != [w["word"].strip() for w in items]:
            raise ValueError(f"Line {index} does not match its timed words.")
        for item in items:
            start, end = item["start"], item["end"]
            if not (isfinite(start) and isfinite(end) and 0 <= start < end):
                raise ValueError(f"Invalid word interval on line {index}.")
            words.append(item)
    if not words:
        raise ValueError("No timed words to measure.")
    return words


def _summarize(errors):
    absolute = sorted(map(abs, errors))
    return BoundaryErrors(
        mae_ms=mean(absolute),
        bias_ms=mean(errors),
        p95_ms=absolute[ceil(.95 * len(errors)) - 1],
        maximum_ms=absolute[-1],
        within_100_ms_percent=100 * sum(value <= 100 for value in absolute) / len(errors),
    )


def boundary_deltas_ms(reference, candidate):
    """Use the same millisecond precision for comparison rows and aggregate errors."""
    return tuple(round(candidate[k] * 1000) - round(reference[k] * 1000) for k in ("start", "end"))


def measure_timing_accuracy(reference, candidate):
    """Pair by lyric position across line breaks, independent of the timings being scored."""
    reviewed, measured = _words(reference), _words(candidate)
    if len(reviewed) != len(measured):
        raise ValueError(f"Word counts differ ({len(reviewed)} vs {len(measured)}).")
    starts, ends = [], []
    for index, (old, new) in enumerate(zip(reviewed, measured), 1):
        if old["word"].strip() != new["word"].strip():
            raise ValueError(f"Lyrics differ at word {index}. Compare versions with identical words.")
        start, end = boundary_deltas_ms(old, new)
        starts.append(start)
        ends.append(end)
    return TimingAccuracy(len(starts), _summarize(starts), _summarize(ends))
