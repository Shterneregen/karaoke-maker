# Installation and settings

[← All guides](../README.md#documentation)

## Installation mode and build version

Settings shows the semantic version and installation mode. A `portable.json` marker beside the EXE or in the source root selects Thin Portable. Keep the two installations in separate folders.

| Tab | What you can do |
| --- | --- |
| General | Choose the output folder, startup page, sidebar size and behavior after generation. |
| Processing | Set language, models, device, compute type and lyrics alignment. Model names are editable. |
| Network | [Configure and test per-service proxies](#network-and-proxy). |
| Components | Run [diagnostics](#system-diagnostics) and open logs. Thin Portable also provides installation, repair and removal. |
| Models | Filter models, prepare weights, choose a model for processing or switch to **Cached files and location**. |
| Storage | Review disk usage and remove local library copies, cached YouTube media or interrupted downloads. |
| Advanced | Configure optional LLM cleanup and diagnostic check logging. |
| About | View the release channel, open GitHub releases in your browser and expand **Technical information** for the Git revision and EXE build time. |

**Save changes** and **Discard** apply across General, Processing, Network and Advanced. On Network, **Reset to defaults** resets only the selected service. On the other three tabs it resets those three together. Leaving Settings with unsaved edits prompts you to save, discard or stay. Running jobs keep their settings. Storage and component operations take effect immediately after confirmation. The last selected tab is remembered on normal exit.

### Models in a full installation

Open **Settings > Models** to download, resume, verify, repair or remove individual models. The catalog shows files in the managed folder. Diagnostics checks the active storage location, which may still be the shared caches.

If you already selected a dedicated location under **Models > Cached files and location**, downloads use that folder. Otherwise the first confirmed, successful download activates `KaraokeMaker-models` in the application folder. Shared caches remain read-only. Matching files are copied when available. Other models may need downloading again. Use **Models > Cached files and location > Use shared caches** to switch back.

## Thin Portable preview

Extract the [portable build](DEVELOPMENT.md#thin-portable-build) to a writable folder on Windows 11 x64. Keep `portable.json` next to `KaraokeMaker.exe` and launch the EXE. The standard CI executable alone does not enable portable mode.

Copy existing schema v2 project folders into `projects` beside the executable or use **Open project**. You can play local WAV projects, edit lyrics and timings manually, and export ASS from PCM WAV sources without installing Git, Python or FFmpeg.

### Components

Open **Settings → Components** to see versions, download sizes and installation status. Choose **Install** next to a component or start the operation that needs it. Generation, timing recalculation, editor alignment, beat analysis and video rendering prompt for missing components and continue after successful setup.

- **CPU processing** installs Python 3.11.18, PyTorch CPU, Demucs, faster-whisper, Transformers, librosa and their dependencies in `runtimes/cpu`. The download is about 427 MiB. Allow 3 GiB of free space for setup, plus space for media tools and models.
- **NVIDIA CUDA 12.8** is optional. Choose **Install** in Settings > Components to download about 3.27 GiB. Allow 12 GiB free for setup. The installer checks for an NVIDIA GPU and driver before downloading, then tests GPU computation before activating the environment. It installs its own Python and CUDA libraries in `runtimes/cuda`. You do not need a separate CUDA Toolkit or CPU installation.

  Leave **Device** on **auto** to prefer CUDA when available. Keep CPU processing installed for fallback if you move the folder to a computer without a compatible GPU. Installing CUDA leaves the CPU environment intact.
- **FFmpeg and FFprobe** support rendering, thumbnails, waveforms and audio processing. Reopen an existing editor after installation to load waveforms.
- **yt-dlp and Deno** support YouTube recordings and video backgrounds.

**Installed size** shows the total file size of each component. **Saved download** shows how much data is available for a retry in \`.component-downloads\` beside the EXE. Both figures exclude shared model weights.

- **Resume** continues a cancelled or interrupted installation or repair, even after restarting the app. Completed files are verified again. If a server ignores range requests, that file starts over. A failed SHA-256 check discards the bad file. Retry to fetch it again.
- **Repair** builds a fresh copy in a temporary folder. The installed copy stays in place until the replacement passes verification. Allow space for both copies during repair.
- **Discard** clears saved downloads without changing an installed copy. Successful setup clears the component's saved downloads automatically.
- **Remove** deletes the selected component folder and its saved downloads after confirmation. Keep personal files outside the managed folders. Use **Install** to restore a removed component.

Finish active jobs before managing components. No system PATH changes are required. Use **Run diagnostics** to check the resulting environment.

Model weights are separate. The first run may download them into the shared caches on this computer. To choose another location, see [local storage](#local-storage). For a self-contained model cache, follow the steps below.

### Portable models

1. Open **Settings > Models**. You can prepare weights before installing a processing runtime or creating a project.
2. Select a model and choose **Download**. Repeat for the Demucs and Whisper models you use in Settings. For example, choose **Demucs / htdemucs** and **Whisper / small**. For automatic or forced alignment with supplied lyrics, add **Alignment / ru** for Russian or **Alignment / en** for English. German, Spanish, French and Italian are also available. With automatic language detection, prepare each language you expect to use.
3. Enable **Use only portable models for local processing**. The choice is saved in `ui_settings.json`. Future jobs and diagnostics use `models` beside the executable. Turning the option off restores the previous storage choice. Selecting another location in **Models > Cached files and location** also leaves offline mode.
4. Before disconnecting, install FFmpeg and one processing runtime, run **Settings > Components > Run diagnostics**, then try a local recording. For a fully local workflow, disable optional LLM cleanup and use local media. YouTube still needs network access for uncached recordings.

The catalog includes Demucs `htdemucs` and `mdx_extra`, Whisper `tiny`, `base`, `small`, `medium` and `large-v3`, and the six alignment languages. Offline mode only accepts catalog models. If an alignment model is missing, automatic alignment may fall back to Whisper. Missing required models stop the job with a message. Disable offline mode to use other model IDs or custom Whisper paths.

**Shared** indicates matching files in the system cache by size. Shared files are verified before copying. **Use for processing** stages a model choice in Processing. Choosing an alignment language also selects Forced Alignment. **Full size** is the total size of the model files. Setup copies matching files from shared caches when possible and verifies SHA-256 before publishing each file. **Resume** reuses completed files and continues partial downloads. **Ready** checks file sizes and snapshot references. Choose **Verify / repair** to check contents and replace damaged files. **Remove** deletes only the selected portable model and its partial downloads. Shared caches stay untouched.

Keep the entire `models` directory, including its hidden marker, with the portable application. An existing unmarked folder is never taken over.

Move the entire folder to keep installed tools, cached downloads, preferences and local projects together. External media and custom storage locations may still refer to the original drive.

## Install and launch

Install Git, Python 3.10 and FFmpeg. Make sure FFmpeg is on PATH. From the project root in PowerShell, check the prerequisites and run the installer.

```powershell
git --version
py -3.10 --version
ffmpeg -version
.\install.bat
```

The installer creates separate environments for the desktop app and CPU processing. It also sets up a CUDA environment when it detects NVIDIA tools. CUDA can substantially reduce processing time.

## Launch KaraokeMaker

Run `.\run_app.bat` from source or start `.\KaraokeMaker.exe` after [building the executable](DEVELOPMENT.md#building-an-executable). Update existing shortcuts to point to one of these files without any interface options.

For an existing installation, update the desktop dependencies from the project root.

```powershell
.\runtimes\app_env\Scripts\python.exe -m pip install -r requirements_app.txt
```

## Network and proxy

In **Settings → Network**, select a **Service** and enable **Use a proxy for this service**. Both installations keep your existing YouTube settings. Each new service starts with system defaults and has its own server, credentials, DNS and timeout.

| Service | Requests |
| --- | --- |
| YouTube | Analysis, audio, video, subtitles, oEmbed and thumbnails |
| Model downloads | Catalog weights from Hugging Face, PyTorch and Demucs, including downloads on first use |
| Component installation | In-app installation and repair of FFmpeg, Python, CPU and CUDA wheels, yt-dlp and Deno |
| Tool updates | GitHub release checks and updates to yt-dlp and installed Deno |

For example, to proxy model downloads only, select **Model downloads** and leave the other services unchanged.

1. Select **HTTP** or **SOCKS5**. Enter the server without a URL prefix and set the port. For example, if your local SOCKS5 proxy listens on `127.0.0.1` port `10808`, keep the prefilled values. Start the proxy separately.
2. For SOCKS5, leave **Resolve destination names through the proxy** checked for remote DNS or clear it for local DNS. Adjust the timeout if needed.
3. If required, enable authentication and enter your credentials. Windows Credential Manager stores them for your Windows user. Re-enter them after moving a portable installation to another computer. Clear the authentication checkbox and save to remove the stored credentials.
4. Choose **Test connection** to check the current form without saving. The test checks the configured proxy port and HTTPS access to the selected service’s hosts. It does not download packages or confirm access to a specific file.
5. Switch services to edit more profiles, then choose **Save changes** to apply them together. A proxy failure stops the affected request without a direct retry. Browser links, external installation scripts and LLM requests keep their own connection settings.

With a model proxy enabled, KaraokeMaker prepares catalog weights in managed storage before launching the processing worker offline. This may copy verified files from shared caches. For Whisper, you can also specify a local model directory. Custom remote repositories outside the catalog are unavailable in this mode. **Use only portable models** takes precedence and prevents first-use downloads.

## YouTube tools

Open **Settings → Components → YouTube** in either installation mode.

1. Select **Check YouTube** to see the active yt-dlp version, JavaScript runtime and path, FFmpeg and FFprobe. This contacts YouTube for a connectivity check and GitHub for the latest stable releases. It sends no recording URL.
2. Select **Install Deno** or **Update Deno** when available. Confirm the download size and version. KaraokeMaker verifies the official Windows x64 archive against its SHA-256 digest and runs the staged executable to check its version before switching. The system PATH stays unchanged.
3. If an update is available, choose **Update yt-dlp** and confirm the version and download size. KaraokeMaker checks the size, SHA-256 digest and reported version before replacing the app-local copy in `tools/youtube-update`. The original CPU package or portable fallback stays in place. The update takes effect on the next request.
4. Return to Download Center and select **Retry analysis**. YouTube can still require sign-in or bot verification even when connectivity works. Use **Import local files** if you have a local copy.

Both modes prefer the managed copy of Deno under `tools`. Full installations can also use system Deno, then Node.js. Thin Portable uses only managed Deno. The [yt-dlp JavaScript requirements](https://github.com/yt-dlp/yt-dlp/wiki/EJS) are Deno 2.3.0+ or Node.js 22.0.0+. **Run diagnostics** checks compatibility locally. If no compatible runtime is available, the next online workflow offers to install the version pinned by KaraokeMaker. It also offers an update when managed Deno is older than that version. Use **Check YouTube** to discover newer releases.

**Request and error log** shows up to 30 recent events, newest first. The last yt-dlp request appears separately. Failed requests include the operation, launcher type, elapsed time and, when available, JavaScript engine, HTTP status and process exit code. Raw commands, request URLs and response text are excluded. Cached lookups and public oEmbed results leave that status unchanged. Turn off **Save diagnostic results to the local log** in **Advanced** to stop recording new YouTube events.

Use **Check network** in [Download Center](CREATING.md#download-center) to run just the connectivity tests. They distinguish DNS, TLS, proxy and timeout failures when the network library provides that information.

## System diagnostics

Open **Settings > Components**. The first visit runs diagnostics. Choose **Run diagnostics** to refresh the report. Missing alignment weights for unselected languages appear as **Optional** with automatic language detection. The checks run in the background using the values currently shown in the audio settings. You can try different settings without saving them. Run the checks again after editing those fields.

| Component | What the report checks |
| --- | --- |
| FFmpeg and FFprobe | Executable paths, versions, the ASS subtitle filter and the libx264 and AAC encoders used by MP4 export. |
| CPU and CUDA runtimes | Python, PyTorch, TorchAudio, Demucs, faster-whisper and CTranslate2 imports in each environment. The CPU check also covers yt-dlp and librosa. A CPU-only installation can skip CUDA. |
| GPU and generation | The GPU detected by PyTorch, the CUDA build, the runtime selected for generation and support for the requested Whisper compute type. With automatic device selection, CPU uses int8. |
| Whisper, Demucs and alignment | Local files for the selected models. Automatic language selection checks every supported alignment language. Choosing one language narrows the check. Whisper mode skips alignment weights. |

**Cached** means the expected files exist and are nonempty. Diagnostics do not download weights, run inference or verify file contents. **Not cached** means a model may need a download on first use. You only need the alignment model for the language you use. For an error, review the details in the last column and follow the [troubleshooting steps](#troubleshooting).

## Local storage

Open **Settings > Storage** for disk usage and cached YouTube files. **Clear saved downloads** removes recognized partial model and component downloads. Installed weights, runtimes and projects stay in place. Open **Models > Cached files and location** for individual model files. Wait for generation, export, diagnostics and other active jobs to finish first. The list shows the size of recognized files. Select an entry to open its folder. **Refresh** scans the folders again.

### YouTube cache

Audio and video for the same video ID appear separately. **Remove selected** asks for confirmation before permanently removing the selected files. Removing audio also removes its downloaded source and metadata. Existing projects keep their own audio, but recalculation may need the original recording. Removing a video can disable clip previews until the next download. Files without matching cache metadata and incomplete downloads are excluded.

### Model storage

KaraokeMaker starts with the shared PyTorch and Hugging Face caches. Shared entries are read-only in the manager because other applications may use them.

1. Select **Choose model location** and select a parent folder. KaraokeMaker creates a dedicated `KaraokeMaker-models` subfolder or reopens one it created there previously.
2. Confirm the change. Future generation, alignment and diagnostics use this location. Existing weights stay where they are. Missing weights may download again when needed. Explicit local Whisper model paths still point to the selected files.
3. Select **Run diagnostics** to check the selected models. To reclaim space, select an individual entry in the dedicated store and choose **Remove selected**. Some Demucs models use several checkpoints.
4. Choose **Use shared caches** to switch back. The dedicated files stay on disk. Select the same parent folder to manage them again.

### Interface preferences

On normal exit, KaraokeMaker saves window size and maximized state, sidebar visibility, project sorting, generation details, automatic opening and its destination, editor zoom, preview speed and neighbor adjustment in `ui_settings.json` beside the application. This file also records the model location when changed. It is separate from `config.json`. To reset these preferences and return to shared caches, close the application and rename `ui_settings.json`.

### Diagnostic logs

**Components > Open logs** opens the local `logs` directory. Each line in `diagnostics.jsonl` is a timestamped JSON record. Logs include component status, runtime and GPU details, and the outcome of generation, recalculation and export. The app omits raw commands, exception messages, song content, source links and API keys. When the log reaches 1 MiB, the next entry starts a new file and retains one previous file, `diagnostics.previous.jsonl`.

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

Keep FFmpeg on PATH. For JavaScript compatibility issues, see [YouTube tools](#youtube-tools).

### Demucs weights

If the automatic download fails, download [the htdemucs checkpoint](https://dl.fbaipublicfiles.com/demucs/hybrid_transformer/955717e8-8726e21a.th) and save it at `%USERPROFILE%\.cache\torch\hub\checkpoints\955717e8-8726e21a.th`. Demucs can reuse this local copy.
