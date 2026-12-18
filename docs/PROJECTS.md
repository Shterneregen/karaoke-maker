# Projects and versions

[← All guides](../README.md#documentation)

In **Projects**, open a card or use **Import project** to choose a project folder or `karaoke.words.json`. Imported projects stay in place and appear in the library for this session. Click the KaraokeMaker logo to collapse or expand the sidebar.

**Editor**, **Design**, **Player** and **Export** share one active project. Switch between them without reopening the file. Saving an edited copy makes it active. Use the recent projects in the sidebar to switch songs.

Cards use a local `cover.jpg` or `cover.png`, a frame from a cached original clip, or a generated graphic. The editor previews the cached clip at the audio timestamp without applying video retiming. Projects without a cached clip use a gradient.

## Manage versions

The **Projects** page groups versions on one card. Use the version count to select a version by folder name and modification date. The selection becomes active in Editor, Design, Player and Export. Click the card to open it. Search also matches older versions.

In Editor, use [Lyrics → Compare versions](EDITOR.md#compare-versions) to review changes to lines and words without switching projects.

Open the **•••** menu for the version shown on the card.

- **New version** copies the saved project into the same group. **Save copy** in the editor and **Recalculate timings** in the player also create linked versions.
- **Duplicate** creates an independent project. Both copy actions copy local media and other files, so allow enough disk space. They exclude the editor recovery draft.
- **Rename** changes the selected folder name and keeps its version links. **Open folder** opens that folder in the file manager.
- **Delete version** moves only that folder to the app's trash. **Delete all versions** moves all versions listed in the confirmation. A standalone card offers **Delete project**.
- Open **Trash** and choose **Restore** to return a folder to the library. You can choose a different name if the original name is taken. Trash lives in `.karaoke-trash` under the output folder and continues to use disk space.

KaraokeMaker recognizes older ` - Edited`, ` - Retimed` and ` - Corrected` copies when their source folder exists. Numbered takes remain separate. Keep `.karaoke-version.json` with its project folder. Projects imported from outside the output folder can be duplicated into the library for management.

## Transcript migration

Opening a legacy project upgrades `transcript/karaoke.words.json` in place to **schema version 2**. This also applies to imported projects. Browsing the library and comparing saved versions leave the files untouched.

Before replacing the JSON, KaraokeMaker verifies a byte-for-byte backup named `karaoke.words.json.v1.bak` in the same folder. If a different backup already exists, the new backup includes a hash in its name. Keep the backup for recovery of pre-migration drafts. To restore the old file, close the project, keep a copy of the current JSON and copy the backup back to `karaoke.words.json`. Opening it again will repeat the upgrade.

The upgrade preserves the lyrics, timestamps, markers, version links and audio references. It leaves audio, LRC and intermediate recognition files untouched. A legacy word with zero duration remains visible in **Sync checks** for manual correction.

Each timed word now has a nonempty `syllables` array. The segments use absolute seconds on the backing track, stay within the word and concatenate to its exact spelling, including punctuation. A word with no finer timing starts with a single segment spanning the word. Migration does not estimate syllable boundaries.

```json
{
  "schema_version": 2,
  "lines": [{
    "text": "Hello!",
    "start": 10,
    "end": 11,
    "words": [{
      "word": "Hello!",
      "start": 10,
      "end": 11,
      "syllables": [
        {"text": "Hel", "start": 10, "end": 10.25},
        {"text": "lo!", "start": 10.25, "end": 11}
      ]
    }]
  }]
}
```

Changing the timing of a word scales its internal boundaries. Copying a timed fragment carries the segments with it. Replacing a word resets its segmentation to a single interval.

## Output files

Project names can come from the title, lyrics file or recording. Repeated names get a numeric suffix such as `song (2)`. Only completed projects are published. Move the entire project folder to keep audio and lyrics together. A project generated directly from a local recording can have this layout.

```text
<output folder>/<song>/
  README.txt
  <original audio file>
  stems/<model>/<song>/
    vocals.wav
    no_vocals.wav
  transcript/
    vocals.json
    karaoke.raw.json
    karaoke.cleaned.json
    karaoke.aligned.json
    karaoke.lrc
    karaoke.words.json
```

Edited and external instrumental projects can store `instrumental.wav` and `vocals.wav` directly under `stems/`. Keep the `alignment/` folder if present. It maps the original performance to the backing track. Rendered videos and subtitles appear in [the export folder](DESIGN_AND_EXPORT.md#export-files).
