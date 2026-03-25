# Karaoke Clone Local for Windows 11

Локальный инструмент для создания караоке-проектов на Windows 11.

Что умеет:
- drag & drop аудио
- разделение вокала и инструментала через Demucs
- распознавание и тайминги через WhisperX
- word-level JSON для подсветки слов
- встроенный плеер
- опциональная LLM-постобработка текста
- упаковка в `.exe` через PyInstaller

---

## Быстрый старт

```bash
cd /d F:\Karaoke\karaoke_clone
py -3.10 -m venv venv
venv\Scripts\activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python src\app.py
```

---

## Требования

- Windows 11
- Python 3.10 или 3.11
- FFmpeg (в PATH)

---

## Проверка

```bash
python --version
ffmpeg -version
```

---

## Установка зависимостей

```bash
python -m pip install -r requirements.txt
```

---

## Запуск

```bash
python src\app.py
```

---

## Выходные файлы

- vocals.wav
- no_vocals.wav
- karaoke.lrc
- karaoke.words.json
- karaoke.cleaned.json

---

## LLM (опционально)

```json
"llm": {
  "enabled": true,
  "base_url": "https://api.openai.com/v1",
  "api_key": "YOUR_KEY",
  "model": "gpt-4.1-mini"
}
```

---

## Сборка EXE

```bash
build_exe.bat
```

или

```bash
pyinstaller --onefile src\app.py
```
