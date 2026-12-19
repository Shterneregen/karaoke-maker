"""Suggest localized lyric edits without modifying the editor or supplied text."""
from bisect import bisect_right
from dataclasses import dataclass
from difflib import SequenceMatcher


@dataclass(frozen=True)
class Suggestion:
    line: int
    word: int
    reason: str
    before: str
    after: str
    action: str
    text: str = ""


def _key(token):
    return "".join(c for c in token.casefold() if c.isalnum()).replace("ё", "е")


def _review_line(index, line, heard):
    tokens = [w["word"] for w in line["words"]]
    if not tokens or tokens != line["text"].split():
        return
    keys = list(map(_key, tokens))
    recognized = list(map(_key, heard))
    for pos in range(len(keys)-1):
        key = keys[pos]
        if not key or key != keys[pos+1] or (pos and key == keys[pos-1]):
            continue
        if recognized and recognized.count(key) >= keys.count(key):
            continue
        # Keep the first spelling unless the second carries final punctuation.
        remove = pos if not tokens[pos+1][-1].isalnum() else pos+1
        after = tokens[:remove] + tokens[remove+1:]
        yield Suggestion(index, remove, "Possible repeated word", line["text"], " ".join(after), "delete")

    if not recognized or "".join(keys) == "".join(recognized):
        return
    # Only insert short runs next to matching lyrics. Never turn substitutions
    # or unanchored ASR segments into replacements for the user's text.
    for op, i, _, a, b in SequenceMatcher(None, keys, recognized, autojunk=False).get_opcodes():
        if op != "insert" or b-a > 3 or not all(recognized[a:b]):
            continue
        left = i > 0 and a > 0 and keys[i-1] == recognized[a-1]
        right = i < len(keys) and b < len(heard) and keys[i] == recognized[b]
        if (i and not left) or (i < len(keys) and not right):
            continue
        missing = heard[a:b]
        after = tokens[:i] + missing + tokens[i:]
        yield Suggestion(index, min(i, len(tokens)-1), "Possible missing words", line["text"],
                         " ".join(after), "before" if i < len(tokens) else "after", " ".join(missing))


def review_words(lines, observations=()):
    """Assign observed word midpoints to the nearest phrase, ignoring long breaks."""
    groups = [[] for _ in lines]
    if not lines:
        return []
    cuts = [(a["end"] + b["start"]) / 2 for a, b in zip(lines, lines[1:])]
    for time, token in observations:
        index = bisect_right(cuts, time)
        line = lines[index]
        if line["start"] - .65 <= time <= line["end"] + .65 and _key(token):
            groups[index].append(token)
    return [suggestion for i, line in enumerate(lines) for suggestion in _review_line(i, line, groups[i])]
