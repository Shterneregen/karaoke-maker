from __future__ import annotations

import json
from typing import Any

import requests

from karaoke_app.core.config import AppConfig


class LLMError(RuntimeError):
    pass


def _extract_json_text(content: str) -> str:
    content = content.strip()
    if content.startswith("```"):
        content = content.strip("`")
        if content.startswith("json"):
            content = content[4:].lstrip()
    start = content.find("{");
    end = content.rfind("}")
    if start != -1 and end != -1 and end > start:
        return content[start:end + 1]
    return content


def cleanup_transcript_with_llm(cfg: AppConfig, transcript: dict[str, Any], timeout: int = 60) -> dict[str, Any]:
    if not cfg.llm.enabled:
        return transcript
    if not cfg.llm.api_key or not cfg.llm.base_url or not cfg.llm.model:
        raise LLMError('LLM cleanup requires a base URL, API key and model.')
    url = cfg.llm.base_url.rstrip('/') + '/chat/completions'
    headers = {'Authorization': f'Bearer {cfg.llm.api_key}', 'Content-Type': 'application/json'}
    payload = {
        'model': cfg.llm.model,
        'temperature': 0,
        'messages': [
            {'role': 'system', 'content': cfg.llm.cleanup_prompt},
            {'role': 'user', 'content': json.dumps({'segments': transcript.get('segments', [])}, ensure_ascii=False)},
        ],
    }
    response = requests.post(url, headers=headers, json=payload, timeout=timeout)
    response.raise_for_status()
    data = response.json()
    try:
        content = data['choices'][0]['message']['content']
        cleaned = json.loads(_extract_json_text(content))
        if not isinstance(cleaned, dict) or 'segments' not in cleaned:
            raise LLMError('The LLM response must contain a segments field.')
        return {'segments': cleaned['segments'], 'language': transcript.get('language', '')}
    except Exception as exc:
        raise LLMError(f'Could not parse the LLM response: {exc}') from exc
