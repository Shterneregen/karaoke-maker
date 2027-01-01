# KaraokeMaker roadmap

This checklist covers the Windows desktop app, including [syllable editing](EDITOR.md#time-syllables).
Checked items are implemented. Open items are proposed work in priority order.
Version labels describe planning milestones, not published releases.
See the [README](../README.md) for setup and usage.

## Current capabilities

### Projects and generation

- [x] Create projects from local recordings and YouTube links, with a local download cache.
- [x] Separate vocals with Demucs or synchronize an external instrumental.
- [x] Use supplied lyrics from a text file or clipboard, or transcribe with Whisper.
- [x] Align lyrics to vocals and recalculate timings for existing projects.
- [x] Support CPU and CUDA processing environments.
- [x] Share the active project across Editor, Design, Player and Export in PySide6.
- [x] Search, import, rename, duplicate and group project versions. Restore deleted projects from Trash.

### Editor 3.0 — first phase

- [x] Display vocal and backing waveforms when both tracks are available.
- [x] Move and resize lines and words, zoom the timeline and loop selections at variable speeds.
- [x] Snap word boundaries to vocals and tap along to mark word starts.
- [x] Flag timing issues and rerun Forced Alignment on a word, line or selected range.
- [x] Edit lines and words, insert and delete words, and redistribute affected timings.
- [x] Split and merge lines while preserving valid word boundaries and pauses.
- [x] Undo and redo edits, recover autosaved drafts and save a new version with JSON and LRC.

### Design, playback and export

- [x] Preview styles live and save custom templates.
- [x] Alternate fixed lyric rows with fades and progressive word fills in Editor, Player, Design and video exports.
- [x] Use generated backgrounds, images, local videos or cached YouTube clips.
- [x] Show full-screen karaoke on a selected display and keep controls on the main screen.
- [x] Mix vocals and backing independently during playback with separate 16-bit PCM WAV tracks.
- [x] Render a 12-second preview, export ASS subtitles and create MP4 videos up to 1080p.

## v0.8 · Complete Editor 3.0

### 1. Move a selected range

- [x] Reuse Shift+click range selection for dragging and precise time offsets across lines.
- [x] Preserve word durations and internal pauses. Prevent overlaps and moves outside the recording.
- [x] Update line boundaries, preview and sync checks after each move.
- [x] Verify a move is one undo step and survives draft recovery, save and reopen.

### 2. Reuse and review lyrics

- [x] Copy and paste timed fragments at the playhead for repeated choruses.
- [x] Add verse, chorus and instrumental markers with jump controls.
- [x] Add find and replace with a preview of affected lines.
- [x] Compare lyrics and timings between two project versions.

### 3. Add syllable timing

- [x] Store timed segments on every word in schema v2.
- [x] Suggest syllable boundaries and allow manual corrections with undo and draft recovery.
- [x] [Align syllable boundaries to vocals](EDITOR.md#align-syllables-to-vocals) for selected words, lines, ranges or the whole song.
- [x] Share segment-based progressive highlighting across Editor, Player, Design, ASS and MP4.

## v0.9 · Improve automatic synchronization

- [x] Build a [regression set](DEVELOPMENT.md#synchronization-regressions) covering quiet vocals, repeated lyrics, long notes and alternate arrangements.
- [x] [Measure word boundary errors](EDITOR.md#measure-word-timing-errors) against manually reviewed timings.
- [x] Show [model confidence](EDITOR.md#model-confidence) separately from the existing heuristic sync checks.
- [x] [Detect missing or repeated words](EDITOR.md#review-missing-and-repeated-words) and preview suggested fixes without overwriting supplied lyrics.
- [x] [Retry flagged regions in a batch](EDITOR.md#realign-flagged-regions) and compare alignment results before applying them.
- [x] Evaluate [beat detection](EDITOR.md#beat-guides), [additional languages](CREATING.md#lyrics-alignment) and [alignment across different arrangements](CREATING.md#external-instrumentals).

## Next milestone — v1.0 · Prepare a stable Windows release

- [x] [Verify feature parity with the classic UI](UI_PARITY.md) and make PySide6 the default in `run_app.bat` and the EXE.
- [x] Require [schema v2](PROJECTS.md#transcript-format) and verify draft recovery and explicit version links.
- [x] Retire Tkinter and ship only the PySide6 desktop interface.
- [x] [Cancel generation and timing recalculation](CREATING.md#cancel-a-job) and clean up interrupted jobs.
- [x] [Diagnose FFmpeg, processing environments, CUDA and model availability](SETUP.md#system-diagnostics) from Settings.
- [x] Add [cache and model storage controls, persistent UI preferences and diagnostic logs](SETUP.md#local-storage).
- [x] Verify full-screen placement on a virtual extended desktop and simulate display removal and reconnection.
- [ ] [Test full-screen output on two physical monitors](PLAYER.md#verify-two-physical-displays), including unplugging the selected display.
- [x] [Compare Design previews with rendered clips](DESIGN_AND_EXPORT.md#preview-and-rendered-video) for font sizing, fades and timing.
- [x] Automate tests, the Windows build and the packaged EXE smoke test in [GitHub Actions](DEVELOPMENT.md#windows-ci).
### Thin Portable · Stage 1 — Lightweight distribution

- [x] [Build a portable ZIP](DEVELOPMENT.md#thin-portable-build) with just the desktop EXE and a portable marker.
- [x] Keep default projects and settings beside the application and resolve local tools and runtime paths centrally.
- [x] Launch the desktop without a system Python, Git or FFmpeg on PATH.
- [x] Download pinned FFmpeg, FFprobe, yt-dlp and Deno releases on demand, with confirmation, progress, SHA-256 verification and cancellation.
- [x] Export ASS from PCM WAV projects without downloading media tools.
- [ ] Verify the portable archive, MP4 export and YouTube downloads on clean Windows 11 hardware.

### Thin Portable · Stage 2 — Component manager

- [x] Show component versions, download sizes and installation status in [Components](SETUP.md#components).
- [x] Install a standalone Python distribution locally without a system interpreter.
- [x] Assemble the CPU environment from pinned PyPI and PyTorch wheels, including prebuilt Demucs.
- [x] Offer missing processing components before generation and alignment, then resume the requested operation.
- [x] Add repair, removal, installed disk usage and resumable downloads.
- [x] Assemble and validate an optional CUDA environment from pinned GPU wheels.
- [x] Manage project-independent model downloads and support an [offline cache](SETUP.md#portable-models) inside the portable folder.

### Settings redesign and versioning

- [x] Use [VERSION](../VERSION) for Semantic Versioning, the Settings header, About, Windows file properties and named portable archives.
- [x] Group [Settings](SETUP.md#installation-mode-and-build-version) into tabs with shared save, discard, reset and unsaved change protection.
- [x] Consolidate component checks and installation controls in Components for both installation modes.
- [x] Combine model selection, filters, downloads, offline mode and cache locations in Models.
- [x] Show disk usage, YouTube cache management and cleanup of interrupted downloads in Storage.
- [x] Move LLM and diagnostic preferences to Advanced and build details and release links to About.
- [ ] Run downloads in the background with a shared progress indicator across pages.
- [ ] Validate release tags against VERSION and automate publication to GitHub Releases.

### Network & Proxy Support

- [x] Add [Settings → Network](SETUP.md#network-and-proxy) in both installation modes with HTTP, SOCKS5, DNS selection for SOCKS5 and a configurable timeout.
- [x] Keep optional proxy credentials in Windows Credential Manager and out of settings, command arguments and request logs.
- [x] Test unsaved connection settings against the proxy, YouTube and the thumbnail server without requesting a recording.
- [x] Show the connection mode in Download Center and use the selected route for yt-dlp, oEmbed, thumbnails and YouTube connectivity checks. Keep verification and rate-limit pauses in effect.
- [x] Add independent proxy profiles and connection tests for model downloads, component installation and tool updates. Save profiles together and reset them individually.
- [x] Route catalog downloads and first-use model preparation through managed storage while respecting offline mode.
- [x] Apply installation profiles to portable runtime packages and component repairs, and update profiles to GitHub release checks and yt-dlp and Deno updates. Preserve resumable downloads and verification.

### YouTube Reliability & Recovery

- [x] Check HTTPS connectivity to YouTube, thumbnail hosting and GitHub. Report response times, HTTP status and common network failures.
- [x] Show sanitized technical details for failed yt-dlp requests in Download Center and the request history.
- [x] Pause yt-dlp after bot verification or rate limiting. Show a countdown to manual retry and keep cached files accessible.
- [x] [Attach local audio, video and subtitles](CREATING.md#attach-files-to-a-youtube-recording) to YouTube recordings via drag and drop or file selection. Preserve original files and reject conflicting tracks.

### Media Library & Downloader

- [x] Import local audio, silent video and TXT or SRT subtitles as independent library recordings, with optional audio extraction.
- [x] Fall back to YouTube oEmbed for public details when full analysis fails. Keep existing cached details available.
- [x] Offer retry, browser, local import and component checks after YouTube errors. Report yt-dlp version and JavaScript runtime availability.
- [x] Add [YouTube tools](SETUP.md#youtube-tools) to Settings → Components in both modes. Check connectivity and stable releases, verify app-local yt-dlp updates and display the last request and error history.
- [x] Install and update managed Deno in both modes. Prefer it over system runtimes, verify JavaScript versions in diagnostics and warn in Download Center before online requests.
- [x] Distinguish bot verification, authentication, rate limits, JavaScript challenges and video restrictions in [Download Center](CREATING.md#download-center) and request history. Show matching recovery advice for analysis, downloads and subtitle previews.
- [x] Save YouTube titles, channels, duration and available thumbnails. Refresh metadata for older cache entries without downloading media again.
- [x] Add an offline [Media Library](CREATING.md#media-library) with grouped recordings, search, filters and selective file removal.
- [x] Add Download Center for single-link analysis, audio and silent video downloads, resolution limits and cancellation.
- [x] Reuse cached metadata offline, list saved tracks, refresh details on demand and import a local background video into an existing recording.
- [x] Download manual and automatic subtitles, preview the text and convert to SRT and TXT.
- [ ] Select library items directly from New Project, Design and Export.
- [ ] Queue background downloads with progress, cancellation and resume.
- [x] Preview cached TXT and SRT subtitles inside the library.
- [ ] Preview cached audio and video inside the library.

### Thin Portable · Stage 3 — Distribution

- [ ] Build, smoke-test and publish the portable ZIP through GitHub Actions.
- [ ] Package a Windows installer and add an update check.
- [ ] Verify the installer on a clean Windows machine.

## Later milestones

### v1.1 · Player

- [ ] Add playlists, a playback queue and automatic transitions.
- [ ] Adjust pitch and tempo independently.
- [ ] Add microphone monitoring, effects, EQ and performance recording.
- [ ] Support duet parts with separate lyric colors.

### v1.2 · Video design

- [ ] Add animated backgrounds, lyric transitions, intro and outro cards, logos and watermarks.
- [ ] Support vertical 9:16 layouts, 4K rendering and video thumbnails.
- [ ] Import and export custom templates.

### v1.3 · Batch processing

- [ ] Queue local files and YouTube links, match lyrics and apply a shared export template.
- [ ] Limit CPU and GPU concurrency, resume interrupted queues and report quality per song.

### v1.4 · Party mode

- [ ] Join a local session by QR code and search or queue songs from a phone.
- [ ] Manage singers, voting, remote playback controls and the next-singer display.

### v2.0 · Vocal training

- [ ] Extract the reference melody and track microphone pitch in real time.
- [ ] Visualize notes, score pitch and rhythm, and practice selected passages.
