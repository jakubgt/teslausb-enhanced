"""Exercise the actual source verifier and drive guards without real devices."""
import hashlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SETUP = (ROOT / "setup/pi/setup-teslausb").read_text()
DRIVES = (ROOT / "setup/pi/create-backingfiles.sh").read_text()
PARTITIONS = (ROOT / "setup/pi/create-backingfiles-partition.sh").read_text()


def function(script, name):
    return "function " + name + script.split("function " + name, 1)[1].split("\n}", 1)[0] + "\n}\n"


class EnhancedSourceTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.archive = Path(folder.name) / "source.tar.gz"
        self.destination = Path(folder.name) / "verified"

    def bundle(self, prefix="teslausb-enhanced-2.1.1", extra=None):
        with tarfile.open(self.archive, "w:gz") as archive:
            for path in ("VERSION", "setup/pi/setup-teslausb", "setup/pi/envsetup.sh",
                         "setup/pi/transactional-upgrade.sh", "run/archiveloop",
                         "pi-gen-sources/00-teslausb-tweaks/files/teslausb-config-loader.sh",
                         "pi-gen-sources/00-teslausb-tweaks/files/teslausb_config.py",
                         "teslausb-www/html/modern/index.html", "README.md"):
                archive.add(ROOT / path, arcname=f"{prefix}/{path}")
            if extra:
                archive.addfile(extra, io.BytesIO(b""))
        return hashlib.sha256(self.archive.read_bytes()).hexdigest()

    def verify(self, digest):
        verifier = SETUP.split("<<'PY' || return 1\n", 1)[1].split("\nPY\n", 1)[0]
        # The Pi uses POSIX-only open flags. Windows developers can still
        # exercise the same digest, validation and extraction logic.
        if os.name == "nt":
            verifier = "import os\nos.O_NOFOLLOW = 0\nos.O_NONBLOCK = os.O_BINARY\n" + verifier
        return subprocess.run([sys.executable, "-I", "-", self.archive, digest, self.destination],
                              input=verifier, capture_output=True, text=True, timeout=10)

    def test_matching_digest_and_only_runtime_paths(self):
        result = self.verify(self.bundle().upper())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.destination / "setup/pi/setup-teslausb").read_bytes(),
                         (ROOT / "setup/pi/setup-teslausb").read_bytes())
        self.assertFalse((self.destination / "README.md").exists())

    def test_wrong_digest_prevents_any_extraction(self):
        self.bundle()
        result = self.verify("a" * 64)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("SHA-256 mismatch", result.stderr)
        self.assertFalse(self.destination.exists())

    def test_upstream_archive_rejected_even_with_matching_digest(self):
        self.assertNotEqual(self.verify(self.bundle("teslausb-main-dev")).returncode, 0)

    def test_symlinks_and_traversal_rejected(self):
        entry = tarfile.TarInfo("teslausb-enhanced-2.1.1/setup/link")
        entry.type = tarfile.SYMTYPE
        entry.linkname = "../../elsewhere"
        self.assertNotEqual(self.verify(self.bundle(extra=entry)).returncode, 0)
        self.destination = self.destination.with_name("second")
        entry = tarfile.TarInfo("teslausb-enhanced-2.1.1/setup/../../outside")
        self.assertNotEqual(self.verify(self.bundle(extra=entry)).returncode, 0)
        self.assertFalse((self.archive.parent / "outside").exists())


@unittest.skipUnless(os.name == "posix" and shutil.which("bash"), "requires Linux Bash")
class GuardTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.drive = self.root / "cam_disk.bin"

    def shell(self, body, *args):
        return subprocess.run(["bash", "-euc", body, "guard", *args], cwd=self.root,
                              capture_output=True, stdin=subprocess.DEVNULL, text=True, timeout=10)

    def test_upgrade_needs_both_explicit_arguments(self):
        script = function(SETUP, "prepare_enhanced_source") + 'prepare_enhanced_source "$@"'
        for args in ([], ["/tmp/ignored"], ["/tmp/ignored", "invalid"], ["relative", "a" * 64]):
            result = self.shell(script, *args)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("TRUSTED_SHA256", result.stderr)

    def test_unattended_setup_never_recreates_or_deletes_existing_data(self):
        script = "declare -A approved_images=()\nlog_progress() { echo \"$*\"; }\n"
        for name in ("approve_image_change", "image_matches_params", "image_size_kb", "closeenough"):
            script += function(DRIVES, name)
        script += 'approve_image_change "$1" "$2"'
        self.assertEqual(self.shell(script, self.drive, "40960").returncode, 0)
        with self.drive.open("wb") as stream:
            stream.write(b"recording")
            stream.truncate(20 * 1024 * 1024)
        self.assertEqual(self.shell(script, self.drive, "20480").returncode, 0)
        for size in ("40960", "0"):
            result = self.shell(script, self.drive, size)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("would erase", result.stdout)
        self.assertEqual(self.drive.stat().st_size, 20 * 1024 * 1024)
        with self.drive.open("rb") as stream:
            self.assertEqual(stream.read(9), b"recording")
        link = self.root / "music_disk.bin"
        link.symlink_to(self.drive)
        self.assertNotEqual(self.shell(script, link, "20480").returncode, 0)

    def test_only_unmounted_blank_external_disk_passes(self):
        script = function(PARTITIONS, "require_blank_external_disk").replace(
            "/teslausb/TESLAUSB_SETUP_FINISHED", "./finished")
        script += """
log_progress() { :; }
wipefs() { [ "$signature" != error ] || return 1; echo "$signature"; }
lsblk() { [ "$fixture_devices" != error ] || return 1; echo "$fixture_devices"; }
signature=$1 fixture_devices=$2 TESLAUSB_TRANSACTIONAL_UPGRADE=$3
require_blank_external_disk fixture
"""
        blank = self.shell(script, "", "disk ", "0")
        self.assertEqual(blank.returncode, 0, blank.stderr)
        for args in (("xfs", "disk", "0"), ("", "disk\npart", "0"),
                     ("", "disk /mounted", "0"), ("error", "disk", "0"),
                     ("", "error", "0"), ("", "disk", "1")):
            self.assertNotEqual(self.shell(script, *args).returncode, 0, args)

    def test_failed_detach_and_unknown_loop_state_fail_closed(self):
        # Replace all absolute paths before exercising the real guard. No
        # traffic to systemd, configfs, loop devices or privileged helpers.
        script = function(DRIVES, "release_all_images").replace("/run/teslausb", "./locks")
        script = script.replace("/root/bin/", "./").replace("/sys/module/", "./modules/")
        script += """
systemctl() { echo not-found; }
findmnt() { if [ "$1" = -o ]; then echo ./configfs; else echo /; fi; }
umount() { return 1; }
losetup() { case "$loop" in error) return 1;; busy) echo loop1;; esac; }
loop=$1
CAM_DISK_FILE_NAME=cam_disk.bin MUSIC_DISK_FILE_NAME=music_disk.bin
LIGHTSHOW_DISK_FILE_NAME=lightshow_disk.bin BOOMBOX_DISK_FILE_NAME=boombox_disk.bin
BACKINGFILES_MOUNTPOINT=.
release_all_images
"""
        self.drive.write_bytes(b"recording")
        (self.root / "snapshot_lock.sh").write_text("acquire_snapshot_lock() { :; }\n")
        disable = self.root / "disable_gadget.sh"
        for code, loop in ((0, "clear"), (2, "clear"), (75, "clear"), (0, "error"), (0, "busy")):
            disable.write_text(f"#!/bin/bash\nexit {code}\n")
            disable.chmod(0o700)
            result = self.shell(script, loop)
            self.assertEqual(result.returncode == 0, code in (0, 2) and loop == "clear", result.stderr)
        self.assertEqual(self.drive.read_bytes(), b"recording")
