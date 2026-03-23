# Karaoke Clone Local for Windows 11

Локальный инструмент для создания караоке-проектов:
- drag & drop аудио
- разделение вокала и инструментала через Demucs
- тайминги и word-level JSON через WhisperX
- встроенный плеер с подсветкой слов
- опциональная LLM-постобработка через OpenAI-compatible API
- упаковка в `.exe` через PyInstaller

## Что делает программа

На входе: `mp3 / wav / flac / m4a / aac / ogg`

На выходе:
- `vocals.wav`
- `no_vocals.wav`
- `karaoke.lrc`
- `karaoke.cleaned.json`
- `karaoke.words.json`

## Установка

1. Установи **Python 3.10** (рекомендуется именно 3.10 для этого проекта).
2. Проверь версию Python в терминале:

```bash
python --version
```

3. Установи FFmpeg и добавь `ffmpeg/bin` в `PATH`.
4. В корне проекта установи зависимости:

```bash
python -m pip install --user -r requirements.txt
```

> Если используешь виртуальное окружение, можно без `--user`:

```bash
python -m pip install -r requirements.txt
```

## Запуск

```bash
python src/app.py
```

Если при запуске появляется ошибка `ModuleNotFoundError`, повторно установи зависимости из шага выше для того же интерпретатора Python, которым запускаешь приложение.

## Рекомендации по настройкам

- `language=ru` для русского
- `whisper_model=small` для скорости
- `whisper_model=medium` для лучшего качества
- `demucs_model=htdemucs` как основной вариант
- `device=auto` оставь по умолчанию

## Как подключить LLM

LLM здесь не обязателен: ядро караоке уже работает без него.
Он нужен только для постобработки текста:
- исправление грубых ASR-ошибок
- аккуратная очистка текста
- нормализация строк

В `config.json` включи:

```json
"llm": {
  "enabled": true,
  "base_url": "https://api.openai.com/v1",
  "api_key": "YOUR_KEY",
  "model": "gpt-4.1-mini"
}
```

Подойдут и локальные OpenAI-compatible серверы, например LiteLLM / LocalAI / vLLM proxy, если они поддерживают `/chat/completions`.

## Сборка в exe

```bat
build_exe.bat
```

Если нужен не `onefile`, можно заменить в `build_exe.bat` `--onefile` на `--onedir`.

## Важные замечания

- WhisperX и Demucs тяжёлые: на CPU всё будет заметно медленнее.
- Если у тебя NVIDIA GPU, WhisperX обычно работает быстрее с CUDA.
- LLM не делает разделение аудио и не строит тайминги: эти две задачи решают Demucs и WhisperX.
- LLM полезен как необязательный слой качества поверх базового пайплайна.
