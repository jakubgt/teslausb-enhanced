"""Synthetic camera volumes only; these tests do not require root, USB or mounts."""

import hashlib
import importlib.util
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location(
    "archive_inventory", Path(__file__).resolve().parents[1] / "run/archive-inventory.py")
inventory = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(inventory)


class CleanupTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.camera = self.root / "camera"
        self.camera.mkdir()
        self.verified = self.root / "verified.tsv"
        self.index = self.root / "index"
        self.index.mkdir()
        self.previous = self.root / "previous.names"
        self.name = "SavedClips/2026-09-04/2026-09-04_12-00-00-front.mp4"
        self.data = b"A" * 120000
        self.file = self.save(self.name)
        self.verified.write_text(self.row(self.name))
        current = patch.multiple(inventory, VERIFIED=self.verified, INDEX=self.index, PREVIOUS=self.previous)
        current.start()
        self.addCleanup(current.stop)
        if os.name != "posix":
            # Windows does not implement root permissions. Never relax these
            # checks in the runtime. Windows fstat/lstat may also disagree
            # on creation times while the file is open on remote storage.
            reader = patch.object(inventory, "read_lines",
                                  side_effect=lambda path, optional=False: path.read_text().splitlines())
            reader.start()
            self.addCleanup(reader.stop)
            identity = patch.object(inventory, "identity", side_effect=lambda info: info.st_size)
            identity.start()
            self.addCleanup(identity.stop)

    def save(self, name):
        path = self.camera / "TeslaCam" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(self.data)
        return path

    def row(self, name):
        return f"{hashlib.sha256(self.data).hexdigest()}\t{len(self.data)}\t{name}\n"

    def test_verified_only_and_space_rechecked_before_unlink(self):
        extra = self.save("SavedClips/E/other.mp4")
        with patch.object(inventory, "free_bytes", side_effect=[0, 0, inventory.RESERVE]):
            inventory.cleanup(self.camera)
        self.assertTrue(self.file.exists())
        with patch.object(inventory, "free_bytes", return_value=0):
            inventory.cleanup(self.camera)
        self.assertFalse(self.file.exists())
        self.assertTrue(extra.exists())

    def test_camera_edited_or_changed_after_archive_is_retained(self):
        self.file.write_bytes(b"B" * len(self.data))
        with patch.object(inventory, "free_bytes", return_value=0):
            inventory.cleanup(self.camera)
        self.assertTrue(self.file.exists())

    def test_measuring_space_fails_at_each_decision(self):
        for number in range(3):
            with patch.object(inventory, "free_bytes", side_effect=[0] * number + [OSError()]):
                with self.assertRaises(OSError):
                    inventory.cleanup(self.camera)
            self.assertTrue(self.file.exists())
        for count, unit in [(-1, 4096), (7, 0), (200, 10), (100, 2**62)]:
            usage = SimpleNamespace(f_bfree=count, f_frsize=unit, f_blocks=100)
            with patch.object(os, "statvfs", return_value=usage, create=True):
                with self.assertRaises(ValueError):
                    inventory.cleanup(self.camera)
            self.assertTrue(self.file.exists())

    def test_partial_bad_manifest_never_authorizes_earlier_entry(self):
        for name in ["SavedClips/../file", "SavedClips/EncryptedClips/a", self.name]:
            self.verified.write_text(self.row(self.name) + self.row(name))
            with patch.object(inventory, "free_bytes", return_value=0):
                with self.assertRaises(ValueError):
                    inventory.cleanup(self.camera)
            self.assertTrue(self.file.exists())

    def test_recovery_candidates_and_non_camera_paths_protected(self):
        for name, size in [("SavedClips/event/FSCK001.REC", 200000),
                           ("SavedClips/event/clip~1.MP4", 200000),
                           ("SavedClips/event/event.mp4", 99999),
                           ("SentryClips/encryptedclips/payload.bin", 100),
                           ("Other/path/name.mp4", 100000),
                           ("RecentClips/2026-09-04/2026-09-05_12-00-00.mp4", 100000)]:
            self.assertIsNone(inventory.live_path(self.camera, name, size))

    @unittest.skipUnless(os.name == "posix", "Linux symlink and descriptor semantics")
    def test_history_only_after_complete_success_and_never_from_legacy_names(self):
        self.verified.unlink()
        old = "SavedClips/event/old clip.mp4"
        self.previous.write_text(old + "\n")
        for name in (old, self.name):
            path = self.index / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.symlink_to(self.file)
        work = self.root / "work"
        work.mkdir()
        inventory.prepare(work, ["SavedClips"])
        self.assertEqual((work / "sentry_files").read_text(), self.name + "\n")
        (work / "pending.tsv").touch()
        with self.assertRaises(ValueError):
            inventory.complete(work)
        self.assertFalse(self.verified.exists())
        (work / "pending.tsv").write_text(self.row(self.name))
        inventory.complete(work)
        self.assertEqual(self.verified.read_text(), self.row(self.name))
        inventory.prepare(work, ["SavedClips"])
        (work / "pending.tsv").write_text("")
        inventory.complete(work)
        self.assertEqual(self.verified.read_text(), self.row(self.name))
        inventory.prepare(work, [])
        inventory.complete(work)
        self.assertEqual(self.verified.read_text(), "")

    @unittest.skipUnless(os.name == "posix", "Linux symlinks")
    def test_scan_error_does_not_turn_into_an_empty_batch(self):
        group = self.index / "SavedClips"
        group.symlink_to(self.camera)
        with self.assertRaises(ValueError):
            inventory.prepare(self.root, ["SavedClips"])
        self.assertFalse((self.root / "sentry_files").exists())

    @unittest.skipUnless(os.name == "posix", "Linux symlinks")
    def test_live_alias_does_not_remove_external_file(self):
        target = self.root / "private"
        self.file.rename(target)
        self.file.symlink_to(target)
        with patch.object(inventory, "free_bytes", return_value=0):
            with self.assertRaises(ValueError):
                inventory.cleanup(self.camera)
        self.assertTrue(target.exists())
        self.assertTrue(self.file.is_symlink())


if __name__ == "__main__":
    unittest.main()
