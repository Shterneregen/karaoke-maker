# KaraokeMaker contributor guide

These instructions apply across the repository to people and coding assistants.
Keep shared rules here. Tool-specific files should point here instead of copying the rules.
See the [README](README.md) for user workflows and the [roadmap](docs/ROADMAP.md)
for planned work. Open roadmap items describe proposals, not existing behavior.

## Development workflow

- Use **KaraokeMaker** for the product name. Write new UI strings, code comments,
  documentation and commit messages in English. Preserve user content in its original language.
- Target Windows 11. The installer uses Python 3.10, FFmpeg and separate environments
  under `runtimes`. Run desktop tools from `app_env`. Let the runtime selector choose
  the CPU or CUDA environment for ML jobs. Keep CPU-only installations usable.
- Use `.\run_app.bat` or `.\KaraokeMaker.exe` for PySide6. Append `--classic` for Tkinter.
  Both use `src/karaoke_app/__main__.py`. Keep `.\run_qt.bat` and `--qt` as compatible shortcuts.
  Keep the entry point, launchers and `build_exe.bat` consistent when changing startup.
- Keep personal settings, API keys, generated media, caches, runtimes and build outputs
  out of commits. Check changes to the tracked `config.json` before staging.

## Where changes belong

Work inside `src/karaoke_app/`. Do not recreate legacy top-level modules in `src/`.

- Put new desktop features in `presentation/qt/`. Keep classic UI code in
  `presentation/ui/`. Share behavior through services instead of duplicating it in widgets.
- Use `application/services/` for workflows, editor operations and settings,
  `core/` for shared data and formatting, and `infrastructure/` for media tools,
  project storage and LLM requests.
- Run long operations off the UI thread. Update widgets on the UI thread.
  Snapshot job settings at launch and check the target project and edit revision
  before applying asynchronous results to a live selection.

## Lyrics and alignment

1. Establish the text source first. New Project supports explicit text files, pasted
   lyrics and auto transcription. A matching local `.txt` can be suggested. The classic
   local pipeline reads a same-basename sidecar. Respect the selected workflow.
2. With supplied lyrics, use only those lyrics for final text. Preserve nonblank line
   order, intentional repeats, word order, spelling, case and punctuation. Ignore blank
   lines for timing and allow whitespace tokenization. Never run LLM cleanup on supplied
   lyrics or substitute recognized words, even when alignment fails.
3. Use `infrastructure/media/pipeline.py` (`time_lyrics`) for generation alignment.
   Automatic and Forced Alignment can use Wav2Vec2 CTC for Russian and English.
   The Whisper mode and fallback use faster-whisper. Language detection, normalized
   comparisons and matching across ASR segment boundaries may guide timing only.
   Reconstruct supplied lines from their own tokens. Do not assume one ASR segment
   per lyric line or impose uniform durations on measured words.
4. With no supplied lyrics, faster-whisper provides the text. LLM cleanup is opt-in.
   Validate cleaned batches and retain the original batch on failure. Keep invalid
   explicit inputs distinct from a request for auto transcription.
5. Recalculation and fragment alignment preserve the saved or selected words.
   Only explicit lyric edits may change them. Keep fragment edits within the selected
   range and apply saved time mappings when vocals and backing use different timelines.

## Projects, editing and playback

- The player reads `transcript/karaoke.words.json`. New projects store `lines` with
  `text`, `start`, `end` and `words`. Each timed word has `word`, `start` and `end`.
  All timestamps use seconds. Keep support for legacy `segments` and intermediate ASR transcripts.
  Generate `transcript/karaoke.lrc` from the same final lines.
- Keep new intervals ordered, positive and inside the recording, with words inside
  their line. Preserve valid timing anchors and pauses. For text changes, redistribute
  only affected intervals where possible. Do not silently drop conflicting legacy text.
- Make each editor operation atomic and undoable, including changes to line count.
  Keep redo, selection, sync checks and draft replay consistent. Recover drafts only
  against the matching source. Preserve existing draft commands when extending the format.
- Save edited and retimed projects as linked versions. Preserve the source, media,
  reference IDs and alignment maps, including previous mappings. Prefer project-local
  stems after a move. Support `vocals.wav`, `no_vocals.wav`, `instrumental.wav`
  and projects with only one track.
- Keep Editor, Design, Player and Export on the same active project. Check current
  lyrics, word highlighting and next-line display against playback time. Keep live
  mixer levels independent of export settings. Check rendered previews when changing
  visual behavior because Qt and FFmpeg/libass render separately.

## Verification

Run relevant tests from the repository root. For shared behavior, run the full suite
in PowerShell with the desktop dependencies installed.

```powershell
$env:PYTHONPATH = "src"
.\runtimes\app_env\Scripts\python.exe -m unittest discover -s tests
git diff --check
```

- Add regression tests for changed behavior. Use temporary projects and mock external
  downloads or expensive model calls in unit tests. Leave real user projects untouched.
- For alignment bugs, compare the selected lyrics with final lines and words, inspect
  `alignment_method`, and test the fallback with missing, extra or joined ASR words.
- For editor changes, exercise undo, redo, draft recovery, save and reopen. Check both
  JSON and LRC. For device or display changes, distinguish simulated and hardware tests.
- Report skipped or unverified checks. Update the README for changed workflows and
  the roadmap when a tracked milestone changes.
