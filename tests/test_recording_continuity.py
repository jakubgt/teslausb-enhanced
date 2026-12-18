"""No live USB, recordings or privileged commands are used in these tests."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    return helper


watch = load(ROOT / "run/recording-watchdog.py")
recovery = load(ROOT / "run/preserve-recovery.py")
health = load(ROOT / "teslausb-www/html/cgi-bin/maintenance.py")


class WatchdogTests(unittest.TestCase):
    def test_writes_need_two_live_readings_and_one_worker_identity(self):
        monitor = watch.Monitor()
        self.assertIsNone(monitor.observe(("42", "10", 100), 1)["last_write"])
        self.assertIsNone(monitor.observe(("42", "11", 200), 11)["last_write"])
        self.assertEqual(monitor.observe(("42", "11", 201), 21)["last_write"], 21)
        self.assertEqual(monitor.observe(("42", "11", 201), 31)["last_write"], 21)
        self.assertFalse(monitor.observe(None, 41)["observing"])
        self.assertEqual(monitor.observe(("42", "11", 400), 51)["last_write"], 21)
        self.assertEqual(monitor.observe(("42", "11", 800), 151)["last_write"], 21)

    def test_multiple_workers_are_ambiguous(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = Path(tmp)
            for pid in ("41", "42"):
                folder = proc / pid
                folder.mkdir()
                (folder / "comm").write_text("file-storage\n")
                (folder / "stat").write_text(pid + " (file-storage) S " + "0 " * 18 + "5432 0")
                (folder / "io").write_text("read_bytes: 0\nwrite_bytes: 100\n")
                observed = watch.counter(proc)
                if pid == "41":
                    self.assertEqual(observed, ("41", "5432", 100))
                else:
                    self.assertIsNone(observed)

    def test_host_and_camera_lun_must_both_be_ready(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / "usb.controller/state"
            state.parent.mkdir()
            (root / "UDC").write_text("usb.controller\n")
            lun = root / "configs/c.1/mass_storage.0/lun.0/file"
            lun.parent.mkdir(parents=True)
            lun.write_text("/backingfiles/cam_disk.bin\n")
            state.write_text("configured\n")
            self.assertTrue(watch.connected(root, root))
            state.write_text("suspended")
            self.assertFalse(watch.connected(root, root))
            state.write_text("configured")
            lun.write_text("/backingfiles/music_disk.bin")
            self.assertFalse(watch.connected(root, root))

    def test_unconfigured_host_and_failed_counter_are_distinct(self):
        with patch.object(watch, "connected", return_value=False), patch.object(watch, "counter") as read:
            self.assertEqual(watch.read_sample(), (False, None))
            read.assert_not_called()
        with patch.object(watch, "connected", side_effect=OSError("private state")):
            self.assertEqual(watch.read_sample(), (None, None))
        with patch.object(watch, "connected", return_value=True), patch.object(
                watch, "counter", side_effect=KeyError("private data")):
            self.assertEqual(watch.read_sample(), (True, None))

        monitor = watch.Monitor(watch.ActivityLog())
        with patch("builtins.print") as output:
            for index, configured in enumerate((False, False, None, True, True)):
                monitor.observe(None, index * 10, configured)
        self.assertEqual([entry.args[0] for entry in output.call_args_list], [
            "USB writes uptime=0s host=unconfigured writer=inactive",
            "USB writes uptime=20s host=unknown writer=unavailable",
            "USB writes uptime=30s host=configured writer=unavailable",
        ])
        self.assertTrue(all(entry.kwargs.get("flush") for entry in output.call_args_list))

    def test_meaningful_writes_and_quiet_period_preserve_ram_health(self):
        monitor = watch.Monitor(watch.ActivityLog())
        worker = ("private-pid", "private-start")
        amount = 50000000
        with contextlib.redirect_stdout(io.StringIO()) as output:
            monitor.observe((*worker, amount), 0)
            amount += 4096
            sample = monitor.observe((*worker, amount), 10)
            self.assertEqual(sample, {"observed": 10, "last_write": 10, "observing": True})
            self.assertNotIn("writer=active", output.getvalue())
            for now in (20, 30):
                amount += watch.ACTIVITY_BYTES
                monitor.observe((*worker, amount), now)
            for now in range(40, 160, 10):
                monitor.observe((*worker, amount), now)
            monitor.observe((*worker, amount + watch.ACTIVITY_BYTES), 160)
        lines = output.getvalue().splitlines()
        self.assertEqual(len(lines), 4)
        self.assertIn("writer=available", lines[0])
        self.assertIn("uptime=20s host=configured writer=active first_delta_bytes=1048576", lines[1])
        self.assertIn("uptime=150s host=configured writer=quiet", lines[2])
        self.assertIn("uptime=160s host=configured writer=active", lines[3])
        self.assertNotIn("private", output.getvalue())

    def test_five_minute_totals_exclude_resets_gaps_and_unavailable_samples(self):
        monitor = watch.Monitor(watch.ActivityLog())
        with contextlib.redirect_stdout(io.StringIO()) as output:
            monitor.observe(("1", "1", 100), 0)
            monitor.observe(("1", "1", 200), 10)
            monitor.observe(("1", "2", 50000000), 20)
            monitor.observe(("1", "2", 0), 30)
            monitor.observe(("1", "2", 60000000), 70)
            monitor.observe(None, 80)
            monitor.observe(("1", "2", 80000000), 90)
            monitor.observe(("1", "2", 80000040), 100)
            for now in range(110, 610, 10):
                monitor.observe(None, now)
            for now in range(610, 920, 10):
                monitor.observe(None, now, False)
            for now in range(920, 1230, 10):
                monitor.observe(("2", "2", 100000000), now)
        self.assertNotIn("writer=active", output.getvalue())
        summaries = [line for line in output.getvalue().splitlines() if "window=" in line]
        self.assertEqual(len(summaries), 3)
        self.assertIn("window=300s observed=20s delta_bytes=140", summaries[0])
        self.assertIn("window=300s observed=0s delta_bytes=unknown", summaries[1])
        self.assertIn("writer=quiet window=300s observed=300s delta_bytes=0", summaries[2])

    def test_flapping_is_limited_and_log_errors_do_not_break_observation(self):
        monitor = watch.Monitor(watch.ActivityLog())
        with contextlib.redirect_stdout(io.StringIO()) as output:
            for now in range(0, 60, 10):
                monitor.observe(None, now, now % 20 == 0)
            self.assertEqual(len(output.getvalue().splitlines()), 2)
            monitor.observe(None, 60, True)
            self.assertEqual(len(output.getvalue().splitlines()), 3)
        with patch("builtins.print", side_effect=BrokenPipeError):
            monitor.observe(("1", "1", 0), 70)
            result = monitor.observe(("1", "1", watch.ACTIVITY_BYTES), 80)
        self.assertEqual(result["last_write"], 80)

    def activity(self, observed, last, service=b"active", observing=True):
        data = {"observed": observed, "last_write": last, "observing": observing}
        reader = SimpleNamespace(directory=lambda _: contextlib.nullcontext(5),
                                 regular_info=lambda *_: None,
                                 small_file=lambda *_: json.dumps(data).encode())
        with patch.object(health.subprocess, "run", return_value=SimpleNamespace(
                returncode=0, stdout=service)), patch.object(health.time, "monotonic", return_value=300):
            result = health.recording_health(reader)
        self.assertTrue(health.valid_health({**health.health_defaults(), "recording": result}))
        return result

    def test_recent_quiet_missing_and_stopped_are_independent(self):
        self.assertEqual(self.activity(298, 292)["state"], "recent")
        self.assertEqual(self.activity(298, 100)["state"], "quiet")
        self.assertEqual(self.activity(298, None)["state"], "unknown")
        self.assertTrue(self.activity(298, None)["snapshot_deferred"])
        self.assertFalse(self.activity(298, 297, observing=False)["available"])
        self.assertEqual(self.activity(298, 100, b"inactive")["service"], "stopped")
        self.assertEqual(self.activity(298, 100, b"failed")["state"], "unavailable")
        for sample in [(220, 210), (301, 299), (298, 299), (298, -1), (True, 1)]:
            self.assertFalse(self.activity(*sample)["available"])


@unittest.skipUnless(os.name == "posix", "Linux descriptor and locking semantics")
class RecoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.camera = Path(temp.name) / "cam"
        self.camera.mkdir()
        self.backing = self.camera.parent / "backing"
        self.backing.mkdir()
        self.store = self.backing / recovery.STORE
        self.fragment = self.camera / "FSCK0001.REC"
        self.fragment.write_bytes(b"sample fragment")
        usage = patch.object(os, "statvfs", return_value=SimpleNamespace(
            f_blocks=20000000, f_bavail=16000000, f_frsize=4096))
        usage.start()
        self.addCleanup(usage.stop)

    def test_bounded_copy_and_explicit_export_discard(self):
        hidden = self.camera / "TeslaCam/EncryptedClips"
        hidden.mkdir(parents=True)
        (hidden / "FSCK0002.REC").write_bytes(b"hidden")
        (self.camera / "link~1.MP4").symlink_to(self.fragment)
        (self.camera / "event.mp4").write_bytes(b"metadata")
        (self.camera / "valid.mp4").write_bytes(b"x" * 100000)
        self.assertEqual(recovery.preserve(self.camera, self.backing), (2, 0))
        self.assertFalse(self.fragment.exists())
        self.assertTrue((hidden / "FSCK0002.REC").is_file())
        self.assertTrue((self.camera / "event.mp4").is_file())
        self.assertTrue((self.camera / "valid.mp4").is_file())
        recovery.preserve(self.camera, self.backing)
        self.assertEqual(len(list(self.store.iterdir())), 2)
        saved = next(self.store.glob("*.rec"))
        output = SimpleNamespace(buffer=io.BytesIO(), isatty=lambda: False)
        with recovery.vault(self.backing) as (folder, fd):
            with patch.object(recovery.sys, "stdout", output):
                recovery.operator(folder, fd, "export", saved.name)
            self.assertEqual(output.buffer.getvalue(), b"sample fragment")
            with self.assertRaises(ValueError):
                recovery.operator(folder, fd, "discard", "../not-a-recovery-id")
            recovery.operator(folder, fd, "discard", saved.name)
        self.assertFalse(saved.exists())

    def test_startup_timeout_keeps_the_fragment(self):
        with patch.object(recovery.time, "monotonic", side_effect=[0, 1, 1, 2]):
            with self.assertRaises(TimeoutError):
                recovery.preserve(self.camera, self.backing, startup=True)
        self.assertEqual(self.fragment.read_bytes(), b"sample fragment")
        self.assertEqual(list(self.store.iterdir()), [])

    def test_failed_durability_preserves_input(self):
        with patch.object(os, "fsync", side_effect=[None, OSError("storage failed")]):
            with self.assertRaises(OSError):
                recovery.preserve(self.camera, self.backing)
        self.assertEqual(self.fragment.read_bytes(), b"sample fragment")

    def test_no_room_never_removes_original(self):
        with patch.object(os, "statvfs", return_value=SimpleNamespace(
                f_blocks=10000000, f_bavail=1, f_frsize=4096)):
            self.assertEqual(recovery.preserve(self.camera, self.backing), (0, 1))
        self.assertTrue(self.fragment.is_file())
        self.assertFalse(list(self.store.iterdir()))

    def test_tampered_destination_never_overwritten_or_removed(self):
        self.store.mkdir(mode=0o700)
        member = self.store / (recovery.hashlib.sha256(self.fragment.read_bytes()).hexdigest() + ".rec")
        member.write_bytes(b"other data")
        member.chmod(0o600)
        with self.assertRaises(OSError):
            recovery.preserve(self.camera, self.backing)
        self.assertTrue(self.fragment.is_file())
        self.assertEqual(member.read_bytes(), b"other data")
