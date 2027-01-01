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

Select **Settings > Processing > Lyrics alignment** and click **Save changes**. The choice applies to new songs and recalculation.

- **Automatic** and **Forced Alignment** support English (`en`), Russian (`ru`), German (`de`), Spanish (`es`), French (`fr`) and Italian (`it`). Select **Song language** explicitly to skip language detection when supplying lyrics.
- With **Auto**, predominantly Russian lyrics can go straight to alignment. For other supplied lyrics Whisper identifies the language first, including when the text uses only ASCII letters.
- **Whisper** uses the original transcript matching algorithm without loading a CTC model.

The first alignment may download model weights for each language. Russian uses jonatasgrosman/wav2vec2-large-xlsr-53-russian, English uses TorchAudio WAV2VEC2_ASR_BASE_960H and the other four languages use their respective VoxPopuli models. Generation falls back to Whisper for unsupported languages and model failures. Check the generation log or the `alignment_method` field in `karaoke.words.json` for the method used.

## Cancel a job

Select **Cancel** next to **Create karaoke** in New Project. For a timing recalculation, return to **Player** and select **Cancel recalculation**. Wait for the cancellation message before starting another job or closing the app. A file copy or an optional LLM request already in progress may need to finish first.

Cancellation stops media tools and removes the unfinished project and partial downloads. It preserves the original files, existing projects and completed cache entries. Once the final project folder has been published, the job is complete and cancellation cannot undo it.

After an unexpected exit, the next generation or recalculation in the same output folder checks for abandoned workspaces. Interrupted YouTube downloads are checked when the same video is requested again. Cleanup only targets marked, unlocked folders in their original location.

## Media Library

Open **Media Library** in the sidebar or **Settings > Storage > Open Media Library**.
The library reads the local cache without contacting YouTube. Search by title, channel
or ID and filter by file type. A recording with both audio and video has one row.
The download date reflects the most recent audio, video or subtitle cache write.

For older entries, choose **Update missing metadata** to fetch titles, channels,
durations and available thumbnails. **Update metadata** refreshes just the selected
recording. Both actions need internet access and leave audio and video intact.
An unavailable video keeps its previous details. **Refresh** only rescans local files.

### Import local files

Choose **Media Library > + Import** and select one or more files belonging to
one recording. Leave the title blank to use the first file name. No YouTube
link or sign-in is required. Each import creates an independent copy under
`downloads/local`. **Open folder** reveals the prepared files. Removing a
track from the library keeps the original file.

- Audio is converted to stereo WAV. Video becomes a silent H.264 MP4.
  Both are limited to ten minutes. Choose **Also extract audio from video**
  to create a WAV from the clip when no separate audio file is selected.
  Thin Portable may prompt to install FFmpeg before the first media import.
- UTF-8 SRT retains cue times and provides a plain text copy. UTF-8 TXT stays
  untimed. Select the subtitle track and choose **Preview subtitles** to read it.
  Importing text alone requires no media tools.

### Attach files to a YouTube recording

Drop files onto a YouTube row in **Library** or select the row and choose **Attach files**. In **Download Center**, load the recording first and drop files onto the page or choose **Attach local files**. A recording with only public oEmbed details is enough. Check the target title and video ID in the dialog before choosing **Attach**.

You can attach one audio file, one video and one UTF-8 TXT or SRT track together. A dropped WebM goes into the video field. For audio-only WebM, choose it in the audio field instead. Select **Also extract audio from video** to create a WAV from a clip. The attached video is silent. Choose files matching the recording because future operations can reuse them through the same URL.

Existing tracks stay in place. Remove a conflicting track in Library before replacing it. The original files, cached title and thumbnail remain unchanged. Dropping files without a loaded YouTube target opens the separate local import dialog.

### Download Center

**Check network** tests the YouTube website, thumbnail host and GitHub API without sending a video URL. The report shows response times and HTTP status or a connection failure. A successful response does not establish access to a particular video.

KaraokeMaker pauses yt-dlp requests across the current session for **15 minutes** after bot verification or **5 minutes** after a rate limit. These are local waiting periods. YouTube may continue to restrict access after the countdown. Select **Retry analysis** when the timer expires. The app does not automatically resubmit requests. Cached metadata, local imports and saved subtitle previews remain available.

Download Center shows the saved YouTube connection mode. To test a different connection before applying it, open [Settings → Network](SETUP.md#network-and-proxy). A successful test does not guarantee access to a particular recording.

Download Center checks JavaScript locally when opened. If the runtime is missing or incompatible, the next online request offers to install managed Deno. Confirm to continue the operation automatically. You can still browse cached recordings and import local files without installing Deno. See [YouTube tools](SETUP.md#youtube-tools) for updates.

When analysis, a download or a subtitle preview fails, check the message above the recording. **Settings → Components → YouTube → Request and error log** shows the same guidance for failed yt-dlp requests when logging is enabled.

| Message | Suggested action |
|---|---|
| Bot verification required | Check playback in your browser and pause requests before trying again. |
| Authentication required | Check account access in your browser. Use local files if the recording requires a signed-in session. |
| Rate limited | Wait before retrying. Repeated analysis sends more requests. |
| JavaScript challenge failed | Choose **Check components → Check YouTube**. Check Deno or Node.js and update yt-dlp if available. |
| Video restricted | Check viewing restrictions or ask the owner about access to a private video. |
| Access denied (HTTP 403) | Refresh metadata once. A 403 alone does not identify the cause. |

If full analysis fails and no details are cached, KaraokeMaker tries YouTube
oEmbed for the public title, channel and thumbnail. The **Metadata** entry
can be used to attach local files. Duration, available streams and subtitle
languages still require full analysis. **Retry analysis** requests fresh details.
**Open in browser** opens the canonical video page. Browser sign-in does not
transfer cookies to KaraokeMaker. **Check components** opens Settings for
[YouTube checks, updates and error history](SETUP.md#youtube-tools).
**Import local files** creates an independent recording.

**Analyze** and **Download more** use saved metadata first. **Already saved**
lists local tracks. Saved audio and video are disabled in the download options.
Use **Refresh metadata** to request current details from YouTube, including
subtitle languages for older cache entries. If YouTube requires sign-in or the
request fails, previously cached details remain available. Getting missing
tracks from YouTube still requires access to the source.

1. Choose **+ Download**, paste a single YouTube link and click **Analyze**.
   Live streams and recordings longer than ten minutes are excluded.
2. Select **Audio** for a WAV recording, **Video background** for a silent MP4,
   or both. The resolution limit applies to new video downloads. Source size is
   approximate when available and excludes space needed for the converted WAV.
   For subtitles only, clear both media options and select **Subtitles (TXT + SRT)**.
3. Choose **Download selected**. Wait for completion or cancel the operation.
   Completed files remain in the library. **Download more** lets you add a missing track.
4. Use **Copy link** to reuse the URL in New Project or Export, or **Open folder**
   to choose a local file. Valid cached files are reused. To replace a video with
   a different resolution, remove the cached video first.

### Subtitle tracks

After **Analyze**, select a manual or automatic track by language code. The list
includes tracks available in YouTube JSON3 format. **Preview subtitles** fetches
the selected track and shows plain text and timed SRT in separate tabs.
Close the preview, check **Subtitles (TXT + SRT)** and choose **Download selected**
to save both files. The same preview is reused while the video and track match.

In **Library**, select the recording and choose a subtitle track in the lower list.
**Preview subtitles** now works offline. **Open folder** shows both UTF-8 files,
for example `captions.manual.en.txt` and `captions.manual.en.srt`.
Review automatic captions before choosing the TXT file in New Project.
Downloading the same subtitle track again replaces its cached files.

Choose a track next to **Remove...** to delete only that cached track.
Removing subtitles deletes both TXT and SRT for that source and language.
Common metadata stays until the last track is removed. Projects are kept.
Display fields and available cover art are stored in `info.json` and `thumbnail.img`
in the recording folder. The full yt-dlp response is temporary.

## YouTube audio cache

KaraokeMaker reuses recordings in `downloads/youtube/<video_id>/` beside the application. Each folder contains the downloaded audio in its original format, a converted `audio.wav` and `metadata.json` with SHA-256 checksums. Different YouTube links to the same video share one entry. Local files bypass the cache.

Once converted, recordings remain available even if a later generation step fails. A missing or damaged WAV is rebuilt from the cached source when possible. To reclaim space or force a fresh download, use [Storage](SETUP.md#local-storage) in Settings. The cache has no automatic size limit. Completed projects keep independent audio copies.
