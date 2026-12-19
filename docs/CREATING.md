# Create a karaoke project

[← All guides](../README.md#documentation)

Open **New Project** in the [PySide6 interface](SETUP.md#launch-karaokemaker). Use recordings you have permission to download and use.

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

Enter an optional project name. Enable **Open when ready** and choose **Editor** or **Player**. Click **Create karaoke** and stay on this page to open the result automatically. The first run may download model weights. You can also use **Open in editor**, **Open in player** or [Projects](PROJECTS.md) after generation.

For `Song.txt`, automatic removal creates a `Song` project and an external track creates `Song - Instrumental`. Both modes retain the original YouTube video ID for export when a link is used.

## External instrumentals

KaraokeMaker converts the backing track with FFmpeg and matches pitch patterns using chroma features and dynamic time warping. The new project includes the backing WAV, lyrics and alignment data.

Automatic synchronization compares all 12 pitch shifts on a coarse timeline before matching the full tracks. When one shift clearly improves the match, the aligner uses it to account for a backing track in another key. It leaves the audio pitch unchanged. The estimated shift from reference to backing appears in `alignment/alignment_report.json` as `pitch_shift_semitones`. Ambiguous matches use zero. This works best with the same section order, even if the intro or tempo differs. Reordered verses and missing choruses still need manual review.

Check the timing by ear, especially when sections repeat or the arrangement changes. The first
run can take longer while the CPU environment compiles audio routines. Both tracks must be
between 3 seconds and 10 minutes long. There is also a limit of 16 million frame pairs.

## Lyrics alignment

Select **Settings > Lyrics alignment** and click **Save settings**. The choice applies to new songs and recalculation.

- **Automatic** and **Forced Alignment** support English (`en`), Russian (`ru`), German (`de`), Spanish (`es`), French (`fr`) and Italian (`it`). Select **Song language** explicitly to skip language detection when supplying lyrics.
- With **Auto**, predominantly Russian lyrics can go straight to alignment. For other supplied lyrics Whisper identifies the language first, including when the text uses only ASCII letters.
- **Whisper** uses the original transcript matching algorithm without loading a CTC model.

The first alignment may download model weights for each language. Russian uses jonatasgrosman/wav2vec2-large-xlsr-53-russian, English uses TorchAudio WAV2VEC2_ASR_BASE_960H and the other four languages use their respective VoxPopuli models. Generation falls back to Whisper for unsupported languages and model failures. Check the generation log or the `alignment_method` field in `karaoke.words.json` for the method used.

## Cancel a job

Select **Cancel** next to **Create karaoke** in New Project. For a timing recalculation, return to **Player** and select **Cancel recalculation**. Wait for the cancellation message before starting another job or closing the app. A file copy or an optional LLM request already in progress may need to finish first.

Cancellation stops media tools and removes the unfinished project and partial downloads. It preserves the original files, existing projects and completed cache entries. Once the final project folder has been published, the job is complete and cancellation cannot undo it.

After an unexpected exit, the next generation or recalculation in the same output folder checks for abandoned workspaces. Interrupted YouTube downloads are checked when the same video is requested again. Cleanup only targets marked, unlocked folders in their original location.

## YouTube audio cache

KaraokeMaker reuses recordings in `downloads/youtube/<video_id>/` beside the application. Each folder contains the downloaded audio in its original format, a converted `audio.wav` and `metadata.json` with SHA-256 checksums. Different YouTube links to the same video share one entry. Local files bypass the cache.

Once converted, recordings remain available even if a later generation step fails. A missing or damaged WAV is rebuilt from the cached source when possible. To reclaim space or force a fresh download, use [Manage cache and models](SETUP.md#local-storage) in Settings. The cache has no automatic size limit. Completed projects keep independent audio copies.
