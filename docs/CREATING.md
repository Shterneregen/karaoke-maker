# Create a karaoke project

[← All guides](../README.md#documentation)

Open **New Project** in the [PySide6 interface](SETUP.md#choose-an-interface). Use recordings you have permission to download and use.

## Choose the recordings

1. In **Original song**, paste a YouTube URL or browse for a local recording with vocals. You can mix local files and YouTube links in the same project.
2. Choose **Remove vocals automatically** to extract the backing with Demucs, or **Use external instrumental** to provide your own backing file or URL.
3. For an external track, leave **Automatic synchronization** on unless both recordings already share the same timeline.

To reuse existing timings with a different backing, select a project folder or its `transcript/karaoke.words.json` as the original. Keep the project’s audio files in place.

## Choose the lyrics

| Option | When to use it |
| --- | --- |
| **Text file** | Choose a UTF-8 `.txt` file with one lyric line per row. The app suggests a matching file such as `song.txt` beside `song.mp3`. |
| **Paste lyrics** | Paste the words directly, keeping the line breaks you want to sing. |
| **Auto transcription** | Let faster-whisper transcribe the vocals. [Optional LLM cleanup](SETUP.md#optional-llm-cleanup) runs only in this mode. |

Supplied lyrics keep their wording and order. Blank lines are skipped. Choose **Auto** or set **Song language** for this job.

## Generate and review

Enter an optional project name and click **Create karaoke**. The first run may download model weights. Stay on the page with **Open in editor when ready** checked to [review the timing](EDITOR.md). You can also reopen the result in [Projects](PROJECTS.md).

For `Song.txt`, automatic removal creates a `Song` project and an external track creates `Song - Instrumental`. Both modes retain the original YouTube video ID for export when a link is used.

## External instrumentals

KaraokeMaker converts the backing track with FFmpeg and matches pitch patterns using chroma features and dynamic time warping. The new project includes the backing WAV, lyrics and alignment data.

Check the timing by ear, especially when sections repeat or the arrangement changes. The first
run can take longer while the CPU environment compiles audio routines. Both tracks must be
between 3 seconds and 10 minutes long. There is also a limit of 16 million frame pairs.

## Lyrics alignment

Select **Settings > Lyrics alignment** and click **Save settings**. The choice applies to new songs and recalculation.

- **Automatic** uses Wav2Vec2 CTC for Russian and English. With automatic language detection, predominantly Russian lyrics can go straight to alignment. For other scripts, Whisper can identify the language first.
- **Forced Alignment** also treats Latin ASCII lyrics as English when the language is set to auto. Set the song language explicitly for other languages.
- **Whisper** uses the original transcript matching algorithm without loading a CTC model.

The first alignment may download model weights. Russian uses jonatasgrosman/wav2vec2-large-xlsr-53-russian and English uses TorchAudio WAV2VEC2_ASR_BASE_960H. Unsupported languages and model failures fall back to Whisper. Check the generation log or the `alignment_method` field in `karaoke.words.json` for the method used.

## YouTube audio cache

Both interfaces reuse recordings in `downloads/youtube/<video_id>/` beside the application. Each folder contains the downloaded audio in its original format, a converted `audio.wav` and `metadata.json` with SHA-256 checksums. Different YouTube links to the same video share one entry. Local files bypass the cache.

Once converted, recordings remain available even if a later generation step fails. A missing or damaged WAV is rebuilt from the cached source when possible. To reclaim space or force a fresh download, close the app and delete the corresponding video folder. The cache has no automatic size limit. Completed projects keep independent audio copies.
