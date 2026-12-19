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

Version groups use explicit links. Similar folder names do not create links. Keep `.karaoke-version.json` with its project folder. Projects imported from outside the output folder can be duplicated into the library for management.

## Transcript format

KaraokeMaker opens projects with `schema_version: 2` and a nonempty `lines` array in `transcript/karaoke.words.json`. Earlier formats and intermediate recognition transcripts cannot be opened as projects. The app leaves unsupported files untouched. To create a new project, use the original recording and lyrics in **New Project**.

Draft recovery requires an exact match to the saved transcript. Keep the project folder together when moving a project.

Each timed word has a nonempty `syllables` array. The segments use absolute seconds on the backing track, stay within the word and concatenate to its exact spelling, including punctuation. A word with no finer timing starts with a single segment spanning the word.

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
