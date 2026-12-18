#!/usr/bin/python3
"""Preserve repair fragments before startup cleanup. Never run from a web request."""
import argparse
import contextlib
import hashlib
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import time

CAMERA = Path("/mnt/cam")
BACKING = Path("/backingfiles")
STORE = "maintenance-recovery-auto"
MAX_BYTES = 2 * 1024 ** 3
MAX_FILES = 512
MAX_SECONDS = 15
STARTUP_SECONDS = 2
MAX_VISITS = 50000
CHUNK = 1024 ** 2
NAME = re.compile(r"[0-9a-f]{64}\.(?:rec|mp4)\Z")


def eligible(name, size):
    return (name.startswith("FSCK") and name.endswith(".REC")
            or re.search(r"~[0-9]\.MP4\Z", name) is not None
            or name.endswith(".mp4") and size < 100000)


def fingerprint(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def check_time(deadline):
    if time.monotonic() >= deadline:
        raise TimeoutError("recovery paused at startup time limit")


def stream(source, deadline, target=None):
    digest = hashlib.sha256()
    while True:
        check_time(deadline)
        block = source.read(CHUNK)
        if not block:
            return digest.hexdigest()
        if target is not None:
            target.write(block)
        digest.update(block)


def budget(folder):
    space = os.statvfs(folder)
    reserve = 10737418240 + space.f_blocks * space.f_frsize // 33
    available = space.f_bavail * space.f_frsize - reserve
    total = count = 0
    for member in folder.iterdir():
        info = member.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_uid != os.geteuid() or info.st_mode & 0o077):
            raise OSError("unexpected recovery inventory")
        count += 1
        total += info.st_size
        if count >= MAX_FILES:
            return 0
    return min(MAX_BYTES - total, available - 2 * CHUNK)


@contextlib.contextmanager
def vault(backing):
    import fcntl
    folder = backing / STORE
    folder.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(folder, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if (info.st_uid != os.geteuid() or info.st_mode & 0o077
                or info.st_dev != backing.stat().st_dev):
            raise PermissionError("unsafe recovery store")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        parent = os.open(backing, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)
        yield folder, fd
    finally:
        os.close(fd)


def preserve_one(parent, name, before, folder, vault_fd, deadline):
    if before.st_size == 0 or budget(folder) < before.st_size:
        return False
    source_fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    with os.fdopen(source_fd, "rb") as source:
        if fingerprint(os.fstat(source_fd)) != fingerprint(before):
            raise OSError("changed recovery input")
        temporary = tempfile.NamedTemporaryFile(dir=folder, delete=False)
        try:
            with temporary:
                digest = stream(source, deadline, temporary)
                temporary.flush()
                os.fsync(temporary.fileno())
            destination = folder / (digest + (".rec" if name.endswith(".REC") else ".mp4"))
            # A prior interruption may have published a verified copy. Never overwrite it.
            if not destination.exists():
                os.rename(temporary.name, destination)
            os.fsync(vault_fd)
            with os.fdopen(os.open(destination, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as copy:
                copied = os.fstat(copy.fileno())
                if (not stat.S_ISREG(copied.st_mode) or copied.st_size != before.st_size
                        or stream(copy, deadline) != digest):
                    raise OSError("recovery verification failed")
            if (fingerprint(os.fstat(source_fd)) != fingerprint(before)
                    or fingerprint(os.stat(name, dir_fd=parent, follow_symlinks=False)) != fingerprint(before)
                    or fingerprint(destination.lstat()) != fingerprint(copied)):
                raise OSError("recovery file changed")
            # Tiny camera clips can be valid event metadata. Keep them in place.
            if not name.endswith(".mp4"):
                check_time(deadline)
                os.unlink(name, dir_fd=parent)
                os.fsync(parent)
            return True
        finally:
            Path(temporary.name).unlink(missing_ok=True)


def preserve(camera, backing, *, startup=False):
    deadline = time.monotonic() + (STARTUP_SECONDS if startup else MAX_SECONDS)
    visited = saved = pending = 0
    camera_device = camera.stat().st_dev
    with vault(backing) as (folder, vault_fd):
        def stop_on_error(error):
            raise error
        for directory, children, files, parent in os.fwalk(camera, onerror=stop_on_error, follow_symlinks=False):
            check_time(deadline)
            visited += len(children) + len(files)
            if visited > MAX_VISITS:
                raise OSError("recovery scan limit")
            children[:] = [name for name in children if name.casefold() != "encryptedclips"
                           and os.stat(name, dir_fd=parent, follow_symlinks=False).st_dev == camera_device]
            for name in files:
                check_time(deadline)
                if not eligible(name, 0):
                    continue
                info = os.stat(name, dir_fd=parent, follow_symlinks=False)
                if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                        or info.st_dev != camera_device or not eligible(name, info.st_size)):
                    continue
                if preserve_one(parent, name, info, folder, vault_fd, deadline):
                    saved += 1
                else:
                    pending += 1
    return saved, pending


def operator(folder, fd, action, name):
    if action == "list":
        for item in sorted(folder.iterdir()):
            if NAME.fullmatch(item.name) and stat.S_ISREG(item.lstat().st_mode):
                print(item.name, item.stat().st_size)
        return
    if not NAME.fullmatch(name):
        raise ValueError("expected one recovery ID from --list")
    with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), "rb") as source:
        info = os.fstat(source.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.geteuid()
                or info.st_size > MAX_BYTES or info.st_mode & 0o077):
            raise PermissionError("invalid recovery file")
        if action == "export":
            if sys.stdout.isatty():
                raise ValueError("redirect export to a private file")
            if stream(source, float("inf"), sys.stdout.buffer) != name[:64]:
                raise OSError("export hash mismatch")
        elif action == "discard":
            if fingerprint((folder / name).lstat()) != fingerprint(info):
                raise OSError("recovery file changed")
            os.unlink(name, dir_fd=fd)
            os.fsync(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("camera", nargs="?")
    parser.add_argument("--startup", action="store_true", help="limit recovery work before USB export")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--list", action="store_true")
    group.add_argument("--export", metavar="ID")
    group.add_argument("--discard", metavar="ID")
    parser.add_argument("--confirm-discard", action="store_true")
    args = parser.parse_args()
    if os.geteuid() != 0 or BACKING.is_symlink() or not os.path.ismount(BACKING):
        raise PermissionError("recovery requires root and mounted backing storage")
    if args.camera:
        if (args.camera != str(CAMERA) or CAMERA.is_symlink() or not os.path.ismount(CAMERA)
                or args.list or args.export or args.discard or args.confirm_discard):
            parser.error("expected only the mounted camera")
        saved, pending = preserve(CAMERA, BACKING, startup=args.startup)
        if saved or pending:
            print(f"Recovery copies verified: {saved}. Left unprocessed: {pending}.", file=sys.stderr)
        return 1 if pending else 0
    if args.startup or bool(args.discard) != args.confirm_discard or not (args.list or args.export or args.discard):
        parser.error("use --list, --export ID or --discard ID --confirm-discard")
    with vault(BACKING) as (folder, fd):
        operator(folder, fd, "list" if args.list else "export" if args.export else "discard",
                 args.export or args.discard)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError) as error:
        print(f"Recovery stopped ({type(error).__name__}). Review retained files.", file=sys.stderr)
        sys.exit(1)
