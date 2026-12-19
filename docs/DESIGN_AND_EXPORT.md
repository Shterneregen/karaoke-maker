# Design and video export

[← All guides](../README.md#documentation)

## Design and live preview

Open **Design** from the sidebar or choose **Open Design** in Export. With no active project you can try styles on sample lyrics. With a project open, the preview starts inside the first lyric. Press **Space** to play or pause, drag the seek slider to review a section, or click **First lyric** to return.

- Adjust the font, size, outline, shadow, highlighting, colors, background darkness and overlays during playback. Drag on the 16:9 canvas to move both lyric rows, or choose **Custom** and edit X and Y in 1920 × 1080 coordinates. Long lines shrink to fit the available space.
- Use a generated background, a local image, a local video or a cached YouTube clip. To cache a missing clip, run **Preview 12 s** in Export and return to Design. The preview uses a gradient until the clip is available. The optional timing map synchronizes the video to an external instrumental.
- Click **Save as…** to create a named template. Select a name under **My templates** to apply it. **Update** replaces that template with the current settings. **Delete** removes it after confirmation.
- Templates live in `video_templates.json` beside `config.json`. They preserve lyric styling, overlay choices, colors, darkening and generated background types. A template saved with a file or YouTube clip leaves the destination project's background source unchanged. Audio, file paths, URLs and encoding options are excluded.
- Click **Export** to use the current settings without saving a template.

## Preview and rendered video

Design and Export use a 1920 × 1080 layout. Font size controls the line height at 1080p. Individual letters can be shorter. Both renderers use the same segment boundaries rounded to 10 ms for display, including pauses between syllables. This rounding leaves project timestamps unchanged. Each countdown digit fades in over 80 ms and out over 140 ms.

Use **Export → Preview 12 s** for a rendered check at 720p and 30 fps. Qt draws the live preview, while FFmpeg and libass render the video. Glyph edges and intermediate fade frames can still vary with font rasterization, frame rate and video compression. The live visualizer approximates the exported spectrum.

The [frame comparison test](../tests/test_video.py) renders a 720p MP4 at 25 fps and compares 17 frames with the live canvas at the same timestamps. It checks row visibility, text bounds, fade intensity and highlight coverage during words and pauses.

## Lyrics layout and highlighting

The default **Alternating** layout keeps each phrase in the same row and font size from its first appearance through its last word. After a phrase ends, it fades out over 120 ms and the next phrase in that row fades in over 120 ms. Fast passages shorten the fades to leave the vocal timing intact.

Choose **Current + Next** under **Lyrics layout** to keep the current phrase on top with a smaller preview below. Clear **Next line** for a single row. Older templates preserve their layout. The former **Classic** mode loads as **Alternating** with **Progressive** highlighting.

Choose **Highlight** independently. **Progressive** fills each [timed segment](PROJECTS.md#transcript-format) from left to right, respecting pauses within a word. Editor, Player, Design and ASS/MP4 share the same segment boundaries. ASS rounds times to centiseconds. **Word** colors only the current word. **Line** highlights the entire phrase.

## Export an MP4 with highlighted lyrics

1. In Editor, click **Export MP4** to save applied edits to a copy and open **Export**. Alternatively, select a saved version in **Projects** and open **Export**.
2. Choose a background. **Original YouTube** uses the original song's video ID when available. Paste the video URL if the project does not store it. **Instrumental YouTube** uses the backing track's video. **Custom YouTube**, **Local video**, **Image**, **Gradient**, **Solid color** and **Visualizer** are also available. Use clips you have permission to download and use.
3. Enable **Synchronize the clip to the instrumental using the timing map** for the original performance when rendering an alternative backing track. This option approximates the project's DTW path with a continuous speed curve. Disable it for a clip already synchronized to the instrumental. Projects without a map use the clip's original timeline. Short clips hold the last frame.
4. The video soundtrack is discarded. The player instrumental supplies the audio by default. **Audio track > Browse** selects an alternative recording with the same timing. **Reset** restores the project instrumental.
5. Choose the font, colors, background darkness, lyric position and overlays. Countdown also marks long instrumental breaks.
6. Click **Preview 12 s** for a 720p preview near the first line. **Export ASS** saves a standalone timed subtitle file. **Export MP4** renders the lyrics into an H.264/AAC video. The **Auto** encoder tries NVIDIA NVENC and falls back to CPU encoding.

Use **Cancel** to request cancellation of a video render.

## Export files

Open the project's `export` folder for `karaoke.mp4`, `karaoke.ass` and `karaoke.json` (render settings). Existing exports are preserved with numbered filenames. Preview files are stored separately in the same folder.

Video export requires FFmpeg with libass, libx264 and AAC, plus FFprobe on PATH. YouTube downloads use the CPU runtime and cache a silent video up to 1080p in `downloads/youtube/<video_id>/video.mp4` beside `video.json`. Video files are downloaded only for preview or MP4 export. When a video is unavailable, choose a local file.
