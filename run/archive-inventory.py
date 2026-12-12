#!/usr/bin/python3
"""Inventory snapshot links and retain evidence for verified camera cleanup.

Only destination-bound history can suppress duplicate transfers. The path list
never authorizes deletion. Only fully verified archive batches populate the separate
digest history. Never scan or open the live camera until the caller has
disconnected USB and mounted it for maintenance.
"""

import hashlib
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import tempfile
import time


INDEX = Path("/mutable/TeslaCam")
PREVIOUS = Path("/mutable/sentry_files_archived")
VERIFIED = Path("/mutable/teslausb/archive-verified.tsv")
DESTINATION = VERIFIED.with_name("archive-destination.sha256")
TARGET_FIELDS = {
    "cifs": ("ARCHIVE_SERVER", "SHARE_NAME", "SHARE_USER"),
    "nfs": ("ARCHIVE_SERVER", "SHARE_NAME"),
    "rsync": ("RSYNC_SERVER", "RSYNC_USER", "RSYNC_PATH"),
    "rclone": ("RCLONE_DRIVE", "RCLONE_PATH"),
}
GROUPS = ("SavedClips", "SentryClips", "TeslaTrackMode", "RecentClips")
RESERVE = 20_000_000_000
MAX_FILE = 32 * 1024 * 1024
CAMERA_IMAGE = Path("/backingfiles/cam_disk.bin")
LOW_RESERVE = 79


def backing_space():
    usage = os.statvfs(CAMERA_IMAGE)
    count, unit, total = usage.f_bfree, usage.f_frsize, usage.f_blocks
    if not (0 <= count <= total and total > 0 and unit > 0 and total * unit < 2**63):
        raise ValueError("invalid backing space")
    return count * unit, 10737418240 + total * unit // 33


def can_transfer():
    try:
        free, reserve = backing_space()
        return free >= reserve
    except (OSError, ValueError):
        return False


def guarded_transfer(arguments):
    # A startup transfer may run while the car is writing. Yield the archive
    # lock to rotation before an upload or verification consumes the reserve.
    if not can_transfer():
        return LOW_RESERVE
    with subprocess.Popen(["/root/bin/archive-clips.sh", *arguments],
                          start_new_session=True) as child:
        while True:
            try:
                return child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                if can_transfer():
                    continue
            # Only this transfer's new process group. Do not reap the leader
            # until all its descendants have received the stop request.
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(child.pid, sig)
                except ProcessLookupError:
                    break
                if sig == signal.SIGTERM:
                    time.sleep(2)
            child.wait()
            return LOW_RESERVE


def checked_name(name):
    if (not name or name.startswith(("#", ";")) or name != name.strip()
            or any(c in name for c in "\r\t\n\0\\")
            or any(part in ("", ".", "..") for part in name.split("/"))):
        raise ValueError("invalid archive entry")
    return name


def protected(name):
    return any(part.casefold() == "encryptedclips" for part in name.split("/"))


def read_lines(path, optional=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        if optional:
            return []
        raise
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_FILE
            or info.st_mode & 0o022 or info.st_uid != os.geteuid()):
        raise ValueError("untrusted archive list")
    data = path.read_bytes()
    if len(data) != info.st_size or (data and not data.endswith(b"\n")):
        raise ValueError("incomplete archive list")
    return data.decode("utf-8").split("\n")[:-1]


def sync_directory(path):
    directory = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def write_lines(path, lines, *, force=False):
    data = "".join(line + "\n" for line in lines).encode("utf-8")
    if len(data) > MAX_FILE:
        raise ValueError("oversized archive list")
    if path.is_symlink() or path.parent.resolve(strict=True) != path.parent:
        raise ValueError("unsafe archive state path")
    if not force and path.exists() and path.read_bytes() == data:
        return
    fd, temp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temp, path)
        sync_directory(path.parent)
    finally:
        Path(temp).unlink(missing_ok=True)


def destination_id():
    # Only include the configured target, never passwords or command flags.
    # NUL cannot occur in an environment value, even in a path with spaces.
    system = os.environ.get("ARCHIVE_SYSTEM")
    fields = TARGET_FIELDS.get(system)
    if not fields:
        return None
    values = [os.environ.get(field, "") for field in fields]
    if not all(value.strip() for value in values):
        return None
    if system == "cifs":
        values.append(os.environ.get("SHARE_DOMAIN", ""))
    return hashlib.sha256(b"\0".join(map(os.fsencode, [system, *values]))).hexdigest()


def bound_to(target):
    return target is not None and read_lines(DESTINATION, optional=True) == [target]


def bind_history(work):
    target = destination_id()
    if not bound_to(target):
        # The archive loop serializes transfers. Invalidate first and publish
        # the new binding last. Force both resets through directory fsync even
        # after a previous attempt stopped between rename and fsync.
        DESTINATION.parent.mkdir(exist_ok=True)
        write_lines(DESTINATION, [], force=True)
        write_lines(PREVIOUS, [], force=True)
        write_lines(VERIFIED, [], force=True)
        if target is not None:
            write_lines(DESTINATION, [target])
    write_lines(work / "destination", [target] if target else [])


def scan_links(root, prefix=""):
    # scandir propagates partial directory-read failures. Do not mistake one
    # for an empty archive batch, or split a filename on shell whitespace.
    with os.scandir(root) as entries:
        for entry in entries:
            if protected(entry.name):
                continue
            name = checked_name(prefix + entry.name)
            mode = entry.stat(follow_symlinks=False).st_mode
            if stat.S_ISLNK(mode):
                yield name
            elif stat.S_ISDIR(mode):
                yield from scan_links(entry.path, name + "/")


def prepare(work, enabled):
    if not set(enabled).issubset(GROUPS) or INDEX.resolve(strict=True) != INDEX:
        raise ValueError("invalid snapshot inventory")
    current = set()
    with os.scandir(INDEX) as entries:
        for entry in entries:
            if entry.name not in enabled:
                continue
            if not stat.S_ISDIR(entry.stat(follow_symlinks=False).st_mode):
                raise ValueError("invalid snapshot group")
            current.update(scan_links(entry.path, entry.name + "/"))
    bind_history(work)
    previous = current.intersection(read_lines(PREVIOUS, optional=True))
    write_lines(work / "current", sorted(current))
    write_lines(work / "previous", sorted(previous))
    write_lines(work / "sentry_files", sorted(current - previous))


def manifest(path, optional=False):
    entries = {}
    for line in read_lines(path, optional):
        digest, size, name = line.split("\t")
        checked_name(name)
        if (not re.fullmatch("[a-f0-9]{64}", digest) or not re.fullmatch("[0-9]{1,18}", size)
                or name in entries or protected(name)):
            raise ValueError("invalid archive manifest")
        entries[name] = (digest, int(size))
    return entries


def complete(work):
    target = destination_id()
    if not bound_to(target) or read_lines(work / "destination") != [target]:
        raise ValueError("unconfirmed archive destination")
    current = set(read_lines(work / "current"))
    previous = set(read_lines(work / "previous"))
    requested = read_lines(work / "sentry_files")
    pending = manifest(work / "pending.tsv")
    if len(requested) != len(pending) or set(requested) != pending.keys():
        raise ValueError("incomplete archive manifest")
    # Do not let custom hook additions authorize removal of unrelated live files.
    verified = manifest(VERIFIED, optional=True)
    verified.update(pending)
    write_lines(VERIFIED, (f"{verified[name][0]}\t{verified[name][1]}\t{name}"
                           for name in sorted(current.intersection(verified))))
    write_lines(PREVIOUS, sorted(current.intersection(previous.union(pending))))


def live_path(root, name, size):
    group, *parts = checked_name(name).split("/")
    if group not in GROUPS or protected(name) or not parts:
        return None
    leaf = parts[-1]
    if (re.fullmatch(r"FSCK.*\.REC|.*~[0-9]\.MP4", leaf, re.IGNORECASE)
            or (leaf.lower().endswith(".mp4") and size < 100000)):
        return None
    if group == "TeslaTrackMode":
        return root / group / leaf if len(parts) == 1 else None
    if len(parts) != 2:
        return None
    if group == "RecentClips":
        # Index entries include a synthetic date folder and may also point to
        # a saved event. Clean only a byte-identical file in RecentClips.
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", parts[0]) or not leaf.startswith(parts[0]):
            return None
        return root / "TeslaCam" / group / leaf
    return root / "TeslaCam" / group / parts[0] / leaf


def free_bytes(root):
    usage = os.statvfs(root)
    count, unit = usage.f_bfree, usage.f_frsize
    if not 0 <= count <= usage.f_blocks or unit <= 0 or count * unit > 2**63 - 1:
        raise ValueError("invalid camera free space")
    return count * unit


def identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def cleanup(root):
    target = destination_id()
    if not bound_to(target) or free_bytes(root) >= RESERVE:
        return
    device = root.stat().st_dev
    candidates = []
    for name, (digest, size) in manifest(VERIFIED).items():
        path = live_path(root, name, size)
        if path is None:
            continue
        try:
            if path.resolve(strict=True) != path:
                raise ValueError("unexpected camera alias")
            info = path.lstat()
        except FileNotFoundError:
            continue  # The car already rotated it.
        if (info.st_dev != device or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_size != size):
            continue
        candidates.append((info.st_mtime_ns, path, digest, identity(info)))

    # Bound additional offline hash work. A later cycle can continue from
    # the same durable verified history. A failed measurement stops the pass.
    deadline = time.monotonic() + 20
    for _, path, digest, expected in sorted(candidates):
        if time.monotonic() >= deadline or free_bytes(root) >= RESERVE:
            break
        checksum = hashlib.sha256()
        with path.open("rb") as source:
            if identity(os.fstat(source.fileno())) != expected:
                raise ValueError("camera file changed before cleanup")
            for block in iter(lambda: source.read(1024 * 1024), b""):
                if time.monotonic() >= deadline:
                    return
                checksum.update(block)
        if checksum.hexdigest() != digest:
            continue
        if free_bytes(root) >= RESERVE:
            break
        if path.resolve(strict=True) != path or identity(path.lstat()) != expected:
            raise ValueError("camera file changed during cleanup")
        if not bound_to(target):
            raise ValueError("archive destination changed during cleanup")
        path.unlink()


def main(args):
    if args == ["space"]:
        print(*backing_space())
        return
    if args == ["check-reserve"]:
        sys.exit(0 if can_transfer() else LOW_RESERVE)
    if len(args) == 5 and args[0] == "transfer":
        sys.exit(guarded_transfer(args[1:]))
    action, directory, *extra = args
    work = Path(directory)
    if action == "prepare":
        prepare(work, extra)
    elif action == "complete" and not extra:
        complete(work)
    elif action == "cleanup" and not extra and work == Path("/mnt/cam") and os.path.ismount(work):
        cleanup(work)
    else:
        raise ValueError("invalid archive inventory request")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (OSError, RuntimeError, ValueError) as error:
        print(f"Archive inventory stopped ({type(error).__name__})", file=sys.stderr)
        sys.exit(1)
