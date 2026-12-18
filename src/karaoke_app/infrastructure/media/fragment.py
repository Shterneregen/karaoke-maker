"""Translate a bounded selection to vocal time and back for CTC alignment."""
from bisect import bisect_right
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory

from karaoke_app.core.config import load_config
from karaoke_app.core.helpers import read_json
from .pipeline import _detect_device, _forced_segments, _run, detect_best_runtime, get_app_dir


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


def align_fragment(path, vocals, words, start, end):
    """Run only Forced Alignment. Never transcribe or replace the selected lyrics."""
    maps = timing_maps(path.parent.parent / "alignment")
    left = max(0., convert_time(start, maps))
    right = convert_time(end, maps)
    if not .06 <= right - left <= 60:
        raise ValueError("Select between 60 ms and 60 seconds of vocals.")
    cfg = load_config()
    text = " ".join(words)
    language = read_json(path).get("language") or cfg.language
    letters = [c for c in text.lower() if c.isalpha()]
    if language in ("auto", "en", "ru") and any("а" <= c <= "я" or c == "ё" for c in letters):
        language = "ru"
    elif language == "auto" and all(c.isascii() for c in letters):
        language = "en"
    if language not in ("ru", "en"):
        raise ValueError("Forced Alignment supports English and Russian vocals.")
    if any(len(w.split()) != 1 or not any(c.isalpha() for c in w) for w in words):
        raise ValueError("Select words containing letters, without standalone numbers or punctuation.")

    def log(_):
        pass

    with TemporaryDirectory() as work:
        clip = Path(work) / "vocals.wav"
        _run(["ffmpeg", "-nostdin", "-v", "error", "-ss", str(left), "-i", vocals,
              "-t", str(right-left), "-ar", "16000", "-ac", "1", clip], log)
        python = detect_best_runtime(get_app_dir())
        device, _ = _detect_device(cfg, python, log)
        segments = _forced_segments(text, language, clip, python, device, log)
    aligned = [w for line in segments for w in line["words"]]
    if [w["word"] for w in aligned] != words:
        raise ValueError("Alignment did not preserve all selected words.")
    forward = [(src, dst) for dst, src in reversed(maps)]

    def project_time(t):
        return min(end, max(start, round(convert_time(t + left, forward), 3)))

    return [(project_time(w["start"]), project_time(w["end"])) for w in aligned]
