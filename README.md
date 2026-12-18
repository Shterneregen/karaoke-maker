# KaraokeMaker for Windows

Create karaoke tracks from local audio or YouTube recordings on Windows 11. Demucs separates the vocals and backing track. Wav2Vec2 aligns lyrics to the vocals, and faster-whisper can supply missing text. Play projects in the app or export timed lyrics as LRC or JSON.

## Install and launch

Install Git, Python 3.10 and FFmpeg. Make sure FFmpeg is on PATH. From the project root in PowerShell, check the prerequisites and run the installer.

```powershell
git --version
py -3.10 --version
ffmpeg -version
.\install.bat
```

The installer creates separate environments for the desktop app and CPU processing. It also sets up a CUDA environment when it detects NVIDIA tools. CUDA can substantially reduce processing time.

Launch the app with its own interpreter.

```powershell
.\runtimes\app_env\Scripts\python.exe src\karaoke_app\__main__.py
```

You can also run the package with the same interpreter after setting `$env:PYTHONPATH = "src"` and passing `-m karaoke_app`. If an import fails, check which environment is missing the dependency. The app uses `requirements_app.txt` and the audio tools use `requirements_ml.txt`.

## PySide6 desktop preview

Run `run_qt.bat` from the project root. For an existing installation, update the desktop environment once with `runtimes\app_env\Scripts\python.exe -m pip install -r requirements_app.txt`. The classic interface remains available via `run_app.bat`.

In **Projects**, open a card or use **Import project** to choose a project folder or `karaoke.words.json`. Imported projects stay in place and appear in the library for this session. Click the KaraokeMaker logo to collapse or expand the sidebar.

**Editor**, **Design**, **Player** and **Export** share one active project. Switch between them without reopening the file. Saving an edited copy makes it active. Use the recent projects in the sidebar to switch songs.

Cards use a local `cover.jpg` or `cover.png`, a frame from a cached original clip, or a generated graphic. The editor previews the cached clip at the audio timestamp without applying video retiming. Projects without a cached clip use a gradient.

### Design and live preview

Open **Design** from the sidebar or choose **Open Design** in Export. With no active project you can try styles on sample lyrics. With a project open, the preview starts inside the first lyric. Press **Space** to play or pause, drag the seek slider to review a section, or click **First lyric** to return.

- Adjust the font, size, outline, shadow, highlighting, colors, background darkness and overlays during playback. Drag on the 16:9 canvas to move both lyric rows, or choose **Custom** and edit X and Y in 1920 × 1080 coordinates. Long lines shrink to fit the available space.
- Use a generated background, a local image, a local video or a cached YouTube clip. To cache a missing clip, run **Preview 12 s** in Export and return to Design. The preview uses a gradient until the clip is available. The optional timing map synchronizes the video to an external instrumental.
- Click **Save as…** to create a named template. Select a name under **My templates** to apply it. **Update** replaces that template with the current settings. **Delete** removes it after confirmation.
- Templates live in `video_templates.json` beside `config.json`. They preserve lyric styling, overlay choices, colors, darkening and generated background types. A template saved with a file or YouTube clip leaves the destination project's background source unchanged. Audio, file paths, URLs and encoding options are excluded.
- Click **Export** to use the current settings without saving a template. The live preview uses Qt drawing, and the final video uses FFmpeg and libass. Font metrics, fades and timing can differ slightly. The live visualizer shows a waveform approximation of the exported spectrum. Use **Preview 12 s** for a rendered check before exporting the full video.

### Projects and versions

The **Projects** page groups versions on one card. Use the version count to select a version by folder name and modification date. The selection becomes active in Editor, Player and Export. Click the card to open it. Search also matches older versions.

Open the **•••** menu for the version shown on the card.

- **New version** copies the saved project into the same group. **Save copy** in the editor and **Recalculate timings** in the player also create linked versions.
- **Duplicate** creates an independent project. Both copy actions copy local media and other files, so allow enough disk space. They exclude the editor recovery draft.
- **Rename** changes the selected folder name and keeps its version links. **Open folder** opens that folder in the file manager.
- **Delete version** moves only that folder to the app's trash. **Delete all versions** moves all versions listed in the confirmation. A standalone card offers **Delete project**.
- Open **Trash** and choose **Restore** to return a folder to the library. You can choose a different name if the original name is taken. Trash lives in `.karaoke-trash` under the output folder and continues to use disk space.

KaraokeMaker recognizes older ` - Edited`, ` - Retimed` and ` - Corrected` copies when their source folder exists. Numbered takes remain separate. Keep `.karaoke-version.json` with its project folder. Projects imported from outside the output folder can be duplicated into the library for management.

### Editor 2.0

- Select a line in the lyrics panel or click a word on the timeline. Drag the middle of a block to move it, or drag an edge to resize it. Moving a line moves its words with it. For precise changes, enter the start and end in seconds and click **Apply timing**. **Adjust neighbors** allows adjacent intervals to shrink.
- Scroll over the timeline to zoom around the pointer. Hold **Shift** while scrolling to pan. **Reset** restores the 12-second view.
- Use **Prev** and **Next** to step through lines. Set playback speed from 0.5× to 2× and click **Preview selection** to audition the timing fields before applying them. Enable **Loop preview** to repeat. **Space** pauses playback or resumes normal playback at the selected speed. Preview speed does not affect the exported song.
- **Ctrl+Z** undoes an edit and **Ctrl+Y** redoes it. **Ctrl+S** saves a separate edited project and clears the edit history.

#### Review and realign a fragment

**Sync checks** shows the percentage of words that pass the editor's checks. The score is a heuristic. A word can pass even if the singer performed a different lyric at that time. The editor flags overlaps, invalid intervals, words outside their line, durations below 65 ms or above 2.5 seconds, and unusually quiet or late vocals. **Timing only** means the editor has no vocal waveform to compare yet.

1. Click **Next issue** to zoom to a flagged word and see the reason. Pink timeline blocks and `!` markers in the lyrics and word list identify items to review. Listen before changing a sustained note or quiet syllable.
2. Select a line or word. To select a range, click its first word on the timeline and **Shift+click** its last word, including across lines. Use **Preview selection** to listen.
3. Click **Force align line**, **Force align word** or **Force align range**. The editor runs Wav2Vec2 in the background on the isolated vocals. It uses up to 350 ms of free space on either side, respects neighboring words and applies saved instrumental timing maps. Leave the selection and timings unchanged until processing finishes.
4. Preview the result. **Ctrl+Z** undoes the entire alignment. Applied changes participate in draft recovery and **Save copy**.

Fragment alignment supports English and Russian vocals and clips up to 60 seconds. If a short word gives poor results, include nearby words. Without `vocals.wav`, use **Player → Recalculate timings** with the original recording first.

#### Vocal snapping and tap sync

- Enable **Snap to vocals** after the vocal waveform loads. Drag the beginning or end of a word to snap to an attack or release within 120 ms. Hold **Alt** while dragging for free movement. Snapping uses local changes in vocal intensity, so connected syllables may have no clear boundary. Projects without an isolated `vocals.wav` still support manual timing. When a project has an alignment map, the editor maps the vocal waveform to the backing track.
- Select a line and click **Tap sync**. Playback starts up to two seconds before the line. Press **Space** or click **Mark** at the start of each highlighted word, then once at the end of the last word. Use a slower preview speed for fast passages. **Esc** cancels the unfinished line. A completed line is one undoable edit and respects **Adjust neighbors**.

#### Draft recovery

The editor automatically writes applied edits to `.karaoke.words.json.draft` beside the transcript within about one second. On reopening the project after an interruption, choose whether to restore or discard the draft. The editor checks the source transcript before replaying edits. An incompatible draft is preserved and autosave is disabled for that project. Saving a copy, explicitly discarding edits, or undoing all changes removes the current compatible draft. Unapplied field values and unfinished tap sequences are excluded.

- **New Project** accepts a local recording or YouTube link in **Original song**. Choose **Auto transcription**, **Text file** or **Paste lyrics**. A matching local `.txt` file is suggested automatically. Set a project name if desired.
- Keep **Remove vocals automatically** or select **Use external instrumental** for a separate file or YouTube link. To reuse existing timings, select a project folder or `karaoke.words.json` as the original. Click **Create karaoke**. Stay on the page with **Open in editor when ready** checked to open the result automatically.
- **Settings** saves the processing models, language, device, alignment, output folder and optional LLM settings. Running jobs keep their original settings.
- **Export MP4** in the editor saves applied changes to a copy and opens **Export** with that project selected. Choose the background, audio, lyrics style and encoding. Use **Preview 12 s** to check the render before exporting ASS or MP4. **Cancel** requests cancellation of a video render.

- **Player** opens inside the Qt window. Select a library project or open a separate transcript, then press **Space** to play or pause. Switching pages pauses playback. **Edit timings** opens the current line in the editor. **Recalculate timings** uses the original vocals or prompts for a reference recording.

## Create and play a project in the classic interface

1. In **Settings**, set **Transcription language** to the language of the song. English (`en`) is the default. For Russian songs, enter `ru`, or use `auto` for language detection. With the English default, predominantly Cyrillic lyrics automatically enable detection. Click **Save settings**.
2. If you have the lyrics, save them as a UTF-8 text file beside the audio with the same base name, such as `song.mp3` and `song.txt`. Put each line on a separate line.
3. In **Generate**, drop the audio file onto the window or click **Choose file**. Supported formats include MP3, WAV, FLAC, M4A, AAC and OGG.
4. Choose a Demucs model and click **Create karaoke**. The first run may download model weights.
5. In **Player**, click **Play** to follow the highlighted words and preview the next line. To reopen a project, click **Open project** and select `karaoke.words.json`.

When a matching lyrics file contains text, the app preserves the words in order and skips blank lines. Without a lyrics file, Whisper transcribes the vocals first. Optional LLM cleanup runs before alignment.

## Lyrics alignment

Select **Settings > Lyrics alignment** and click **Save settings**. The choice applies to new songs and recalculation.

- **Automatic** uses Wav2Vec2 CTC for Russian and English. With automatic language detection, predominantly Russian lyrics can go straight to alignment. For other scripts, Whisper can identify the language first.
- **Forced Alignment** also treats Latin ASCII lyrics as English when the language is set to auto. Set the song language explicitly for other languages.
- **Whisper** uses the original transcript matching algorithm without loading a CTC model.

The first alignment may download model weights. Russian uses jonatasgrosman/wav2vec2-large-xlsr-53-russian and English uses TorchAudio WAV2VEC2_ASR_BASE_960H. Unsupported languages and model failures fall back to Whisper. Check the generation log or the alignment_method field in karaoke.words.json for the method used.

## Edit timings manually

Open a project in **Player** and click **Edit timings**. Playback stops and the editor selects the current line. The editor uses the PCM WAV backing track generated by KaraokeMaker.

- Select a line on the left. On the right, choose **Whole line** or a single word.
- Enter **Start** and **End** in seconds or **mm:ss.sss**, then press **Enter** or **Apply**. The shift buttons move both boundaries by 50 or 250 milliseconds. Resizing a line scales the word intervals inside it.
- **Shorten overlapping neighbors** allows a change to trim adjacent words or resize adjacent lines. Clear it to reject overlaps. An edit cannot remove an entire neighboring interval.
- **Preview** plays from one second before the selection through 750 ms after it. Use **Undo** or **Ctrl+Z** to reverse edits.
- **Save as new project** writes the updated JSON and LRC to an **- Edited** folder and opens the copy. **Cancel** leaves the source untouched. Automatic recalculation replaces manual timing decisions in a separate project.

## Recalculate an existing project

1. In **Player**, open the project's **karaoke.words.json** and click **Recalculate timings**.
2. The app reuses the saved vocals or a linked original recording. If an older project has neither, choose the original song with vocals, an isolated vocals.wav, or the original recording's audio.wav under downloads/youtube. Use the same performance that supplied the original timings.
3. The app applies saved instrumental timing maps to the new vocal timings. It saves a separate **- Retimed** project in the configured output folder and loads it if the original project is still selected.

New external instrumental projects retain the isolated vocal track for recalculation. This uses additional disk space and avoids another download or separation pass. Recalculating timings preserves the lyrics and backing track. It does not repair an incorrect instrumental timing map.

## Export an MP4 with highlighted lyrics

1. Open a saved project in **Player** or use **Video Export > Open project** to select its `transcript/karaoke.words.json`. To include manual corrections, select the saved **- Edited** copy.
2. Choose a background. **Original YouTube** uses the original song's video ID when available. Paste the video URL if the project does not store it. **Instrumental YouTube** uses the backing track's video. **Custom YouTube**, **Local video**, **Image**, **Gradient**, **Solid color** and **Visualizer** are also available. Use clips you have permission to download and use.
3. Keep **Sync video using saved timing map** enabled for the original performance when rendering an alternative backing track. This option approximates the project's DTW path with a continuous speed curve. Disable it for a clip already synchronized to the instrumental. Projects without a map use the clip's original timeline. Short clips hold the last frame.
4. The video soundtrack is discarded. The player instrumental supplies the audio by default. **Audio track > Browse** selects an alternative recording with the same timing. **Reset** restores the project instrumental.
5. Choose the font, colors, background darkness, lyric position and overlays. **Progressive** fills words as they are sung, **Word** colors the current word, **Line** highlights the current line and **Classic** alternates the rows when the next line is enabled. Countdown also marks long instrumental breaks.
6. Click **Preview 12 s** for a 720p preview near the first line. **Export ASS** saves a standalone timed subtitle file. **Export MP4** renders the lyrics into an H.264/AAC video. The **Auto** encoder tries NVIDIA NVENC and falls back to CPU encoding.

Open the project's `export` folder for `karaoke.mp4`, `karaoke.ass` and `karaoke.json` (render settings). Existing exports are preserved with numbered filenames. Preview files are stored separately in the same folder.

Video export requires FFmpeg with libass, libx264 and AAC, plus FFprobe on PATH. YouTube downloads use the CPU runtime and cache a silent video up to 1080p in `downloads/youtube/<video_id>/video.mp4` beside `video.json`. Video files are downloaded only for preview or MP4 export. When a video is unavailable, choose a local file.

## YouTube Karaoke

Use **New Project** in Qt or **YouTube Karaoke** in the classic app with local files or YouTube links. Use recordings you have permission to download and use.

1. Paste the original video URL into the song field or click **Browse** to choose a song. The vocals provide the word timings.
2. Choose a backing track source.
   - **Remove vocals automatically** (default) uses Demucs to isolate the instrumental from the original recording. The vocals and instrumental share the original timeline.
   - **Use external instrumental** reveals the **Instrumental** field. Paste a second URL or choose a local backing track. This recording supplies the audio for playback and export.
3. Choose a UTF-8 `.txt` file with one lyric line per row. In Qt you can also paste lyrics or use automatic transcription.
4. Leave **Song language** on **Auto detect** or choose a language code. This selection applies only to this job.
5. For an external instrumental, keep **Automatic synchronization** enabled to match the two performances. Disable it only when the backing track already shares the original timeline.
6. Click **Create karaoke**. The percentage shows processing stages. Choose **Open in editor when ready** in Qt or **Open player after generation** in the classic app.

For `Song.txt`, automatic removal creates a `Song` project and an external track creates `Song - Instrumental`. Both modes retain the original YouTube video ID for export when a link is used.

### YouTube audio cache

Both interfaces reuse recordings in `downloads/youtube/<video_id>/` beside the application. Each folder contains the downloaded audio in its original format, a converted `audio.wav` and `metadata.json` with SHA-256 checksums. Different YouTube links to the same video share one entry. Local files bypass the cache.

Once converted, recordings remain available even if a later generation step fails. A missing or damaged WAV is rebuilt from the cached source when possible. To reclaim space or force a fresh download, close the app and delete the corresponding video folder. The cache has no automatic size limit. Completed projects keep independent audio copies.

## Use an external instrumental

In the classic **Generate** tab, enable **External instrumental**. Click **Choose reference** and select a project's
`transcript/karaoke.words.json` or the original song with vocals. Keep the existing project's
backing track in place. If you choose a song, the app generates temporary reference timings
using the standard settings, including optional LLM cleanup when no lyrics file is present.

Paste a single YouTube video URL into **Instrumental file or YouTube URL**, or use **Browse**
to select an audio file. Use recordings you have permission to download and use. Click
**Create karaoke**. The app converts the backing track with FFmpeg and aligns its pitch patterns
to the reference with chroma features and dynamic time warping. It saves a separate
`<reference> - Instrumental` project with a playable WAV, timed lyrics, LRC and alignment data.

Check the timing by ear, especially when sections repeat or the arrangement changes. The first
run can take longer while the CPU environment compiles audio routines. Both tracks must be
between 3 seconds and 10 minutes long. There is also a limit of 16 million frame pairs.

Existing installations can add the dependencies from PowerShell in the project root.

```powershell
.\runtimes\cpu\Scripts\python.exe -m pip install -r requirements_instrumental.txt
```

Keep FFmpeg on PATH. YouTube downloads use yt-dlp and can require a JavaScript runtime
such as Node.js. If the video is unavailable, choose a local file instead.

## Output files

Each project uses the audio filename without its extension as the folder name. Repeated names get a numeric suffix such as `song (2)`. Only completed projects are published. Move the entire project folder to keep audio and lyrics together.

```text
<output folder>/<song>/
  README.txt
  <original audio file>
  stems/<model>/<song>/
    vocals.wav
    no_vocals.wav
  transcript/
    vocals.json
    karaoke.raw.json
    karaoke.cleaned.json
    karaoke.aligned.json
    karaoke.lrc
    karaoke.words.json
```

## Settings

The project configuration in `config.json` uses automatic language detection, the `small` Whisper model, `htdemucs`, automatic device selection and `float16` compute precision. The CPU path falls back to `int8` when needed. Try `medium` for more accurate transcription if you can afford longer processing times.

### Optional LLM cleanup

The app can use a local or remote OpenAI-compatible server with a `/chat/completions` endpoint. Disable **Enable LLM cleanup** in Settings to keep transcription local without an LLM. The following example shows the relevant configuration fields for a local server.

```json
{
  "llm": {
    "enabled": true,
    "base_url": "http://localhost:1234/v1",
    "api_key": "lm-studio",
    "model": "qwen2.5-7b-instruct-1m"
  }
}
```

### Demucs weights

If the automatic download fails, download [the htdemucs checkpoint](https://dl.fbaipublicfiles.com/demucs/hybrid_transformer/955717e8-8726e21a.th) and save it at `%USERPROFILE%\.cache\torch\hub\checkpoints\955717e8-8726e21a.th`. Demucs can reuse this local copy.

## Project structure

The package lives in `src/karaoke_app`. The entry point is `__main__.py`, and `app.py` connects the following components.

- `presentation/ui/` contains Tkinter tabs, event bindings and controllers.
- `presentation/qt/` contains the PySide6 library, editor and workflow pages.
- `application/services/` runs generation in a worker thread, manages playback state and saves settings.
- `infrastructure/media/` runs Demucs, faster-whisper and the pygame player.
- `infrastructure/llm/` handles transcript cleanup requests.
- `core/` contains configuration and shared helpers.

Keep processing and file operations outside the UI. Add new application behavior to the services and expose it through the controllers.

## Building an executable

After installation, run `.\build_exe.bat` and open `KaraokeMaker.exe` in the project root. Close the app before rebuilding. The executable includes the desktop UI and the transcription script. Keep it alongside `config.json` and the `runtimes` folder. Generation still requires a CPU or CUDA environment and FFmpeg.
