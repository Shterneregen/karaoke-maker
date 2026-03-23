from __future__ import annotations

import json
from typing import Any

import requests

from config import AppConfig


class LLMError(RuntimeError):
    pass


def cleanup_transcript_with_llm(cfg: AppConfig, transcript: dict[str, Any], timeout: int = 120) -> dict[str, Any]:
    if not cfg.llm.enabled:
        return transcript
    if not cfg.llm.api_key or not cfg.llm.base_url or not cfg.llm.model:
        raise LLMError('LLM включён, но не заполнены base_url / api_key / model.')

    url = cfg.llm.base_url.rstrip('/') + '/chat/completions'
    headers = {
        'Authorization': f'Bearer {cfg.llm.api_key}',
        'Content-Type': 'application/json',
    }
    schema = {
        'type': 'object',
        'properties': {
            'segments': {
                'type': 'array',
                'items': {
                    'type': 'object',
                    'properties': {
                        'start': {'type': 'number'},
                        'end': {'type': 'number'},
                        'text': {'type': 'string'},
                        'words': {
                            'type': 'array',
                            'items': {
                                'type': 'object',
                                'properties': {
                                    'word': {'type': 'string'},
                                    'start': {'type': 'number'},
                                    'end': {'type': 'number'},
                                },
                                'required': ['word', 'start', 'end'],
                                'additionalProperties': False,
                            },
                        },
                    },
                    'required': ['start', 'end', 'text', 'words'],
                    'additionalProperties': False,
                },
            }
        },
        'required': ['segments'],
        'additionalProperties': False,
    }
    payload = {
        'model': cfg.llm.model,
        'temperature': 0,
        'response_format': {
            'type': 'json_schema',
            'json_schema': {
                'name': 'karaoke_cleanup',
                'strict': True,
                'schema': schema,
            },
        },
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
        cleaned = json.loads(content)
        return {'segments': cleaned['segments'], 'language': transcript.get('language', '')}
    except Exception as exc:  # noqa: BLE001
        raise LLMError(f'Не удалось разобрать ответ LLM: {exc}') from exc
