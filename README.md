# Karaoke Clone Local for Windows 11

Локальный инструмент для генерации караоке-проектов на Windows 11.

## Возможности

- drag & drop аудио
- разделение на стемы через Demucs (`vocals.wav` / `no_vocals.wav`)
- получение таймингов через WhisperX
- экспорт word-level данных для подсветки слов
- встроенный плеер караоке
- опциональная LLM-постобработка (OpenAI-compatible API)
- сборка в `.exe` через PyInstaller

## Пайплайн

`audio → Demucs → WhisperX → alignment → karaoke player`

### Ключевой принцип качества

Если рядом с аудио существует файл текста (`song.mp3` + `song.txt`), то:

- текст берётся **строго из `.txt`**
- распознанный Whisper-текст не используется как источник слов
- тайминги берутся из WhisperX
- финальный результат должен содержать чистый текст из lyrics и корректные тайминги

## Вход и выход

Поддерживаемый вход: `mp3 / wav / flac / m4a / aac / ogg`

Основные выходные файлы:

- `output/<song_name>/vocals.wav`
- `output/<song_name>/no_vocals.wav`
- `output/<song_name>/karaoke.lrc`
- `output/<song_name>/karaoke.cleaned.json`
- `output/<song_name>/karaoke.words.json` (основной файл для плеера)

## Требования

- Windows 11
- **Python 3.10 (только 3.10 для этого проекта)**
- FFmpeg в `PATH`

Проверка:

```bash
python --version
ffmpeg -version
```

## Установка (рекомендуемый способ)

```bash
cd /d F:\Karaoke\karaoke_clone
py -3.10 -m venv venv
venv\Scripts\activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

## Запуск

```bash
python src\app.py
```

Если появляется `ModuleNotFoundError`, установи зависимости заново в том же интерпретаторе, которым запускаешь приложение.

## Архитектура UI и логики

Чтобы UI можно было менять независимо, проект разделён на 2 слоя:

- **UI-слой**: `src/ui/*.py` — только виджеты, `StringVar`, обработка `messagebox/filedialog`.
- **Сервисный слой**: `src/services/*.py` — бизнес-логика без `tkinter`.

Точка связывания — `src/app.py`, где создаются сервисы и передаются в UI-контроллеры.

### Сервисы

- `src/services/generation_service.py` — запуск генерации и фонового worker-потока.
- `src/services/player_service.py` — управление плеером и снапшот состояния строки/слов.
- `src/services/settings_service.py` — применение и сохранение конфигурации.

### Правило дальнейшей разработки

При добавлении нового UI/редизайна:

1. не переносить вычисления и I/O-логику в `src/ui/*`;
2. добавлять use-case в `src/services/*`;
3. в UI оставлять только биндинг кнопок и отображение состояния.

## Настройки по умолчанию (из `config.json`)

- `language: ru`
- `whisper_model: small`
- `demucs_model: htdemucs`
- `device: auto`
- `compute_type: float16`

Практика:

- `whisper_model=small` — быстрее
- `whisper_model=medium` — обычно точнее

## Важный файл весов Demucs

При проблемах с авто-скачиванием модели Demucs можно скачать файл весов вручную:

`955717e8-8726e21a.th`

Где скачать:

- официальный URL Demucs: `https://dl.fbaipublicfiles.com/demucs/hybrid_transformer/955717e8-8726e21a.th`

Куда положить в Windows:

`%USERPROFILE%\.cache\torch\hub\checkpoints\955717e8-8726e21a.th`

Пример для пользователя `admin`:

`C:\Users\admin\.cache\torch\hub\checkpoints\955717e8-8726e21a.th`

После этого Demucs использует локальный checkpoint без повторной загрузки.

## LLM (опционально)

LLM не обязателен: базовый пайплайн работает без него.

Пример блока в `config.json`:

```json
"llm": {
  "enabled": true,
  "base_url": "https://api.openai.com/v1",
  "api_key": "YOUR_KEY",
  "model": "gpt-4.1-mini"
}
```

Поддерживаются и локальные OpenAI-compatible серверы (`/chat/completions`).

## Сборка EXE

```bat
build_exe.bat
```

Альтернатива вручную:

```bash
pyinstaller --onefile src\app.py
```

Если нужен режим папки, замени `--onefile` на `--onedir`.

## Производительность и замечания

- WhisperX и Demucs тяжёлые, на CPU обработка значительно медленнее
- при наличии NVIDIA обычно лучше использовать CUDA
- LLM не заменяет Demucs и WhisperX: разделение и тайминги делают именно они
