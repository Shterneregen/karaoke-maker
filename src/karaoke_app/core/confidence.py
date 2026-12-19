"""Optional model observations, independent of timing checks and manual edits."""


def valid_score(value):
    return type(value) in (float, int) and 0 <= value <= 1


def model_scores(word):
    return {key: word[key] for key in ("whisper_probability", "ctc_score") if valid_score(word.get(key))}
