# Development and builds

[← All guides](../README.md#documentation)

## Project structure

Read the [shared contributor and coding assistant instructions](../AGENTS.md) before
making changes. If your tool does not load `AGENTS.md` automatically, include it
in the task context. See the [roadmap](ROADMAP.md) for current and planned work.

The package lives in `src/karaoke_app`. The entry point is `__main__.py`. It starts PySide6. See the [controls guide](UI_PARITY.md).

- `presentation/qt/` contains the PySide6 library, editor and workflow pages.
- `application/services/` runs generation in a worker thread, manages playback state and saves settings.
- `infrastructure/media/` runs Demucs, faster-whisper and alignment workers.
- `infrastructure/llm/` handles transcript cleanup requests.
- `core/` contains configuration and shared helpers.

Keep processing and file operations outside the UI. Add new application behavior to the services and expose it through the controllers.

## Run from source

After [installation](SETUP.md), run these commands from the repository root in PowerShell.

```powershell
.\runtimes\app_env\Scripts\python.exe src\karaoke_app\__main__.py
```

For a package launch, set `$env:PYTHONPATH = "src"` and use the same interpreter with `-m karaoke_app`. See [verification](../AGENTS.md#verification) for the test command.

## Synchronization regressions

The [six fixtures](../tests/fixtures/sync) cover quiet onsets and signals below the detection threshold, repeated phrases with missing, extra or joined words, a held syllable and a backing track with a longer intro and a slower middle section.

Run the focused tests from the repository root in PowerShell. The default suite uses temporary PCM audio and fixed CTC and Whisper outputs. It checks lyric preservation, alignment method, timing bounds and sync warnings without downloading models or opening user projects.

```powershell
$env:PYTHONPATH = "src"
.\runtimes\app_env\Scripts\python.exe -m unittest discover -s tests -p test_sync_regression.py -v
```

Set `$env:KARAOKE_TEST_DTW = "1"` before running the command to include CPU integration tests. A 120 BPM click track with a silent intro checks beat positions within 50 ms. The DTW test uses a longer intro and a slower middle section, both in the original key and three semitones higher. It checks mapped word boundaries within two analysis hops (186 ms). The default suite checks the same words against a fixed time map. These synthetic checks do not measure model accuracy on real vocals.

### Adding a case

Add a JSON file in `tests/fixtures/sync`. Use seconds for times and list nonblank lines in `lyrics`.

- `tones` contains intervals of the form `[start, end, peak amplitude]` for a 16-bit mono track of length `duration`.
- Use `ctc` for word intervals or `whisper` for groups of `[token, start, end]` observations after a simulated CTC failure.
- Supply one `expected` pair per lyric word in reading order. Use `null` for an unknown boundary. Ordering, positive duration and containment checks still apply.
- List expected warnings in `flags` as `[line index, word index, reason]` with zero-based indices.

## Windows CI

The [Windows CI workflow](../.github/workflows/windows.yml) runs on pushes, pull requests and manual runs from **Actions → Windows CI → Run workflow**. It uses Python 3.10, FFmpeg and FFprobe on a Windows runner. The desktop and CPU test environments are separate. The CPU tests use synthetic audio and require no model downloads or GPU.

After the tests pass, CI calls `build_exe.bat`. The [smoke test](../tests/smoke_exe.ps1) copies the executable to a temporary directory, waits for a responsive KaraokeMaker window, requests a normal close and checks the exit code and saved window dimensions. The check covers desktop startup and shutdown. Installer verification and hardware tests are separate.

On success, download **KaraokeMaker-windows-x64** from the run's **Artifacts** section for up to seven days. The archive contains only the executable. Use it with an existing installation for generation.

To reproduce the checks after installation, run each step from the repository root in PowerShell and stop on any failure.

```powershell
$env:PYTHONPATH = "src"
$env:KARAOKE_TEST_DTW = "1"
.\runtimes\app_env\Scripts\python.exe -X faulthandler -m unittest discover -s tests -v
Remove-Item Env:PYTHONPATH, Env:KARAOKE_TEST_DTW
.\build_exe.bat
.\tests\smoke_exe.ps1
```

## Application version

Set the semantic version in [VERSION](../VERSION) before building. Use `MAJOR.MINOR.PATCH` with an optional prerelease identifier such as `1.0.0-beta.1`. Increment the major number for incompatible changes, minor for new compatible features and patch for fixes. Release tags should match the file with a leading `v`.

The source launcher and EXE read the same version. The build validates the version, embeds the file, and sets Windows file and product version strings. The numeric resource uses the three core numbers and a zero fourth field. The prerelease flag distinguishes testing builds. Git revision and build time are separate technical details. A `-dirty` suffix means tracked changes were present when Git was queried.

## Thin Portable build

With the desktop dependencies installed, run `.\build_portable.bat` from the repository root. It rebuilds the EXE and writes `build/KaraokeMaker-<version>-Portable.zip` and the unversioned alias `build/KaraokeMaker-Portable.zip`. Only the executable and `portable.json` are included. The EXE embeds a [model catalog](../src/karaoke_app/infrastructure/portable-models.json) with download URLs, byte counts and SHA-256 digests. When changing model versions, match the runtime's Demucs checkpoint names, torchaudio bundles, Whisper repository IDs and Russian alignment revisions. Test cold downloads and relocated offline snapshots. Keep runtime packages, credentials, personal settings and cached media out of the archive.

The [component catalog](../src/karaoke_app/infrastructure/components.py) pins each upstream release URL, byte length, digest and selected files. When updating a release, verify all four values and test an export with only the local tools available. Source installations keep using system media tools and the existing Python virtual environments.

The [processing runtime installer](../src/karaoke_app/infrastructure/portable_runtime.py) downloads the Windows x64 interpreter from Python Build Standalone and uses a [wheel manifest](../src/karaoke_app/infrastructure/cpu-windows-x64.json) bundled in the EXE. The portable worker uses Python 3.11 independently of the Python 3.10 desktop build. Resolve updates against that interpreter using binary distributions from PyPI and the PyTorch CPU and cu128 indexes. Verify each wheel URL, size and SHA-256 digest. The installer runs pip offline with the verified files, checks dependency consistency and tests imports and tensor operations before publishing the runtime. The CUDA variant replaces only the torch and torchaudio pins from the CPU manifest. Verify the NVIDIA driver check, GPU matrix multiplication, cuDNN and CTranslate2 support on real hardware when updating these packages.

## Building an executable

After installation, close the app and run `.\build_exe.bat`. Open `.\KaraokeMaker.exe` in the project root. The executable includes PySide6 and the transcription and alignment scripts. Keep it alongside `config.json` and the `runtimes` folder. Generation still requires a CPU or CUDA environment and FFmpeg.
