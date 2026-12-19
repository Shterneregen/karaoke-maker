from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .confidence import model_scores


def ensure_dir(path: str | Path) -> Path:
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


def sanitize_name(name: str) -> str:
    cleaned = re.sub(r'[^\w\-. ]+', '_', name, flags=re.UNICODE).strip()
    return cleaned or 'track'


def seconds_to_lrc(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    minutes, remainder = divmod(round(seconds * 100), 6000)
    whole, fraction = divmod(remainder, 100)
    return f'[{minutes:02}:{whole:02}.{fraction:02}]'


def clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def read_json(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write_json(path: str | Path, payload: dict[str, Any]) -> None:
    Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')


@dataclass
class KaraokeLine:
    start: float
    end: float
    text: str
    words: list[dict[str, Any]]


def transcript_to_lines(transcript: dict[str, Any]) -> list[KaraokeLine]:
    lines: list[KaraokeLine] = []
    for seg in transcript.get('segments', []):
        text = (seg.get('text') or '').strip()
        if not text:
            continue
        words = []
        for word in seg.get('words', []):
            token = (word.get('word') or '').strip()
            if not token:
                continue
            start = word.get('start', seg.get('start', 0.0))
            end = word.get('end', start)
            words.append(dict(word=token, start=float(start), end=float(end), **model_scores(word)))
        start = float(seg.get('start', words[0]['start'] if words else 0.0))
        end = float(seg.get('end', words[-1]['end'] if words else start))
        lines.append(KaraokeLine(start=start, end=end, text=text, words=words))
    return lines


def build_lrc(lines: list[KaraokeLine]) -> str:
    chunks = []
    for line in lines:
        chunks.append(f'{seconds_to_lrc(line.start)} {line.text}'.rstrip())
    return '\n'.join(chunks) + ('\n' if chunks else '')


def flatten_words(lines: list[KaraokeLine]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for line_index, line in enumerate(lines):
        for word_index, word in enumerate(line.words):
            items.append({
                'line_index': line_index,
                'word_index': word_index,
                'word': word['word'],
                'start': float(word['start']),
                'end': float(word['end']),
            })
    return items

