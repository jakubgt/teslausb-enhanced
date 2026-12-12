#!/usr/bin/python3
"""Observe USB write traffic without touching the exported drive or resetting USB."""
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import time

RUNTIME = Path("/run/teslausb")
GADGET = Path("/sys/kernel/config/usb_gadget/teslausb")
INTERVAL = 10


def connected(gadget=GADGET, controllers=Path("/sys/class/udc")):
    controller = (gadget / "UDC").read_text().strip()
    if not re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9._-]*", controller):
        return False
    lun = gadget / "configs/c.1/mass_storage.0/lun.0/file"
    return (lun.read_text().strip() == "/backingfiles/cam_disk.bin"
            and (controllers / controller / "state").read_text().strip() == "configured")


def counter(proc=Path("/proc")):
    # Re-enumerate after a gadget rebuild. Never interpret a new worker's
    # nonzero cumulative byte count as evidence of a recent write.
    found = None
    for entry in proc.iterdir():
        if not entry.name.isdecimal():
            continue
        try:
            if (entry / "comm").read_text(errors="replace").strip() != "file-storage":
                continue
            if found is not None:
                return None
            start = (entry / "stat").read_text().rsplit(")", 1)[1].split()[19]
            fields = dict(row.split(":", 1) for row in (entry / "io").read_text().splitlines())
            written = int(fields["write_bytes"])
            if written < 0 or not start.isdecimal():
                return None
            found = (entry.name, start, written)
        except FileNotFoundError:
            continue
    return found


class Monitor:
    def __init__(self):
        self.previous = None
        self.last_write = None
        self.last_sample = None

    def observe(self, sample, now):
        if (sample is not None and self.previous is not None
                and sample[:2] == self.previous[:2] and sample[2] > self.previous[2]
                and 0 < now - self.last_sample <= INTERVAL * 3):
            self.last_write = now
        self.previous, self.last_sample = sample, now
        return {"observed": now, "last_write": self.last_write, "observing": sample is not None}


def publish(value, directory=RUNTIME):
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o022:
        raise PermissionError("unsafe runtime directory")
    temporary = tempfile.NamedTemporaryFile(dir=directory, delete=False, mode="w", encoding="ascii")
    try:
        with temporary:
            json.dump(value, temporary, allow_nan=False)
        os.replace(temporary.name, directory / "usb-writes.json")
    finally:
        Path(temporary.name).unlink(missing_ok=True)


def main():
    monitor = Monitor()
    while True:
        try:
            sample = counter() if connected() else None
        except (OSError, IndexError, ValueError, KeyError):
            sample = None
        try:
            publish(monitor.observe(sample, time.monotonic()))
        except OSError:
            # Health rejects stale samples and reports observation unavailable.
            pass
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
