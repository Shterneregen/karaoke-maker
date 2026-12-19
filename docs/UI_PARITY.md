# Classic and PySide6 workflow comparison

[← All guides](../README.md#documentation)

PySide6 is the default desktop interface. The classic interface remains available with `--classic`. Both use the same project files, settings and processing environments. This review covers the user workflows needed to switch the default. Migration testing before retiring Tkinter remains a [separate milestone](ROADMAP.md).

## Where to find classic features

| Classic workflow | PySide6 equivalent | Verification |
| --- | --- | --- |
| Generate from a local recording | **New Project → Original song**. Browse or drop a file. A matching text file selects **Text file**. Choose **Auto transcription** to ignore it. Demucs is under **Advanced settings**. | Reviewed file handling and tested local generation, sidecar selection and model forwarding. |
| YouTube Karaoke | **New Project** accepts local recordings and YouTube URLs in either recording field. Choose vocal removal or an external instrumental. | Tested URL validation, progress, both backing modes and cached recording workflows. |
| Reuse a timed project | Drop a project folder or select its transcript in **Original song**. Choose the backing and automatic synchronization. | Tested project references, missing backing and worker errors. |
| Open the generated song in Player | Choose **Open when ready → Player** before starting, or **Open in player** afterward. The default destination is **Editor**. | Tested both destinations and leaving automatic opening off. A job finishing on another page keeps the current page open. |
| Play, pause, stop and follow lyrics | **Player** combines play and pause. Select **Current + Next** in Design for a fixed active row. | Tested project selection, playback state, highlighting and timing recalculation. |
| Adjust a line or word | **Editor → Shift** provides ±50 and ±250 ms and accepts start and end times in minutes and seconds. Use **Adjust neighbors**, **Preview selection**, **Undo** and **Save copy**. | Tested exact shifts, typed times, undo, draft recovery and reopening saved JSON and LRC. |
| Video Export | **Export** offers the eight background sources, audio override, timing map, styling, encoding, preview, ASS, MP4 and cancellation. The classic highlight preset corresponds to **Alternating** with **Progressive** highlighting. | Compared controls and tested presets, cancellation and FFmpeg rendering. |
| Settings | **Settings** covers language, Whisper and Demucs models, device, compute type, lyrics alignment, output folder and optional LLM settings. | Compared the shared settings inputs and tested persistence and job snapshots. |

## Differences and limits

- The Qt editor previews pending field values. Use **Apply timing** before moving to another selection. The classic dialog can apply pending values when switching selections.
- **Show technical details** displays the generation log in Qt. Classic also writes a session log under `logs`. Persistent diagnostic logs for Qt remain on the roadmap.
- The launch check on Windows opened and closed the default and classic interfaces from both `run_app.bat` and the built EXE. It also checked `run_qt.bat` and `KaraokeMaker.exe --qt`. The automated workflow tests run from source with temporary projects. Network and expensive model calls are simulated. The launch check does not cover a clean installation, physical display changes or a full generation job inside the EXE.

See [startup tests](../tests/test_startup.py), [Qt workflows](../tests/test_qt_workflows.py), [editor tests](../tests/test_qt_editor.py) and the [verification commands](../AGENTS.md#verification).
