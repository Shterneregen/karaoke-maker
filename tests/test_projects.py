import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from karaoke_app.infrastructure.projects import METADATA, TRANSCRIPT, ProjectStore, link_version, version_id


class ProjectStoreTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.output = Path(temp.name) / "output"
        self.store = ProjectStore(self.output)
        self.song = self.make("Song")

    def make(self, name):
        path = self.output / name / TRANSCRIPT
        path.parent.mkdir(parents=True)
        path.write_text('{"lines":[]}')
        return path

    def test_explicit_versions_survive_rename_and_restore(self):
        edited = self.make("Song - Edited (2)")
        self.assertNotEqual(version_id(self.song), version_id(edited))
        link_version(edited.parents[1], self.song, "Edited")
        other = self.make("Song (2)")
        groups = self.store.groups([self.song, edited, other])
        self.assertEqual(len(groups), 2)
        self.assertFalse((self.song.parents[1] / METADATA).exists())
        saved = self.make("A different title")
        link_version(saved.parents[1], edited, "Retimed")
        renamed = self.store.rename(self.song, "New name")
        self.assertFalse(self.song.exists())
        deleted = self.store.delete(renamed)
        self.assertEqual(self.store.deleted(), [deleted])
        self.make("New name")
        with self.assertRaises(ValueError):
            self.store.restore(deleted, "New name")
        restored = self.store.restore(deleted, "Restored")
        self.assertEqual(self.store.deleted(), [])
        self.assertEqual(len(self.store.groups([saved, edited, restored])), 1)

    def test_copy_is_independent_and_skips_recovery_files(self):
        original = self.song.parents[1]
        audio = original / "stems/instrumental.wav"
        audio.parent.mkdir()
        audio.write_bytes(b"music")
        draft = self.song.with_name(".karaoke.words.json.draft")
        draft.write_text("pending")
        version = self.store.copy(self.song, "Take 2", version=True)
        duplicate = self.store.copy(version, "Standalone - Edited")
        self.assertEqual(version_id(version), version_id(self.song))
        self.assertNotEqual(version_id(duplicate), version_id(version))
        self.assertFalse(version.with_name(draft.name).exists())
        self.assertTrue(draft.exists())
        (duplicate.parents[1] / "stems/instrumental.wav").write_bytes(b"changed")
        self.assertEqual(audio.read_bytes(), b"music")
        self.store.delete(self.song)
        self.assertEqual((version.parents[1] / "stems/instrumental.wav").read_bytes(), b"music")

    def test_bulk_delete_rolls_back_if_another_version_is_locked(self):
        edited = self.make("Song - Edited")
        link_version(edited.parents[1], self.song, "Edited")
        rename = Path.rename

        def lock_second(folder, target):
            if folder == edited.parents[1]:
                raise PermissionError("locked")
            return rename(folder, target)

        with patch.object(Path, "rename", lock_second), self.assertRaises(PermissionError):
            self.store.delete_versions([self.song, edited])
        self.assertTrue(self.song.is_file())
        self.assertTrue(edited.is_file())
        self.assertFalse(self.store.deleted())
        moved = self.store.delete_versions([self.song, edited])
        self.assertCountEqual(self.store.deleted(), moved)
        restored = self.store.restore(moved[1], "Recovered")
        self.assertTrue(restored.is_file())
        self.assertEqual(self.store.deleted(), moved[:1])

    def test_invalid_names_external_folders_and_interrupted_copy(self):
        self.make("Taken")
        for invalid in ("", "Taken", ".", "..", ".karaoke-trash", "../escape", "A:B", "CON.txt", "name."):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.store.rename(self.song, invalid)
        external = self.make("../External")
        with self.assertRaises(ValueError):
            self.store.delete(external)
        with self.assertRaises(ValueError):
            self.store.rename(external, "Rename")
        with patch("karaoke_app.infrastructure.projects.shutil.copytree", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.store.copy(self.song, "Failed")
        self.assertFalse((self.output / "Failed").exists())
        self.assertTrue(self.song.is_file())
        self.assertTrue(external.is_file())
