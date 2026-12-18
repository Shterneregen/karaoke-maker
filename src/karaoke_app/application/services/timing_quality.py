"""Review hints, not probabilities. An envelope sample represents 10 ms."""
from math import ceil, isfinite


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
