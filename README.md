# KaraokeMaker for Windows

Create karaoke tracks from local audio on Windows 11. Demucs separates the vocals and backing track. faster-whisper supplies word timestamps for the built-in player. You can also export timed lyrics as LRC or JSON.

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

When a matching lyrics file contains text, the app uses those words in their original order and takes timing information from Whisper. Blank lines are skipped. Exact character matches with the transcript guide word timing. The app estimates timing between matches and checks the vocal track for silence after long breaks. Reopen the newly generated project to use updated timings. Without a lyrics file, the app uses the transcript and can optionally send it to an LLM for cleanup.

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

The project configuration in `config.json` uses English (`en`), the `small` Whisper model, `htdemucs`, automatic device selection and `float16` compute precision. The CPU path falls back to `int8` when needed. Try `medium` for more accurate transcription if you can afford longer processing times.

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
