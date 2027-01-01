# KaraokeMaker for Windows

Turn a local recording or YouTube video into karaoke with synchronized, word-by-word highlighting. Remove vocals automatically or use your own instrumental. Sing along on a second screen, export a finished MP4, or save timed lyrics as LRC, JSON or ASS.

## Quick start

Open [Settings](docs/SETUP.md#installation-mode-and-build-version) to configure processing, check components, manage models and review disk usage. Use [Settings → Network](docs/SETUP.md#network-and-proxy) to test and save independent HTTP or SOCKS5 proxies for YouTube, models, component installation and tool updates.

[Download Center](docs/CREATING.md#download-center) checks JavaScript compatibility and offers to install Deno when needed. If YouTube requests verification, use **Check network** or [drop local files onto a recording](docs/CREATING.md#attach-files-to-a-youtube-recording) while requests are paused. Open [Settings → Components → YouTube](docs/SETUP.md#youtube-tools) to update Deno or yt-dlp and review errors.

**Thin Portable preview** — Extract [KaraokeMaker-Portable.zip](docs/SETUP.md#thin-portable-preview) to a writable folder on Windows 11 x64 and run `KaraokeMaker.exe`. Create a project to install the portable CPU runtime on demand. For GPU acceleration, install **NVIDIA CUDA 12.8** from **Settings → Components**. Use [Components](docs/SETUP.md#components) to resume downloads, check disk usage, repair or remove components. No system Python, Git or FFmpeg setup is required.

For [offline model storage](docs/SETUP.md#portable-models), open **Settings → Models**. Prepare the required weights before going offline and enable **Use only portable models for local processing**.

**Full installation** — On Windows 11, install Git, Python 3.10 and FFmpeg. Make sure `ffmpeg` and `ffprobe` are on PATH. Open PowerShell in the project root and run the installer once.

```powershell
.\install.bat
.\run_app.bat
```

Both `.\run_app.bat` and a newly built `.\KaraokeMaker.exe` open PySide6. The desktop app supports CPU processing and optional NVIDIA CUDA acceleration.

## Make your first karaoke track

1. Open **New Project** and choose a recording with vocals or paste a YouTube link.
2. Keep **Remove vocals automatically**. Paste lyrics, choose a UTF-8 text file or use **Auto transcription**.
3. Click **Create karaoke**. The first run may download model weights. To stop a job, use [Cancel](docs/CREATING.md#cancel-a-job).
4. In **Editor**, [check for missing or repeated words](docs/EDITOR.md#review-missing-and-repeated-words) and [compare new timings for flagged regions](docs/EDITOR.md#realign-flagged-regions). Click **Save copy** to keep the original version.
5. Open **Player** to sing along, or customize the video in **Design** and choose **Export → Preview 12 s** before exporting an MP4.

## Documentation

| Guide | What you can do |
| --- | --- |
| [Installation and settings](docs/SETUP.md) | Run [system diagnostics](docs/SETUP.md#system-diagnostics), [manage cached media and models](docs/SETUP.md#local-storage) and review diagnostic logs. |
| [Media Library and Download Center](docs/CREATING.md#media-library) | Import local audio, video and subtitles without a URL, browse offline, download tracks and recover public details via oEmbed. |
| [Create a project](docs/CREATING.md) | Use local audio or YouTube, [match a backing track in another key](docs/CREATING.md#external-instrumentals) and [choose an alignment language](docs/CREATING.md#lyrics-alignment). |
| [Projects and versions](docs/PROJECTS.md) | Manage versions, [compare lyrics and timings](docs/EDITOR.md#compare-versions), [measure timing errors](docs/EDITOR.md#measure-word-timing-errors) and learn about [the schema v2 project format](docs/PROJECTS.md#transcript-format). |
| [Editor 3.0](docs/EDITOR.md) | [Show beats and tempo](docs/EDITOR.md#beat-guides), [inspect model confidence](docs/EDITOR.md#model-confidence), [align syllables to vocals](docs/EDITOR.md#align-syllables-to-vocals), [edit syllables](docs/EDITOR.md#time-syllables), [find and replace lyrics](docs/EDITOR.md#find-and-replace), [mark sections](docs/EDITOR.md#section-markers), [copy a chorus](docs/EDITOR.md#copy-a-timed-fragment) and [shift a range](docs/EDITOR.md#move-a-word-range). |
| [Player and mixer](docs/PLAYER.md) | Mix vocals and backing, send lyrics to another display and [test display reconnection](docs/PLAYER.md#verify-two-physical-displays). |
| [Design and export](docs/DESIGN_AND_EXPORT.md) | Choose [lyrics layout and highlighting](docs/DESIGN_AND_EXPORT.md#lyrics-layout-and-highlighting), save templates, [check the rendered preview](docs/DESIGN_AND_EXPORT.md#preview-and-rendered-video) and export MP4 or ASS. |
| [PySide6 controls](docs/UI_PARITY.md) | Find controls for generation, playback, editing and export. |
| [Development and builds](docs/DEVELOPMENT.md) | Run [synchronization regressions](docs/DEVELOPMENT.md#synchronization-regressions), build `KaraokeMaker.exe` and check [Windows CI](docs/DEVELOPMENT.md#windows-ci). |
| [Contributor guide](AGENTS.md) | Review shared rules for contributors and coding assistants. |
| [Roadmap](docs/ROADMAP.md) | Check completed features and planned milestones. |
