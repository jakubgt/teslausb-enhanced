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
SUMMARY_INTERVAL = 300
STATE_COOLDOWN = 60
ACTIVITY_TIMEOUT = 120
# Ignore small filesystem updates for activity logs. Even a large write is
# only USB traffic, not evidence that the car saved a playable clip.
ACTIVITY_BYTES = 1024 * 1024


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


def read_sample():
    try:
        configured = connected()
    except (OSError, ValueError):
        return None, None
    if not configured:
        return False, None
    try:
        return True, counter()
    except (OSError, IndexError, ValueError, KeyError):
        return True, None


def log(now, message):
    try:
        print(f"USB writes uptime={int(now)}s {message}", flush=True)
    except OSError:
        # A stopped log reader must not stop the RAM health updates.
        pass


class ActivityLog:
    """Report transitions and bounded totals, never paths or worker IDs."""

    def __init__(self):
        self.reported = None
        self.next_report = {}
        self.window = None
        self.baseline = None
        self.last_activity = None

    def start_window(self, now):
        self.window = now
        self.measured = 0
        self.written = 0

    def observe(self, configured, available, delta, elapsed, now):
        detail = ""
        if delta is None:
            self.baseline = now
            self.last_activity = None
        if not configured:
            self.window = None
            state = ("host=unconfigured writer=inactive" if configured is False
                     else "host=unknown writer=unavailable")
        else:
            if self.window is None:
                self.start_window(now)
            if delta is not None:
                self.written += delta
                self.measured += elapsed
                if delta >= ACTIVITY_BYTES:
                    if self.last_activity is None or now - self.last_activity >= ACTIVITY_TIMEOUT:
                        self.first_write = f" first_delta_bytes={delta} first_uptime={int(now)}s"
                    self.last_activity = now
            if not available:
                writer = "unavailable"
            elif self.last_activity is not None and now - self.last_activity < ACTIVITY_TIMEOUT:
                writer = "active"
                detail = self.first_write
            elif now - self.baseline >= ACTIVITY_TIMEOUT:
                writer = "quiet"
            else:
                writer = "available"
            state = f"host=configured writer={writer}"

        # Emit new states promptly, but cap repeated flapping. Recheck any
        # suppressed transition on the next poll so a final state isn't lost.
        if state != self.reported and now >= self.next_report.get(state, 0):
            log(now, state + detail)
            self.reported = state
            self.next_report[state] = now + STATE_COOLDOWN

        if self.window is not None and now - self.window >= SUMMARY_INTERVAL:
            total = self.written if self.measured else "unknown"
            log(now, f"{state} window={int(now - self.window)}s "
                     f"observed={int(self.measured)}s delta_bytes={total}")
            self.start_window(now)


class Monitor:
    def __init__(self, activity=None):
        self.previous = None
        self.last_write = None
        self.last_sample = None
        self.activity = activity

    def observe(self, sample, now, configured=True):
        elapsed = now - self.last_sample if self.last_sample is not None else 0
        delta = None
        if (sample is not None and self.previous is not None
                and sample[:2] == self.previous[:2] and sample[2] >= self.previous[2]
                and 0 < elapsed <= INTERVAL * 3):
            delta = sample[2] - self.previous[2]
            if delta > 0:
                self.last_write = now
        if self.activity is not None:
            self.activity.observe(configured, sample is not None, delta, elapsed, now)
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
    monitor = Monitor(ActivityLog())
    while True:
        configured, sample = read_sample()
        try:
            publish(monitor.observe(sample, time.monotonic(), configured))
        except OSError:
            # Health rejects stale samples and reports observation unavailable.
            pass
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
