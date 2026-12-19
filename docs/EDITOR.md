# Editor 3.0

[← All guides](../README.md#documentation)

Open a project card or choose **Edit timings** in Player to start at the current line. **Ctrl+S** saves a new [project version](PROJECTS.md#manage-versions).

The preview uses the [layout and highlighting](DESIGN_AND_EXPORT.md#lyrics-layout-and-highlighting) selected in Design. With **Alternating**, each phrase stays in the same row as it fills with color. The editor keeps the lyrics at the bottom of the preview and updates them as you edit. **Tap sync** temporarily shows the word to mark instead.

## Section markers

1. Move the playhead to the start of a section, including any passage without lyrics.
2. Open **Markers** and choose **Mark Verse here**, **Mark Chorus here** or **Mark Instrumental here**. The editor numbers each type in playback order.
3. Click a colored flag on the timeline or pick a section from the list. Use **Alt+Left** and **Alt+Right** or the arrow buttons to jump to the nearest earlier or later marker.

To change a marker's type, jump to it while paused and mark the same position again. To delete it, open **Markers** and choose **Remove** followed by the section name and time.

Markers follow the backing track. Moving or copying lyrics leaves them in place. Marker edits support **Ctrl+Z**, **Ctrl+Y** and draft recovery. **Ctrl+S** saves them in the new version's `transcript/karaoke.words.json`. They appear only in the editor.

## Edit lyrics

- Select a line in the lyrics list or a word on the timeline. Press **F2** or click **Edit line** / **Edit word**. Spaces separate words. Use **Lyrics → Edit entire line** to replace a line while a word is selected.
- Select a word and open **Lyrics** to insert words before or after it, delete it, or split the line immediately before it. Deleting the only word removes that line. The project must retain at least one word.
- **Lyrics → Merge with next line** combines two lines. Splitting and merging keep valid word timings and pauses. A spelling correction keeps valid timings. When the word count changes, the editor divides the changed interval evenly, borrowing or returning time to a neighboring word as needed. Overlapping words may require redistribution across the line. Use **Force align** for vocal-based adjustments.
- If an imported line disagrees with its timed words, review and confirm **Edit entire line** first. Fix out-of-track line timings before editing. Each confirmed operation is one undo step and is included in draft recovery. **Save copy** writes the updated JSON and LRC to a new project version.

## Find and replace

1. Press **Ctrl+H** or choose **Lyrics → Find and replace**. Enter a word or phrase. Search treats punctuation literally and stays within each line. Enable **Match case** or **Whole words** to narrow the results.
2. Enter the replacement. Each result shows the line number, start time, match count, original text and proposed text. Leave the replacement blank to remove matches. If a line would become empty, uncheck it or enter new text.
3. Uncheck lines to keep, or click **Clear** and check only the lines you want to change. **Replace checked lines** updates every occurrence in those lines and selects the first changed line. **Cancel** leaves the lyrics untouched.

Spelling changes keep word timings. Longer phrases share the affected interval, and deleting a whole word leaves a pause. Review the result on the timeline. **Ctrl+Z** undoes the entire batch and **Ctrl+Y** restores it. Applied replacements are included in draft recovery and **Save copy**.

## Compare versions

1. Open **Lyrics → Compare versions**. Choose the reference under **From** and the version to review under **To**. Both lists include saved versions from the same project card. When you have unsaved edits, the dialog starts by comparing the saved project with a snapshot of those edits.
2. Review the counts of modified, added and removed lines. Clear **Changed lines only** to see matching lines in context. The editor pairs lines in song order, using lyrics and start times to distinguish repeated phrases. Splits and merges can appear as a modified line plus an addition or removal.
3. Select a line to inspect its words. **Δ start / end (ms)** shows the difference between the right and left timestamps. For example, `+120 / −30` means the line or word starts 120 ms later and ends 30 ms earlier. A line marked **Timing** with `0 / 0` has changes inside the line. A dash means there is no corresponding item on the other side.

Comparison pauses playback and leaves both versions, edit history and the active project unchanged. Times are compared to the millisecond on each version's own audio timeline. A different backing track can account for a shift.

### Measure word timing errors

1. Keep the automatically timed version. Listen to the same recording in Editor, check every word start and end, adjust the boundaries and use **Save copy** to keep a reviewed reference.
2. Open **Lyrics → Compare versions**. Choose the reviewed copy under **From** and the automatic version under **To**. Confirm that both use the same audio timeline, including the intro and any tempo changes.
3. Check **Use From as manually reviewed timings (same audio timeline)**. Changing either version clears this confirmation.

The report includes unchanged words even with **Changed lines only** enabled. It pairs words in song order across line breaks, including every repeat. Missing timings, zero-duration words or differences in word count, spelling, case or punctuation prevent scoring. The normal comparison remains available.

Each boundary is rounded to milliseconds before subtracting **From** from **To**. Read **Start** and **End** separately.

| Metric | Interpretation |
| --- | --- |
| Mean absolute error | Average distance from the reviewed boundary, regardless of direction. |
| Bias | Average signed error. Positive means late, negative means early. |
| P95 | The smallest absolute error limit covering at least 95% of words. |
| Max | Largest absolute error. |
| Within 100 ms | Percentage of boundaries at most 100 ms early or late. |

For example, starts 80 ms early and 120 ms late give a mean absolute error of 100 ms and a bias of +20 ms. Only one of the two starts falls within 100 ms.

## Time syllables

1. Select a line or click a word. **Shift+click** another word to select a range. Open **Syllables** above the timeline and choose **Split word automatically**, **Split line automatically** or **Split range automatically**. Use **Split entire song automatically** for a first pass over the whole project.
2. The **Syllables** track opens below **Words**. Zoom in with the mouse wheel. Drag a light divider to change the timing between two syllables. The word's start and end stay fixed. **Esc** cancels a drag. **Snap to vocals** can pull a divider to a nearby vocal onset. Hold **Alt** to bypass snapping.
3. To correct the spelling of a division, select one word and choose **Syllables → Edit word divisions**. For example, enter `Hel|lo!`. Keep all letters, case and punctuation. The separators appear only in the editor. Keeping the same syllable count preserves existing timings. Changing the count redistributes the word evenly. **Join syllables** restores one segment for the word.
4. Use **Preview selection** with **Progressive** highlighting to check the result. Toggle **Show syllable track** to hide or reveal the track. Opening a project with multi-segment words shows it automatically.

Automatic splitting uses Russian and English spelling rules and initially assigns equal time to each syllable. Listen for sustained notes and adjust the dividers to the singer. Existing multi-segment words are skipped. A whole-song split counts as one **Ctrl+Z** step. **Ctrl+Y**, draft recovery and **Save copy** preserve the applied divisions and timings. The plain lyrics and LRC contain no extra separators.

## Align syllables to vocals

1. Open a project with an isolated `vocals.wav` track. If the commands are disabled because vocals are missing, use **Player → Recalculate timings** with the original recording first.
2. Select a word, line or range and choose **Syllables → Force align syllables in word**, **line** or **range**. To process every timed word at once, choose **Force align syllables in entire song**. You can start with unsplit words.
3. Keep the selection and edits unchanged until processing finishes. Review the updated and skipped counts above the timeline. Use **Progressive** highlighting and **Preview selection** to listen, then [adjust dividers](#time-syllables) if needed. **Ctrl+Z** undoes the entire run. Applied changes are included in draft recovery and **Save copy**.

The editor uses the existing text divisions where present and suggests missing ones from spelling. For German, Spanish, French and Italian, check the syllable divisions manually before aligning. Wav2Vec2 CTC aligns letters to the vocals. The first letter of each following syllable estimates its onset. The editor maps those times to the backing track, preserving word boundaries, lyrics and internal pauses. This can move previously hand-timed dividers. Save a copy first if you want to compare versions.

Weak or incomplete matches and results that would leave a syllable shorter than 35 ms keep their previous timings. If many words are skipped, check the word timings and vocal track first. For long or dense recordings, align smaller sections. The vocal window including context must fit within 10 minutes.

## Adjust timings

Use **Shift** to move a line or word by ±50 or ±250 ms. **Shift → Enter start and end** accepts two times separated by a space, such as `01:10.000 01:12.500`. Both actions apply immediately and respect **Adjust neighbors**.

- Select a line in the lyrics panel or click a word on the timeline. Drag the middle of a block to move it, or drag an edge to resize it. Moving a line moves its words with it. For precise changes, enter the start and end in seconds and click **Apply timing**. **Adjust neighbors** allows adjacent intervals to shrink.
- Scroll over the timeline to zoom around the pointer. Hold **Shift** while scrolling to pan. **Reset** restores the 12-second view.
- Use **Prev** and **Next** to step through lines. Set playback speed from 0.5× to 2× and click **Preview selection** to audition the timing fields before applying them. Enable **Loop preview** to repeat. **Space** pauses playback or resumes normal playback at the selected speed. Preview speed does not affect the exported song.
- **Ctrl+Z** undoes an edit and **Ctrl+Y** redoes it. **Ctrl+S** saves a separate edited project and clears the edit history.

## Move a word range

1. Click a word on the timeline and **Shift+click** another word. You can select in either direction and across lines.
2. Drag any highlighted word to move the selection. Watch the signed offset while dragging. Release to apply or press **Esc** before releasing to cancel.
3. For an exact adjustment, enter a signed **Offset** in milliseconds and click **Shift range**. For example, if the lyrics appear 120 ms late, enter `-120`. Positive values move the words later.
4. Use **Preview selection** to listen. **Ctrl+Z** and **Ctrl+Y** undo and redo the entire move. Click a word without dragging to return to single-word editing.

Word durations, pauses and line padding move together. Dragging stops at neighboring words or the recording boundaries. A typed offset outside the available space is rejected. If there is no gap, include more words in the selection. Fix any overlaps inside the selection before moving it.

## Copy a timed fragment

1. Select a line in the lyrics panel or click a word on the timeline. For a chorus, click its first word and **Shift+click** its last word, even across lines.
2. Press **Ctrl+C** or choose **Lyrics → Copy timed fragment**. The status shows the duration. The editor keeps a snapshot for repeated pastes until you copy again or close the editor. Your system clipboard stays unchanged.
3. Click the waveform at the start of the repeat. Press **Ctrl+V** or choose **Lyrics → Paste at playhead**. The first copied word starts at the playhead. Word durations, pauses and line breaks stay intact.
4. Click **Preview selection** to listen. The copy stays selected so you can [shift the range](#move-a-word-range) or [realign it](#review-and-realign-a-fragment) if the repeat differs from the original.

The entire fragment must fit before the next word and the end of the recording. A paste inside a long pause splits the destination line around the new lyrics. Existing words keep their timings. **Ctrl+Z** undoes the entire paste, including any split. Applied pastes are included in draft recovery and **Save copy**.

## Review missing and repeated words

1. Open **Lyrics → Review missing and repeated words**. The editor checks adjacent repeats within each line, ignoring case and punctuation. Repeated chorus lines are kept separate.
2. Select **Compare with vocals** to run Whisper on the isolated vocals. The editor uses the project's timing maps and compares the recognized words with the current draft. It reuses recognition results while the same recording and settings remain open. If the project has no vocal stem, only text checks are available.
3. Check the line number, time and **Before** and **After** text. Select one suggestion and click **Apply selected change** to edit the draft. The editor adjusts nearby word timings. **Cancel** closes the preview without editing lyrics.
4. Listen to the result. Use **Ctrl+Z** to undo or **Ctrl+Y** to redo. Reopen the review for another suggestion. **Save copy** creates a linked version and preserves the original.

Whisper can miss intentional repeats or hear extra words in backing vocals. The review suggests insertions of up to three words next to matching lyrics. It skips substitutions, lines without matching timed words and differences caused solely by splitting or joining words. A suggestion is a prompt to listen to that passage.

## Model confidence

Select a word, line or range in Editor. **Model confidence** appears below the word selector. For multiple words, each model shows its own average and coverage. For example, `Whisper 82.0% (3/5)` means Whisper scored three of the five selected words. The average excludes the other two.

| Indicator | What it measures |
| --- | --- |
| Whisper | The recognizer's probability for the observed word. With supplied lyrics, only complete one-to-one matches receive a probability. |
| CTC | The mean score of the letters aligned to the vocals by Forced Alignment. Letters in near silence contribute zero. |
| Unavailable | No scores were saved for this selection. This is common in older projects and for newly typed words. |

These scores describe different model outputs. Neither measures the accuracy of word boundaries. A confident word can still trigger **Sync checks**. Use [reviewed timings](#measure-word-timing-errors) to measure actual errors.

Moving a word keeps its original observations. Replacing the word or pasting it at another position leaves the new word unscored. To obtain fresh CTC scores, select the fragment and use **Force align word**, **Force align line** or **Force align range**. This can change timings. Use **Undo** to restore the previous boundaries and scores, or **Save copy** to keep the result.

## Review and realign a fragment

**Sync checks** shows the percentage of words that pass the editor's checks. The score is a heuristic. A word can pass even if the singer performed a different lyric at that time. The editor flags overlaps, invalid intervals, words outside their line, durations below 65 ms or above 2.5 seconds, and unusually quiet or late vocals. **Timing only** means the editor has no vocal waveform to compare yet.

1. Click **Next issue** to zoom to a flagged word and see the reason. Pink timeline blocks and `!` markers in the lyrics and word list identify items to review. Listen before changing a sustained note or quiet syllable.
2. Select a line or word. To select a range, click its first word on the timeline and **Shift+click** its last word, including across lines. Use **Preview selection** to listen.
3. Click **Force align line**, **Force align word** or **Force align range**. The editor runs Wav2Vec2 in the background on the isolated vocals. It uses up to 350 ms of free space on either side, respects neighboring words and applies saved instrumental timing maps. Leave the selection and timings unchanged until processing finishes.
4. Preview the result. **Ctrl+Z** undoes the entire alignment. Applied changes participate in draft recovery and **Save copy**.

Fragment alignment uses the project's [alignment language](CREATING.md#lyrics-alignment) and supports clips up to 60 seconds. If a short word gives poor results, include nearby words. Without `vocals.wav`, use **Player → Recalculate timings** with the original recording first.

## Realign flagged regions

1. Click **Realign flagged…** beside **Next issue**. The button requires flagged words and a project vocal stem. Wait for the vocal waveform to load to include vocal activity in the checks.
2. Leave the regions you want to retry checked and click **Analyze checked**. The editor groups adjacent flagged words, separating them at passing words, long pauses and the clip length limit. It runs Forced Alignment on one region at a time using the current draft and settings.
3. Select a row to compare each word's original and proposed boundaries, signed shifts in milliseconds, CTC scores and remaining warnings. Positive shifts mean later. A dash means no CTC score was available. Fewer warnings do not guarantee accurate timing. Failed regions show a reason and the queue continues.
4. Results start unchecked. Check the changes you want to keep and click **Apply checked**. **Select all** includes every changed result, even if warnings remain. Failed, skipped and unchanged regions cannot be applied. **Cancel** discards all proposals and stops the queue. An active model run may finish in the background.
5. Listen to the result. **Ctrl+Z** and **Ctrl+Y** undo and redo the batch as one edit. Applied changes participate in draft recovery. **Save copy** preserves the source project.

The preview uses the same vocal timing maps and language restrictions as [single-fragment alignment](#review-and-realign-a-fragment). When a short region has too little space between neighboring words, select a wider range manually and use **Force align range**.

## Beat guides

Enable **Beats** above the timeline to analyze the current playback track in the CPU runtime. Green lines mark detected beats on the waveforms. The BPM estimate uses the median interval between beats. Toggle the guides off and on to reuse the result while the editor is open.

Analysis supports tracks from 3 seconds to 10 minutes. A sparse or irregular rhythm can produce no guides or a half-time or double-time estimate. Guides leave lyric timings, snapping and export unchanged.

## Vocal snapping and tap sync

- Enable **Snap to vocals** after the vocal waveform loads. Drag the beginning or end of a word to snap to an attack or release within 120 ms. Hold **Alt** while dragging for free movement. Snapping uses local changes in vocal intensity, so connected syllables may have no clear boundary. Projects without an isolated `vocals.wav` still support manual timing. When a project has an alignment map, the editor maps the vocal waveform to the backing track.
- Select a line and click **Tap sync**. Playback starts up to two seconds before the line. Press **Space** or click **Mark** at the start of each highlighted word, then once at the end of the last word. Use a slower preview speed for fast passages. **Esc** cancels the unfinished line. A completed line is one undoable edit and respects **Adjust neighbors**.

## Draft recovery

The editor automatically writes applied edits to `.karaoke.words.json.draft` beside the transcript within about one second. On reopening the project after an interruption, choose whether to restore or discard the draft. The editor checks the source transcript before replaying edits. An incompatible draft is preserved and autosave is disabled for that project. Saving a copy, explicitly discarding edits, or undoing all changes removes the current compatible draft. Unapplied field values and unfinished tap sequences are excluded.

## Recalculate an existing project

1. In **Player**, open the project and click **Recalculate timings**.
2. The app reuses the saved vocals or a linked original recording. If an older project has neither, choose the original song with vocals, an isolated vocals.wav, or the original recording's audio.wav under `downloads/youtube/`. Use the same performance that supplied the original timings.
3. The app applies saved instrumental timing maps to the new vocal timings. It saves a separate **- Retimed** project in the configured output folder and loads it if the original project is still selected.

To stop a running job, select [Cancel recalculation](CREATING.md#cancel-a-job) in Player.

New external instrumental projects retain the isolated vocal track for recalculation. This uses additional disk space and avoids another download or separation pass. Recalculating timings preserves the lyrics and backing track. It does not repair an incorrect instrumental timing map.
