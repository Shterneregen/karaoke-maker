# Installation and settings

[← All guides](../README.md#documentation)

## Install and launch

Install Git, Python 3.10 and FFmpeg. Make sure FFmpeg is on PATH. From the project root in PowerShell, check the prerequisites and run the installer.

```powershell
git --version
py -3.10 --version
ffmpeg -version
.\install.bat
```

The installer creates separate environments for the desktop app and CPU processing. It also sets up a CUDA environment when it detects NVIDIA tools. CUDA can substantially reduce processing time.

## Choose an interface

| Interface | PowerShell command |
| --- | --- |
| PySide6 (default) | `.\run_app.bat` or `.\KaraokeMaker.exe` |
| Classic Tkinter | `.\run_app.bat --classic` or `.\KaraokeMaker.exe --classic` |

The existing `.\run_qt.bat` launcher and `--qt` option still select PySide6. [Rebuild the executable](DEVELOPMENT.md#building-an-executable) after updating the source. Older builds retain their original default interface.

For an existing installation, update the desktop dependencies from the project root.

```powershell
.\runtimes\app_env\Scripts\python.exe -m pip install -r requirements_app.txt
```

## Processing settings

The project configuration in `config.json` uses automatic language detection, the `small` Whisper model, `htdemucs`, automatic device selection and `float16` compute precision. The CPU path falls back to `int8` when needed. Try `medium` for more accurate transcription if you can afford longer processing times. Changes apply to new jobs. Running jobs keep their original settings. See [lyrics alignment](CREATING.md#lyrics-alignment) for timing options.

## Optional LLM cleanup

The app can use a local or remote OpenAI-compatible server with a `/chat/completions` endpoint. Cleanup applies only to automatic transcriptions. Leave it disabled to avoid sending transcript text to a server. The following example shows the relevant configuration fields for a local server.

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

## Troubleshooting

If an import fails, check which environment is missing the dependency. The app uses `requirements_app.txt` and the audio tools use `requirements_ml.txt`.

Existing installations can add the external instrumental dependencies from PowerShell in the project root.

```powershell
.\runtimes\cpu\Scripts\python.exe -m pip install -r requirements_instrumental.txt
```

Keep FFmpeg on PATH. YouTube downloads use yt-dlp and can require a JavaScript runtime
such as Node.js. If the video is unavailable, choose a local file instead.

### Demucs weights

If the automatic download fails, download [the htdemucs checkpoint](https://dl.fbaipublicfiles.com/demucs/hybrid_transformer/955717e8-8726e21a.th) and save it at `%USERPROFILE%\.cache\torch\hub\checkpoints\955717e8-8726e21a.th`. Demucs can reuse this local copy.
