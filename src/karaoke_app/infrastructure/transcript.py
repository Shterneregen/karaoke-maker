"""Build project payloads and validate saved schema v2 transcripts."""
import json
from math import isfinite
from pathlib import Path

from karaoke_app.core.segments import segmented


def project_data(data):
    """Add default word segments when building a new project from timed lines."""
    if not isinstance(data, dict):
        raise ValueError("Invalid project transcript.")
    version = data.get("schema_version", 2)
    if type(version) is not int or version != 2:
        raise ValueError("Unsupported project format. KaraokeMaker requires schema version 2.")
    result = dict(data, schema_version=2)
    lines = result.get("lines")
    if not isinstance(lines, list) or not lines:
        raise ValueError("The project contains no timed lyrics.")
    result["lines"] = []
    try:
        for line in lines:
            words = []
            for word in line.get("words", []):
                if "schema_version" in data and "syllables" not in word:
                    raise ValueError("A schema v2 word is missing its segments.")
                words.append(segmented(word))
            start = float(line.get("start", words[0]["start"] if words else 0))
            end = float(line.get("end", words[-1]["end"] if words else start))
            if not (isfinite(start) and isfinite(end)) or not isinstance(line.get("text", ""), str):
                raise ValueError("Invalid line in transcript.")
            result["lines"].append(dict(line, words=words, start=start, end=end, text=line.get("text", "")))
    except (AttributeError, KeyError, TypeError) as exc:
        raise ValueError("Invalid timed lyrics in transcript.") from exc
    return result


def read_project(path):
    data = json.loads(Path(path).read_bytes())
    if not isinstance(data, dict) or "schema_version" not in data:
        raise ValueError("Unsupported project format. KaraokeMaker requires schema version 2.")
    return project_data(data)
