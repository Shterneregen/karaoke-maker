# Development and builds

[← All guides](../README.md#documentation)

## Project structure

Read the [shared contributor and coding assistant instructions](../AGENTS.md) before
making changes. If your tool does not load `AGENTS.md` automatically, include it
in the task context. See the [roadmap](ROADMAP.md) for current and planned work.

The package lives in `src/karaoke_app`. The entry point is `__main__.py`, which selects PySide6 with `--qt` and otherwise launches the classic app through `app.py`.

- `presentation/ui/` contains Tkinter tabs, event bindings and controllers.
- `presentation/qt/` contains the PySide6 library, editor and workflow pages.
- `application/services/` runs generation in a worker thread, manages playback state and saves settings.
- `infrastructure/media/` runs Demucs, faster-whisper and the pygame player.
- `infrastructure/llm/` handles transcript cleanup requests.
- `core/` contains configuration and shared helpers.

Keep processing and file operations outside the UI. Add new application behavior to the services and expose it through the controllers.

## Run from source

After [installation](SETUP.md), run these commands from the repository root in PowerShell.

```powershell
.\runtimes\app_env\Scripts\python.exe src\karaoke_app\__main__.py --qt
```

For a package launch, set `$env:PYTHONPATH = "src"` and use the same interpreter with `-m karaoke_app --qt`. Omit `--qt` for the classic interface. See [verification](../AGENTS.md#verification) for the test command.

## Building an executable

After installation, run `.\build_exe.bat` and open `KaraokeMaker.exe` in the project root. Use `.\KaraokeMaker.exe --qt` for PySide6. Close the app before rebuilding. The executable includes the desktop UI and the transcription script. Keep it alongside `config.json` and the `runtimes` folder. Generation still requires a CPU or CUDA environment and FFmpeg.
