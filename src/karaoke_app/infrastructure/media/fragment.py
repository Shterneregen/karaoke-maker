"""Translate a bounded selection to vocal time and back for CTC alignment."""
from bisect import bisect_right
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory

from karaoke_app.infrastructure import components
from karaoke_app.core.config import load_config
from karaoke_app.core.helpers import read_json
from karaoke_app.core.syllables import suggest_syllables
from .pipeline import CTC_LANGUAGES, _ctc_times, _detect_device, _forced_segments, _run, _whisper, detect_best_runtime, get_app_dir


def timing_maps(folder):
    maps = []
    while (folder / "time_mapping.json").is_file():
        src, dst = zip(*json.loads((folder / "time_mapping.json").read_bytes()))
        if (len(src) < 2 or not all(map(math.isfinite, (*src, *dst)))
                or any(a >= b for a, b in zip(src, src[1:]))
                or any(a > b for a, b in zip(dst, dst[1:]))):
            raise ValueError("Invalid timing map.")
        maps.append((dst, src))
        folder = folder / "previous"
    return maps


def convert_time(t, maps):
    for src, dst in maps:
        i = bisect_right(src, t)
        if i == 0 or i == len(src):
            edge = 0 if i == 0 else -1
            t += dst[edge] - src[edge]
        else:
            ratio = (t - src[i-1]) / (src[i] - src[i-1])
            t = dst[i-1] + ratio * (dst[i] - dst[i-1])
    return t


def recognize_vocals(path, vocals, cfg):
    """Read independent Whisper observations without writing to the project."""
    maps = timing_maps(path.parent.parent / "alignment")
    forward = [(src, dst) for dst, src in reversed(maps)]
    language = read_json(path).get("language") or cfg.language
    python = detect_best_runtime(get_app_dir(), cfg.device)

    def log(_):
        pass

    device, compute = _detect_device(cfg, python, log)
    with TemporaryDirectory() as work:
        data = _whisper(vocals, language, Path(work) / "review.json", cfg, python, device, compute, log)
    observations = []
    for segment in data["segments"]:
        for word in segment.get("words", []):
            token = word["word"].strip()
            if len(token.split()) != 1 or not 0 <= word["start"] <= word["end"]:
                continue
            midpoint = (word["start"] + word["end"]) / 2
            observations.append((convert_time(midpoint, forward), token))
    if not observations:
        raise ValueError("Whisper returned no timed words.")
    return observations


def _align_audio(path, vocals, words, start, end, cfg, *, characters=False):
    maps = timing_maps(path.parent.parent / "alignment")
    left = max(0., convert_time(start, maps))
    right = convert_time(end, maps)
    limit = 600 if characters else 60
    if not .06 <= right - left <= limit:
        raise ValueError(f"Select between 60 ms and {limit} seconds of vocals.")
    text = " ".join(words)
    language = read_json(path).get("language") or cfg.language
    letters = [c for c in text.lower() if c.isalpha()]
    if language in ("auto", "en", "ru") and any("а" <= c <= "я" or c == "ё" for c in letters):
        language = "ru"
    elif language == "auto" and all(c.isascii() for c in letters):
        language = "en"
    if language not in CTC_LANGUAGES:
        raise ValueError("Forced Alignment supports these language codes: " + ", ".join(CTC_LANGUAGES))
    if any(len(w.split()) != 1 or not any(c.isalpha() for c in w) for w in words):
        raise ValueError("Select words containing letters, without standalone numbers or punctuation.")

    def log(_):
        pass

    with TemporaryDirectory() as work:
        clip = Path(work) / "vocals.wav"
        _run([components.media_tool("ffmpeg"), "-nostdin", "-v", "error", "-ss", str(left), "-i", vocals,
              "-t", str(right-left), "-ar", "16000", "-ac", "1", clip], log)
        python = detect_best_runtime(get_app_dir(), cfg.device)
        device, _ = _detect_device(cfg, python, log)
        if characters:
            result = _ctc_times(words, language, clip, python, device, log, characters=True)
        else:
            result = _forced_segments(text, language, clip, python, device, log)
    forward = [(src, dst) for dst, src in reversed(maps)]

    def project_time(t):
        return min(end, max(start, round(convert_time(t + left, forward), 3)))

    return result, project_time


def align_fragment(path, vocals, words, start, end, *, cfg=None):
    """Run only Forced Alignment. Never transcribe or replace the selected lyrics."""
    segments, project_time = _align_audio(path, vocals, words, start, end, cfg or load_config())
    aligned = [w for line in segments for w in line["words"]]
    if [w["word"] for w in aligned] != words:
        raise ValueError("Alignment did not preserve all selected words.")
    return [(project_time(w["start"]), project_time(w["end"])) +
            ((w["ctc_score"],) if "ctc_score" in w else ()) for w in aligned]


def _syllable_parts(word, texts, frames, project_time):
    """Use the first aligned letter of each following syllable as its onset."""
    counts = [sum(c.isalpha() for c in text.lower()) for text in texts]
    if not all(counts) or sum(counts) != len(frames):
        return None
    previous = 0.
    for start, end, score in frames:
        if not (previous <= start < end and math.isfinite(end) and 0 <= score <= 1):
            return None
        previous = end
    old = word["syllables"]
    if len(old) != len(texts):
        old = [dict(text=t) for t in texts]
    parts = [dict(p) for p in old]
    parts[0]["start"] = old[0].get("start", word["start"])
    parts[-1]["end"] = old[-1].get("end", word["end"])
    offset = 0
    for i, count in enumerate(counts):
        # A forced path exists even through poor audio. Reject weak anchors rather
        # than guessing, and never clip an out-of-word onset onto a word edge.
        if max(frame[2] for frame in frames[offset:offset+count]) < .1:
            return None
        if i:
            onset, _, score = frames[offset]
            if score < .1:
                return None
            gap = old[i].get("start", 0) - old[i-1].get("end", 0)
            parts[i]["start"] = project_time(onset)
            parts[i-1]["end"] = parts[i]["start"] - gap
        offset += count
    if any(p["end"] - p["start"] < .035 for p in parts):
        return None
    return parts


def align_syllables(path, vocals, selection, cfg):
    """Return only supported changes. Single-syllable words provide CTC context."""
    entries = []
    for i, j, word in selection:
        token = word["word"]
        if not any(c.isalpha() for c in token):
            continue
        texts = [p["text"] for p in word["syllables"]]
        if len(texts) == 1:
            texts = suggest_syllables(token)
        entries.append((i, j, word, texts))
    if not any(len(texts) > 1 for _, _, _, texts in entries):
        raise ValueError("No syllable boundaries to align. Try Edit word divisions first.")
    words = [word["word"] for _, _, word, _ in entries]
    start = max(0., entries[0][2]["start"] - .2)
    end = entries[-1][2]["end"] + .2
    rows, project_time = _align_audio(path, vocals, words, start, end, cfg, characters=True)
    changes = []
    skipped = 0
    for (i, j, word, texts), frames in zip(entries, rows, strict=True):
        if len(texts) < 2:
            continue
        parts = _syllable_parts(word, texts, frames, project_time)
        if parts is None:
            skipped += 1
        elif parts != word["syllables"]:
            changes.append((i, j, parts))
    return changes, skipped
