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
        self.destination = self.root / "destination.sha256"
        self.index = self.root / "index"
        self.index.mkdir()
        self.previous = self.root / "previous.names"
        self.name = "SavedClips/2026-09-04/2026-09-04_12-00-00-front.mp4"
        self.data = b"A" * 120000
        self.file = self.save(self.name)
        self.verified.write_text(self.row(self.name))
        current = patch.multiple(inventory, VERIFIED=self.verified, INDEX=self.index,
                                 PREVIOUS=self.previous, DESTINATION=self.destination)
        current.start()
        self.addCleanup(current.stop)
        config = patch.dict(os.environ, ARCHIVE_SYSTEM="nfs", ARCHIVE_SERVER="nas", SHARE_NAME="/cam")
        config.start()
        self.addCleanup(config.stop)
        self.destination.write_text(inventory.destination_id() + "\n")
        if os.name != "posix":
            # Windows does not implement root permissions. Never relax these
            # checks in the runtime. Windows fstat/lstat may also disagree
            # on creation times while the file is open on remote storage.
            reader = patch.object(inventory, "read_lines", side_effect=lambda path, optional=False:
                                  [] if optional and not path.exists() else path.read_text().splitlines())
            reader.start()
            self.addCleanup(reader.stop)
            sync = patch.object(inventory, "sync_directory")
            sync.start()
            self.addCleanup(sync.stop)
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

    def prepare_batch(self):
        work = self.root / "work"
        work.mkdir(exist_ok=True)
        (self.index / "SavedClips").mkdir(exist_ok=True)
        with patch.object(inventory, "scan_links", return_value=[self.name]):
            inventory.prepare(work, ["SavedClips"])
        return work

    def test_destination_uses_backend_specific_fields_only(self):
        config = dict(ARCHIVE_SERVER="nas", SHARE_NAME="/cam", SHARE_USER="driver",
                      SHARE_DOMAIN="local", RSYNC_USER="driver", RSYNC_SERVER="nas",
                      RSYNC_PATH="/cam", RCLONE_DRIVE="remote", RCLONE_PATH="/cam")
        bindings = set()
        for system, keys in (
                ("cifs", ("ARCHIVE_SERVER", "SHARE_NAME", "SHARE_USER", "SHARE_DOMAIN")),
                ("nfs", ("ARCHIVE_SERVER", "SHARE_NAME")),
                ("rsync", ("RSYNC_USER", "RSYNC_SERVER", "RSYNC_PATH")),
                ("rclone", ("RCLONE_DRIVE", "RCLONE_PATH"))):
            with self.subTest(system=system), patch.dict(os.environ, ARCHIVE_SYSTEM=system, **config):
                binding = inventory.destination_id()
                self.assertRegex(binding, r"^[0-9a-f]{64}$")
                bindings.add(binding)
                for key in keys:
                    with patch.dict(os.environ, {key: "other"}):
                        self.assertNotEqual(binding, inventory.destination_id())
                with patch.dict(os.environ, SHARE_PASSWORD="private", MUSIC_SHARE_NAME="music"):
                    self.assertEqual(binding, inventory.destination_id())
        self.assertEqual(len(bindings), 4)

    def test_legacy_or_changed_destination_requires_fresh_transfer(self):
        for scenario in ("unbound", "new share", "new backend"):
            with self.subTest(scenario=scenario), patch.dict(os.environ):
                self.previous.write_text(self.name + "\n")
                self.verified.write_text(self.row(self.name))
                self.destination.write_text(inventory.destination_id() + "\n")
                if scenario == "unbound":
                    self.destination.unlink()
                elif scenario == "new share":
                    os.environ["SHARE_NAME"] = "/other"
                else:
                    os.environ.update(ARCHIVE_SYSTEM="cifs", SHARE_USER="driver")
                with patch.object(inventory, "free_bytes", return_value=0):
                    inventory.cleanup(self.camera)
                self.assertTrue(self.file.exists())
                work = self.prepare_batch()
                self.assertEqual((work / "sentry_files").read_text(), self.name + "\n")
                self.assertEqual(self.verified.read_bytes(), b"")
                (work / "pending.tsv").write_text(self.row(self.name))
                inventory.complete(work)
                self.assertEqual(self.verified.read_text(), self.row(self.name))
                self.assertEqual((self.prepare_batch() / "sentry_files").read_bytes(), b"")

    def test_missing_configuration_never_authorizes_cleanup_or_deduplication(self):
        self.previous.write_text(self.name + "\n")
        del os.environ["SHARE_NAME"]
        with patch.object(inventory, "free_bytes", return_value=0):
            inventory.cleanup(self.camera)
        self.assertTrue(self.file.exists())
        work = self.prepare_batch()
        self.assertEqual((work / "sentry_files").read_text(), self.name + "\n")
        (work / "pending.tsv").write_text(self.row(self.name))
        with self.assertRaises(ValueError):
            inventory.complete(work)
        self.assertEqual(self.verified.read_bytes(), b"")
        self.assertEqual(self.previous.read_bytes(), b"")

    def test_changed_destination_rejects_in_flight_history(self):
        work = self.prepare_batch()
        (work / "pending.tsv").write_text(self.row(self.name))
        os.environ["SHARE_NAME"] = "/new"
        with self.assertRaises(ValueError):
            inventory.complete(work)
        self.destination.write_text(inventory.destination_id() + "\n")
        with self.assertRaises(ValueError):
            inventory.complete(work)

    def test_interrupted_reset_does_not_rebind_old_verification(self):
        self.previous.write_text(self.name + "\n")
        write = inventory.write_lines

        def interrupt(path, *args, **kwargs):
            if path == self.verified:
                raise OSError
            write(path, *args, **kwargs)

        with patch.dict(os.environ, SHARE_NAME="/other"), patch.object(inventory, "write_lines", interrupt):
            with self.assertRaises(OSError):
                self.prepare_batch()
        self.assertEqual(self.verified.read_text(), self.row(self.name))
        with patch.object(inventory, "free_bytes", return_value=0):
            inventory.cleanup(self.camera)
        self.assertTrue(self.file.exists())
        self.assertEqual((self.prepare_batch() / "sentry_files").read_text(), self.name + "\n")
        self.assertEqual(self.verified.read_bytes(), b"")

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


class ArchiveReserveTests(unittest.TestCase):
    def test_valid_space_and_unknown_or_low_reserve(self):
        usage = SimpleNamespace(f_bfree=12000000, f_frsize=4096, f_blocks=16000000)
        with patch.object(os, "statvfs", return_value=usage, create=True):
            self.assertEqual(inventory.backing_space(),
                             (12000000 * 4096, 10737418240 + 16000000 * 4096 // 33))
            self.assertTrue(inventory.can_transfer())
            for available in (50, -1, 16000001):
                usage.f_bfree = available
                self.assertFalse(inventory.can_transfer())
            usage.f_blocks, usage.f_bfree = 2**62, 12000000
            self.assertFalse(inventory.can_transfer())
        with patch.object(os, "statvfs", side_effect=OSError, create=True), \
                patch.object(inventory.subprocess, "Popen") as launch:
            self.assertEqual(inventory.guarded_transfer([]), 79)
            launch.assert_not_called()

    @unittest.skipUnless(os.name == "posix", "Linux process groups")
    def test_guard_stops_only_its_transfer_on_low_space(self):
        with patch.object(inventory, "can_transfer", side_effect=[True, True, False]), \
                patch.object(inventory.subprocess, "Popen") as launch, \
                patch.object(inventory.os, "killpg") as stop, patch.object(inventory.time, "sleep"):
            worker = launch.return_value.__enter__.return_value
            worker.pid = 999
            worker.wait.side_effect = [inventory.subprocess.TimeoutExpired("transfer", 10),
                                       inventory.subprocess.TimeoutExpired("transfer", 10), -15]
            self.assertEqual(inventory.guarded_transfer(["literal path"]), 79)
            launch.assert_called_once_with(["/root/bin/archive-clips.sh", "literal path"],
                                           start_new_session=True)
            self.assertEqual([c.args for c in stop.call_args_list],
                             [(999, inventory.signal.SIGTERM), (999, inventory.signal.SIGKILL)])
            self.assertEqual(worker.wait.call_count, 3)

    def test_success_and_backend_errors_pass_through(self):
        with patch.object(inventory, "can_transfer", return_value=True), \
                patch.object(inventory.subprocess, "Popen") as launch:
            for code in (0, 74):
                launch.return_value.__enter__.return_value.wait.return_value = code
                self.assertEqual(inventory.guarded_transfer([]), code)


if __name__ == "__main__":
    unittest.main()
