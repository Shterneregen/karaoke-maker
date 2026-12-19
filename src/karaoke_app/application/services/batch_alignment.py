"""Prepare independent alignment proposals against a frozen editor snapshot."""
from dataclasses import dataclass

from karaoke_app.application.services.timing_quality import timing_issues
from karaoke_app.infrastructure.media.fragment import align_fragment


@dataclass(frozen=True)
class Proposal:
    times: list
    issues: dict
    changed: bool


def flagged_regions(lines, issues):
    """Keep passing words outside the selection and leave room for clip padding."""
    regions = []
    first = None
    start = last_end = 0
    for i, line in enumerate(lines):
        if not line["words"]:
            first = None
        for j, word in enumerate(line["words"]):
            key = i, j
            if key not in issues:
                first = None
                continue
            if (first is None or word["start"] - last_end > 1
                    or word["end"] - start > 59):
                first, start = key, word["start"]
                regions.append((first, key))
            else:
                regions[-1] = first, key
            last_end = word["end"]
    return regions


def propose_alignment(model, region, path, vocals, envelope, cfg):
    first, last = region
    keys, words, start, end = model.fragment(first, last)
    times = align_fragment(path, vocals, words, start, end, cfg=cfg)
    trial = model.alignment_preview([(first, last, times)])
    # Keep one neighboring line on each side for overlap checks.
    offset = max(0, first[0]-1)
    issues = timing_issues(trial.lines[offset:last[0]+2], model.duration, envelope)
    remaining = {(i, j): issues[i-offset, j] for i, j in keys if (i-offset, j) in issues}
    return Proposal(times, remaining, bool(trial.history))
