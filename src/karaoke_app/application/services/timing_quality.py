"""Independent model observations and timing checks. Each envelope sample spans 10 ms."""
from math import ceil, isfinite

from karaoke_app.core.confidence import model_scores


def selection_confidence(lines, first, last):
    observations = [model_scores(word) for i in range(first[0], last[0]+1)
                    for j, word in enumerate(lines[i]["words"]) if first <= (i, j) <= last]
    summaries = []
    for key, name in (("whisper_probability", "Whisper"), ("ctc_score", "CTC")):
        values = [item[key] for item in observations if key in item]
        if values:
            coverage = f" ({len(values)}/{len(observations)})" if len(observations) > 1 else ""
            summaries.append(f"{name} {sum(values)/len(values):.1%}{coverage}")
    return "   ·   ".join(summaries) or "Unavailable"


def timing_issues(lines, duration, vocals=None):
    issues = {}
    previous = None
    for i, line in enumerate(lines):
        for j, word in enumerate(line["words"]):
            key = i, j
            a, b = word["start"], word["end"]
            reasons = []
            if not (isfinite(a) and isfinite(b) and 0 <= a < b <= duration):
                reasons.append("Invalid interval")
            else:
                if a < line["start"] - .001 or b > line["end"] + .001:
                    reasons.append("Outside line")
                if b-a < .065:
                    reasons.append("Under 65 ms")
                if b-a > 2.5:
                    reasons.append("Over 2.5 s")
                if vocals:
                    frames = vocals[int(a*100):ceil(b*100)]
                    active = [k for k, level in enumerate(frames) if level >= 5]
                    if len(active) < min(3, len(frames)) or not active:
                        reasons.append("Little or no vocal signal")
                    elif active[0] >= 22:
                        reasons.append("Vocals start over 220 ms later")
                    elif len(active) < len(frames) * .15:
                        reasons.append("Mostly silent")
            if previous and a < previous[1] - .001:
                issues.setdefault(previous[0], []).append("Overlaps next word")
                reasons.append("Overlaps previous word")
            if reasons:
                issues[key] = reasons
            previous = key, b
    return {key: ", ".join(reasons) for key, reasons in sorted(issues.items())}
