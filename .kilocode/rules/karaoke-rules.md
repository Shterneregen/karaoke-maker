# Karaoke Rules (LLM-Optimized)

## 0) Mission

Build a **local Windows 11 karaoke generator** that outputs:

- clean lyrics
- accurate timing
- zero ASR garbage in final lyrics

Pipeline:

`audio -> Demucs -> WhisperX (timing only) -> strict lyrics alignment -> karaoke player`

---

## 1) Hard Priority: Lyrics File Overrides Everything

If a matching `.txt` lyrics file exists, it is the **single source of truth** for text.

Required behavior:

- Use lyrics text for 100% of final words.
- Ignore Whisper/ASR text content.
- Preserve lyrics order exactly.
- Preserve lyrics lines exactly.

Forbidden behavior:

- Mixing Whisper words with lyrics words.
- Fuzzy matching, similarity replacement, partial replacement.
- Keeping any ASR-only words in final output.

**Golden rule:** If lyrics exist, they override everything.

---

## 2) Strict Alignment Contract

WhisperX provides timing; lyrics provide text.

Algorithm contract (lyrics mode):

1. Split lyrics by newline (`\n`) into ordered lines.
2. Map each timing segment to exactly one lyrics line (same order).
3. Set `segments[i].text` to the exact mapped lyrics line.
4. Build `segments[i].words` from that same line only.
5. Distribute word timestamps evenly within segment time bounds.

Constraints:

- Do not reorder lines.
- Do not reorder words.
- Do not merge all lyrics into one global word stream.
- Do not modify characters/case/punctuation of lyrics text.

---

## 3) LLM Usage Policy

### Lyrics mode (`song.txt` exists)

Strictly prohibited:

- No LLM calls.
- No cleanup/rewrite/reformat of lyrics.
- No AI correction of lines.

### No-lyrics mode (`song.txt` missing)

Allowed:

- LLM and ASR post-processing can be used.

---

## 4) Output Data Invariants

For final karaoke JSON:

- `segments[i].text` == exact corresponding line from lyrics file.
- `segments[i].words` contains only words from that same line.
- Segment and line order must be identical to lyrics file order.
- No duplicated phrases.
- No merged unrelated phrases.

If any alignment step fails in lyrics mode:

- fallback to lyrics-preserving behavior
- never fallback to Whisper text content

---

## 5) Environment and Runtime

- Python version: **3.10 only**
- Use virtual env: `venv\Scripts\activate`
- Target platform: Windows 11

---

## 6) Audio Pipeline Rules

### Demucs

Must produce stems:

- `vocals.wav`
- `no_vocals.wav`

### WhisperX

- Used for timing only.
- Text output is never authoritative when lyrics file exists.

---

## 7) I/O Expectations

Input:

- audio file (`.mp3`, `.wav`, etc.)
- optional lyrics file with same basename (`song.mp3` + `song.txt`)

Output:

- `karaoke.words.json` (primary player input)
- `karaoke.lrc`
- `stems/`

---

## 8) Explicitly Forbidden Code/Logic Changes

Do not:

- reintroduce `_align_words_hybrid`
- reintroduce fuzzy matching
- mix Whisper words into final lyrics output
- modify provided lyrics text
- change strict alignment semantics without explicit instruction

---

## 9) Debug Checklist (When Output Looks Wrong)

1. Confirm lyrics file is discovered and loaded.
2. Confirm strict alignment path is selected (not hybrid).
3. Confirm no LLM call in lyrics mode.
4. Confirm `segments[i].text` equals lyrics lines exactly.
5. Confirm no Whisper words leaked into final output.

---

## 10) Player Contract

Player reads `karaoke.words.json` and must display:

- current line
- per-word highlighting
- next line preview

Displayed text must exactly match lyrics source text.

---

## 11) Mental Model

Use this model:

`timing engine (WhisperX) + text source (lyrics.txt)`

Never this model:

`AI lyrics fixer`

---

## 12) Runtime Entry Point

Canonical run file is:

- `src/karaoke_app/__main__.py`

Allowed local launch commands:

- `python src\karaoke_app\__main__.py`
- `python src\karaoke_app\app.py`

Do not restore legacy root entry files in `src/`:

- `src/app.py`
- `src/config.py`
- `src/helpers.py`
- `src/llm_helper.py`
- `src/pipeline.py`
- `src/player.py`
