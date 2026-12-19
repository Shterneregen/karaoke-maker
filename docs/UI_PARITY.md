# PySide6 controls

[← All guides](../README.md#documentation)

KaraokeMaker now uses PySide6 for all desktop workflows. Start `.\run_app.bat` or the rebuilt `.\KaraokeMaker.exe` without interface arguments. See the [schema v2 project format](PROJECTS.md#transcript-format) for input requirements.

| Workflow | Controls | Verification |
| --- | --- | --- |
| Generate from a local recording | **New Project → Original song**. Browse or drop a file. A matching text file selects **Text file**. Choose **Auto transcription** to ignore it. Demucs is under **Advanced settings**. | Reviewed file handling and tested local generation, sidecar selection and model forwarding. |
| YouTube Karaoke | **New Project** accepts local recordings and YouTube URLs in either recording field. Choose vocal removal or an external instrumental. | Tested URL validation, progress, both backing modes and cached recording workflows. |
| Reuse a timed project | Drop a project folder or select its transcript in **Original song**. Choose the backing and automatic synchronization. | Tested project references, missing backing and worker errors. |
| Open the generated song in Player | Choose **Open when ready → Player** before starting, or **Open in player** afterward. The default destination is **Editor**. | Tested both destinations and leaving automatic opening off. A job finishing on another page keeps the current page open. |
| Play, pause, stop and follow lyrics | **Player** combines play and pause. Select **Current + Next** in Design for a fixed active row. | Tested project selection, playback state, highlighting and timing recalculation. |
| Adjust a line or word | **Editor → Shift** provides ±50 and ±250 ms and accepts start and end times in minutes and seconds. Use **Adjust neighbors**, **Preview selection**, **Undo** and **Save copy**. | Tested exact shifts, typed times, undo, draft recovery and reopening saved JSON and LRC. |
| Video Export | **Export** offers the eight background sources, audio override, timing map, styling, encoding, preview, ASS, MP4 and cancellation. The classic highlight preset corresponds to **Alternating** with **Progressive** highlighting. | Compared controls and tested presets, cancellation and FFmpeg rendering. |
| Settings | **Settings** covers language, Whisper and Demucs models, device, compute type, lyrics alignment, output folder and optional LLM settings. | Compared the shared settings inputs and tested persistence and job snapshots. |

## Changes to remember

- Use **Apply timing** before moving to another selection. The editor previews pending field values.
- **Show technical details** displays the generation log. Persistent diagnostic logs remain on the roadmap.

See [startup tests](../tests/test_startup.py), [Qt workflows](../tests/test_qt_workflows.py), [editor tests](../tests/test_qt_editor.py) and the [verification commands](../AGENTS.md#verification).
