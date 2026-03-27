# karaoke-rules.md

## Project Goal

This project is a **local karaoke generator for Windows 11**.

Pipeline:
audio → Demucs → WhisperX → (lyrics alignment) → karaoke player

Main requirement:

* output must be **clean lyrics synced with timing**
* no ASR garbage in final result

---

## Core Principles

### 1. Lyrics are the source of truth

If `.txt` lyrics file exists:

* ALWAYS use lyrics text
* NEVER trust Whisper text
* NEVER mix Whisper + lyrics
* NEVER use fuzzy matching or partial replacement

Correct:

* lyrics define 100% of words

Forbidden:

* keeping Whisper words
* hybrid alignment
* similarity-based replacement

---

### 2. Strict alignment only

Alignment must work like:

* Whisper → provides timing
* Lyrics → provides text

Implementation rules:

* split lyrics by lines (`\n`)
* map each segment → one lyrics line
* distribute words evenly across segment duration

Forbidden:

* regex word splitting like `\w+`
* merging words into one stream
* reordering words
* modifying lyrics text

---

### 3. No LLM in lyrics mode

If lyrics file exists:

* DO NOT call LLM
* DO NOT cleanup text
* DO NOT reformat lyrics

LLM is allowed ONLY when:

* no lyrics file exists

---

### 4. Preserve structure

Final output must follow:

* `segments[i].text` = EXACT line from lyrics
* `segments[i].words` = words from that line
* order must match original lyrics

---

### 5. Never degrade output

If something fails:

* fallback to lyrics
* NOT to Whisper

---

## Python & Environment

* Python version: **3.10 ONLY**
* Must use venv:
  `venv\Scripts\activate`

---

## Audio pipeline rules

### Demucs

* must output:

  * vocals.wav
  * no_vocals.wav

### WhisperX

* used ONLY for timing
* text output is NOT trusted

---

## File expectations

### Input:

* audio file (mp3/wav/etc)
* optional lyrics file with SAME NAME:
  `song.mp3` + `song.txt`

### Output:

* karaoke.words.json (main file)
* karaoke.lrc
* stems/

---

## Forbidden changes

Kilo Code MUST NOT:

* reintroduce `_align_words_hybrid`
* reintroduce fuzzy matching
* modify lyrics text
* mix Whisper words into final output
* change alignment logic without explicit instruction

---

## Expected result

Final karaoke:

* clean lyrics (100% from txt)
* correct timing (from Whisper)
* no corrupted words
* no duplicated or merged phrases

---

## Debug rules

If output looks wrong:

1. Check lyrics file is loaded
2. Check strict alignment is used
3. Ensure no hybrid logic is present

---

## Player rules

* player uses `karaoke.words.json`

* must display:

  * current line
  * word highlighting
  * next line

* text must match lyrics EXACTLY

---

## Mental model

Think of system as:

```
timing engine (Whisper)
    +
text source (lyrics.txt)
```

NOT:

```
AI-generated lyrics fixer
```

---

## Golden rule

> If lyrics exist — they override EVERYTHING
