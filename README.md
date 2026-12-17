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

## Create and play a project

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

## Recalculate an existing project

1. In **Player**, open the project's **karaoke.words.json** and click **Recalculate timings**.
2. The app reuses the saved vocals or a linked original recording. If an older project has neither, choose the original song with vocals, an isolated vocals.wav, or the original recording's audio.wav under downloads/youtube. Use the same performance that supplied the original timings.
3. The app applies saved instrumental timing maps to the new vocal timings. It saves a separate **- Retimed** project in the configured output folder and loads it if the original project is still selected.

New external instrumental projects retain the isolated vocal track for recalculation. This uses additional disk space and avoids another download or separation pass. Recalculating timings preserves the lyrics and backing track. It does not repair an incorrect instrumental timing map.

## YouTube Karaoke

Use **YouTube Karaoke** to combine two recordings with a separate lyrics file. Either recording can be a local file or a single YouTube video. Use recordings you have permission to download and use.

1. In **Original song with vocals**, paste the original video URL or click **Browse** to choose a song. The vocals provide the word timings.
2. In **Instrumental version**, paste a second URL or choose a backing track. This is the audio the player will use.
3. Choose a UTF-8 `.txt` file with one lyric line per row. When you browse for a local song, the app suggests a matching text file if available. Check the selection before starting.
4. Leave **Song language** on **Auto detect** or choose a language code. This selection applies only to this job.
5. Keep **Automatic synchronization** enabled to match the two performances. Disable it only when the backing track already shares the original timeline. In that case the app keeps the original word timestamps.
6. Click **Create karaoke**. The percentage shows processing stages. **Open player after generation** loads the new project and switches to **Player** without starting playback. When disabled, click **Open in player** later.

The app uses the lyrics filename to name the output folder, for example `Song - Instrumental`. Temporary reference files are removed after the job. See the installation instructions below for CPU dependencies, FFmpeg and YouTube support.

### YouTube audio cache

Both generation tabs reuse recordings in `downloads/youtube/<video_id>/` beside the application. Each folder contains the downloaded audio in its original format, a converted `audio.wav` and `metadata.json` with SHA-256 checksums. Different YouTube links to the same video share one entry. Local files bypass the cache.

Once converted, recordings remain available even if a later generation step fails. A missing or damaged WAV is rebuilt from the cached source when possible. To reclaim space or force a fresh download, close the app and delete the corresponding video folder. The cache has no automatic size limit. Completed projects keep independent audio copies.

## Use an external instrumental

In **Generate**, enable **External instrumental**. Click **Choose reference** and select a project's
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
- `application/services/` runs generation in a worker thread, manages playback state and saves settings.
- `infrastructure/media/` runs Demucs, faster-whisper and the pygame player.
- `infrastructure/llm/` handles transcript cleanup requests.
- `core/` contains configuration and shared helpers.

Keep processing and file operations outside the UI. Add new application behavior to the services and expose it through the controllers.

## Building an executable

After installation, run `.\build_exe.bat` and open `KaraokeMaker.exe` in the project root. Close the app before rebuilding. The executable includes the desktop UI and the transcription script. Keep it alongside `config.json` and the `runtimes` folder. Generation still requires a CPU or CUDA environment and FFmpeg.
