"""Run in the CPU environment, outside the desktop application."""
import json
import sys
from pathlib import Path

import librosa
import numpy as np


RATE = 11025
HOP = 1024


def detect_beats(path, output):
    """Keep the original time origin, including silence before the first beat."""
    duration = librosa.get_duration(path=path)
    if not 3 <= duration <= 600:
        raise ValueError("Beat analysis requires 3 seconds to 10 minutes of audio.")
    samples, _ = librosa.load(path, sr=RATE, mono=True)
    _, beats = librosa.beat.beat_track(y=samples, sr=RATE, hop_length=128, units="time")
    result = {}
    if len(beats) >= 4:
        result = {"bpm": round(60 / float(np.median(np.diff(beats))), 1), "beats": beats.tolist()}
    output.write_text(json.dumps(result), encoding="utf-8")


def transpose_for_match(x, y):
    """Compare all pitch rotations on a bounded coarse path before full DTW."""
    # Keep short tracks at full resolution. Limit long tracks to 240 frames per side.
    stride = max(1, (max(x.shape[1], y.shape[1])+239)//240)
    left, right = x[:, ::stride], y[:, ::stride]
    costs = []
    for semitones in range(12):
        distance = librosa.sequence.dtw(
            X=np.roll(left, semitones, axis=0), Y=right, metric="euclidean",
            weights_add=np.array([0., .18, .18]), backtrack=False,
        )
        costs.append(float(distance[-1, -1]))
    best, second = sorted(range(12), key=costs.__getitem__)[:2]
    # Prefer the original key when repeated chords give several similar matches.
    if costs[best] >= .85 * costs[0] or costs[best] >= .95 * costs[second]:
        return 0
    return best if best <= 6 else best - 12


def features(path):
    duration = librosa.get_duration(path=path)
    if not 3 <= duration <= 600:
        raise ValueError("Alignment requires tracks between 3 seconds and 10 minutes.")
    samples, _ = librosa.load(path, sr=RATE, mono=True)
    if np.max(np.abs(samples)) < 1e-5:
        raise ValueError("Cannot align silent audio.")
    samples, bounds = librosa.effects.trim(samples, top_db=40, hop_length=256)
    chroma = librosa.feature.chroma_cqt(y=samples, sr=RATE, hop_length=HOP, norm=2)
    return chroma, float(bounds[0]) / RATE, duration


def align(reference, target, folder):
    print("Analyzing pitch patterns in both tracks...", flush=True)
    x, start_x, duration_x = features(reference)
    y, start_y, duration_y = features(target)
    if x.shape[1] * y.shape[1] > 16_000_000:
        raise ValueError("Tracks are too long for alignment. Trim them to about six minutes.")

    # Penalize insertions and deletions so repeated chords do not dominate the path.
    print("Matching the two performances...", flush=True)
    shift = transpose_for_match(x, y)
    if shift:
        print(f"Matching the backing track at {shift:+d} semitones.", flush=True)
        x = np.roll(x, shift, axis=0)
    distances, path = librosa.sequence.dtw(
        X=x, Y=y, metric="euclidean", weights_add=np.array([0., .18, .18])
    )
    i, j = path[::-1].T
    # Collapse vertical steps, then interpolate across horizontal runs.
    frames, first, counts = np.unique(i, return_index=True, return_counts=True)
    centers = (j[first] + j[first + counts - 1]) / 2
    keep = np.r_[True, np.diff(centers) > 0]
    source = start_x + frames[keep] * HOP / RATE
    mapped = start_y + centers[keep] * HOP / RATE
    # DTW must reach both endpoints. A longer outro can otherwise stretch
    # the last syllable by several seconds. Extrapolate from the preceding beat.
    jumps = np.flatnonzero((np.diff(mapped) > 1.) & (source[1:] > duration_x - 2.))
    if jumps.size:
        cutoff = jumps[0] + 1
        source, mapped = source[:cutoff], mapped[:cutoff]
    if len(source) < 2:
        raise ValueError("No usable alignment found.")
    points = np.column_stack((source, mapped))
    report = {
        "reference_seconds": duration_x, "instrumental_seconds": duration_y,
        "mean_cost": float(distances[-1, -1] / len(path)),
        "matched_frames": len(points),
        "pitch_shift_semitones": shift,
    }
    (folder / "time_mapping.json").write_text(json.dumps(points.tolist()), encoding="utf-8")
    (folder / "alignment_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    if sys.argv[1] == "--beats":
        detect_beats(sys.argv[2], Path(sys.argv[3]))
    else:
        align(sys.argv[1], sys.argv[2], Path(sys.argv[3]))
