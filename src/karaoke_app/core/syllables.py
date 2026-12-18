"""Offline spelling-based suggestions. No changes to the underlying lyric tokens."""
import re
from math import isfinite

from .segments import segmented


_RUSSIAN = "аеёиоуыэюя"
_ENGLISH = "aeiouy"
_ONSETS = {"bl", "br", "ch", "cl", "cr", "dr", "fl", "fr", "gl", "gr", "ph", "pl", "pr",
           "sh", "sk", "sl", "sm", "sn", "sp", "st", "sw", "th", "tr", "tw", "wh", "wr",
           "scr", "shr", "spl", "spr", "str", "thr"}


def _nuclei(letters, russian):
    if russian:
        return [i for i, c in enumerate(letters) if c in _RUSSIAN]
    if letters == "karaoke":
        return [1, 3, 4, 6]
    vowels = []
    for i, c in enumerate(letters):
        if c not in _ENGLISH or (c == "y" and not i):
            continue
        if i and letters[i-1] in _ENGLISH and letters[i-1:i+1] not in ("ia", "io", "ua"):
            continue
        if letters[i-2:i+2] in ("tion", "sion"):
            continue
        vowels.append(i)
    if len(vowels) > 1 and letters.endswith("ed") and letters[-3] not in "td" and vowels[-1] == len(letters)-2:
        vowels.pop()
    if len(vowels) > 1 and vowels[-1] == len(letters)-1 and letters.endswith("e"):
        if not (letters.endswith("le") and letters[-3] not in _ENGLISH):
            vowels.pop()
    return vowels


def suggest_syllables(token):
    """Split at vowel groups while preserving case, punctuation and combining marks."""
    bounds = [0]
    for match in re.finditer(r"[а-яёА-ЯЁa-zA-Z\u0300-\u036f]+", token):
        positions = [i for i in range(*match.span()) if token[i].isalpha()]
        letters = "".join(token[i].lower() for i in positions)
        if not letters:
            continue
        russian = any(c in _RUSSIAN for c in letters)
        vowels = _nuclei(letters, russian)
        if vowels and any(c.isalpha() for c in token[:positions[0]]):
            bounds.append(positions[0])
        for a, b in zip(vowels, vowels[1:]):
            cluster = letters[a+1:b]
            cut = a+1
            if russian:
                if len(cluster) > 1 and (cluster[0] in "йлмнр" or cluster[0] == cluster[1]):
                    cut += 1
                while cut < b and letters[cut] in "ьъй":
                    cut += 1
            elif letters[b:] == "ing" and cluster.endswith("ng"):
                cut = b
            elif letters[b:] == "e" and cluster.endswith("l"):
                cut = b-1
            elif cluster:
                cut = b-1
                while cut > a+1 and letters[cut-1:b] in _ONSETS:
                    cut -= 1
            bounds.append(positions[cut])
    return [token[a:b] for a, b in zip(bounds, bounds[1:] + [len(token)])]


def divide_word(word, texts):
    """Retain hand-timed intervals when only the spelling of a division changes."""
    if not texts or any(not t for t in texts) or "".join(texts) != word["word"]:
        raise ValueError("Keep the original word and separate nonempty syllables with |.")
    if len(texts) == len(word["syllables"]):
        return [dict(p, text=t) for p, t in zip(word["syllables"], texts)]
    start, end = word["start"], word["end"]
    if end-start < len(texts)*.001:
        raise ValueError("The word is too short to divide. Adjust its timing first.")
    edges = [start] + [round(start + i*(end-start)/len(texts), 6) for i in range(1, len(texts))] + [end]
    return [dict(text=t, start=a, end=b) for t, a, b in zip(texts, edges, edges[1:])]


def move_boundary(word, index, at):
    """Move a shared internal edge. Preserve any pre-existing pause between the parts."""
    parts = word["syllables"].copy()
    if not 0 < index < len(parts) or not isfinite(at):
        raise ValueError("Choose an internal syllable boundary.")
    left, right = parts[index-1:index+1]
    gap = right["start"] - left["end"]
    low, high = left["start"] + .001, right["end"] - gap - .001
    if low > high:
        raise ValueError("These syllables are too short to resize.")
    if at == left["end"]:
        return word
    at = min(high, max(low, at))
    parts[index-1] = dict(left, end=at)
    parts[index] = dict(right, start=at+gap)
    return segmented(dict(word, syllables=parts))
