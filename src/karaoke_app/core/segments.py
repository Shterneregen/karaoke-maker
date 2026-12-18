"""Canonical timing units for project files, editing and rendering."""
from math import isfinite


def segmented(word):
    """Return a word with validated, absolute segment times in seconds."""
    token = word["word"]
    start, end = word["start"], word["end"]
    if not isinstance(token, str) or not token.strip() or not (isfinite(start) and 0 <= start <= end and isfinite(end)):
        raise ValueError("Invalid timed word in transcript.")
    parts = word.get("syllables", [dict(text=token, start=start, end=end)])
    if not isinstance(parts, list) or not parts:
        raise ValueError("A word must contain at least one segment.")
    # Preserve a legacy point word for Sync checks until the user fixes its duration.
    point = start == end and len(parts) == 1
    previous = start
    for part in parts:
        if (not isinstance(part["text"], str) or not part["text"]
                or not previous <= part["start"] <= part["end"] <= end
                or (not point and part["start"] == part["end"])):
            raise ValueError(f"Invalid segment in {token}.")
        previous = part["end"]
    if "".join(part["text"] for part in parts) != token:
        raise ValueError(f"Segments do not match {token}.")
    return dict(word, syllables=parts)


def retime_word(word, start, end):
    """Scale internal boundaries and pauses with the word."""
    a, b = word["start"], word["end"]
    if end <= start:
        raise ValueError("The interval is too short for the words in this line.")
    if a == b:
        return segmented(dict(word, start=start, end=end,
                              syllables=[dict(word["syllables"][0], start=start, end=end)]))

    def move(t):
        if t == a:
            return start
        if t == b:
            return end
        return start + (t-a)/(b-a)*(end-start)

    parts = [dict(p, start=move(p["start"]), end=move(p["end"])) for p in word["syllables"]]
    return segmented(dict(word, start=start, end=end, syllables=parts))


def highlight_segments(words, mode="Progressive"):
    """Yield visible text, absolute interval and separator without splitting the displayed word."""
    for word in words:
        if mode == "Word":
            yield word["word"], word["start"], word["end"], " "
            continue
        parts = word["syllables"] if "syllables" in word else segmented(word)["syllables"]
        for i, part in enumerate(parts):
            yield part["text"], part["start"], part["end"], " " if i == len(parts)-1 else ""
