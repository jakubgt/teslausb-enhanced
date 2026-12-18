#!/bin/bash -eu

set -eu

BASH_BIN="${BASH_BIN:-$BASH}"
readonly BASH_BIN

TEST_DIR=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
readonly TEST_DIR
REPO_ROOT=$(dirname "$TEST_DIR")
readonly REPO_ROOT
TEST_TMP=$(mktemp -d)
readonly TEST_TMP
trap 'rm -rf "$TEST_TMP"' EXIT

function fail {
  echo "FAIL: $*" >&2
  exit 1
}

function assert_equal {
  if [ "$1" != "$2" ]
  then
    printf 'FAIL: expected <%s>, got <%s>\n' "$1" "$2" >&2
    exit 1
  fi
}

fakebin="$TEST_TMP/bin"
backingfiles="$TEST_TMP/backingfiles"
mkdir -p "$fakebin" "$backingfiles"

printf '%s\n' '#!/bin/sh' 'printf "%s\n" 2048' > "$fakebin/sfdisk"
# The expansion is intentionally deferred to the generated helper.
# shellcheck disable=SC2016
printf '%s\n' '#!/bin/sh' 'printf "%s\n" "${FAKE_FSTYPE:-ext4}"' > "$fakebin/blkid"
chmod +x "$fakebin/sfdisk" "$fakebin/blkid"

image="$TEST_TMP/image.bin"
touch "$image"
actual=$(FAKE_FSTYPE=ext4 PATH="$fakebin:$PATH" "$BASH_BIN" -eu "$REPO_ROOT/run/mountoptsforimage" "$image")
assert_equal "ext4 offset=1048576,time_offset=-420" "$actual"

helper="$TEST_TMP/mountoptsforimage"
printf '%s\n' '#!/bin/sh' 'printf "%s\n" "vfat utf8,umask=000,offset=1048576,time_offset=-420"' > "$helper"
chmod +x "$helper"

truncate -s 2M "$backingfiles/music_disk.bin"
actual=$(BACKINGFILES_ROOT="$backingfiles" MOUNTOPTSFORIMAGE="$helper" sh "$REPO_ROOT/run/auto.www" Music)
expected="-fstype=vfat,rw,utf8,umask=000,offset=1048576,time_offset=-420 :$backingfiles/music_disk.bin"
assert_equal "$expected" "$actual"
assert_equal "$expected" "$(cat "$backingfiles/music_disk.bin.opts")"

# An interrupted write to the web map is recoverable as well.
: > "$backingfiles/music_disk.bin.opts"
actual=$(BACKINGFILES_ROOT="$backingfiles" MOUNTOPTSFORIMAGE="$helper" sh "$REPO_ROOT/run/auto.www" Music)
assert_equal "$expected" "$actual"
assert_equal "$expected" "$(cat "$backingfiles/music_disk.bin.opts")"

# A cached value must remain usable without invoking the helper again.
printf '%s\n' '#!/bin/sh' 'exit 1' > "$helper"
actual=$(BACKINGFILES_ROOT="$backingfiles" MOUNTOPTSFORIMAGE="$helper" sh "$REPO_ROOT/run/auto.www" Music)
assert_equal "$expected" "$actual"

# A failed helper must not leave behind a permanent or partial cache file.
rm "$backingfiles/music_disk.bin.opts"
if BACKINGFILES_ROOT="$backingfiles" MOUNTOPTSFORIMAGE="$helper" sh "$REPO_ROOT/run/auto.www" Music
then
  fail "auto.www accepted a failed mountoptsforimage invocation"
fi
[ ! -e "$backingfiles/music_disk.bin.opts" ] || fail "auto.www left an invalid cache file"
if compgen -G "$backingfiles/music_disk.bin.opts.tmp.*" > /dev/null
then
  fail "auto.www left a temporary cache file"
fi

printf '%s\n' '#!/bin/sh' 'printf "%s\n" "vfat utf8,umask=000,offset=1048576,time_offset=-420"' > "$helper"
snapdir="$backingfiles/snapshots/snap-000001"
snapshot_mount_root="$TEST_TMP/snapshot-mounts"
mkdir -p "$snapdir/mnt" "$snapshot_mount_root"
truncate -s 2M "$snapdir/snap.bin"
actual=$(BACKINGFILES_ROOT="$backingfiles" SNAPSHOT_MOUNT_ROOT="$snapshot_mount_root" MOUNTOPTSFORIMAGE="$helper" sh "$REPO_ROOT/run/auto.teslausb" snap-000001)
expected="-fstype=vfat,ro,utf8,umask=000,offset=1048576,time_offset=-420 :$snapdir/snap.bin"
assert_equal "$expected" "$actual"
assert_equal "$expected" "$(cat "$snapdir/snap.bin.opts")"
[ -L "$snapdir/mnt" ] || fail "auto.teslausb did not convert the mountpoint to a symlink"
assert_equal "$snapshot_mount_root/snap-000001" "$(readlink "$snapdir/mnt")"

cache="$snapdir/snap.bin.opts"
function lookup {
  BACKINGFILES_ROOT="$backingfiles" SNAPSHOT_MOUNT_ROOT="$snapshot_mount_root" \
    MOUNTOPTSFORIMAGE="$helper" RELEASE_SNAPSHOT="$fakebin/release" \
    sh "$REPO_ROOT/run/auto.teslausb" "$@"
}

function expect_failure {
  if lookup "$@" > "$TEST_TMP/result"
  then
    fail "unexpected successful lookup of $*"
  fi
  [ ! -s "$TEST_TMP/result" ] || fail "failed lookup printed a map entry"
}

function expect_repair {
  assert_equal "$expected" "$(lookup snap-000001)"
  printf '%s\n' "$expected" | cmp - "$cache" || fail "bad map was not replaced"
}

# Interrupted snapshots may have no convenience link and two empty sidecars.
rm "$snapdir/mnt"
: > "$snapdir/snap.bin.toc_"
: > "$cache"
expect_repair
[[ -f "$snapdir/snap.bin.toc_" && ! -s "$snapdir/snap.bin.toc_" ]] || fail "lookup changed the partial index"
printf '%s' "$expected" > "$cache" # missing final newline
expect_repair
printf '%s\n' "$expected" 'another entry' > "$cache"
expect_repair
printf '%s\0\n' "$expected" > "$cache"
expect_repair
for invalid in \
  "${expected%,*}" \
  "${expected/,ro,/,rw,}" \
  "${expected/utf8/utf8,exec}" \
  "${expected/1048576/513}" \
  "${expected/1048576/2097152}" \
  "${expected/snap-000001/snap-000002}"
do
  printf '%s\n' "$invalid" > "$cache"
  expect_repair
done

printf '%s\n' '#!/bin/sh' 'exit 1' > "$helper"
for legacy in \
  "vfat,ro,utf8,noauto,users,umask=000,offset=1048576" \
  "exfat,ro,umask=000,offset=1048576" \
  "exfat,ro,umask=000,offset=1048576,time_offset=330" \
  "vfat,ro,utf8,umask=000,offset=1048576,time_offset=-480"
do
  entry="-fstype=$legacy :$snapdir/snap.bin"
  printf '%s\n' "$entry" > "$cache"
  assert_equal "$entry" "$(lookup snap-000001)"
done

# Neither a failed probe nor a failed write may emit a map or replace the
# previous file. An untrusted path cannot be smuggled in by a probe either.
printf 'truncated\n' > "$cache"
expect_failure snap-000001
printf '%s\n' '#!/bin/sh' 'echo "vfat utf8,umask=000,offset=1048576 :/other"' > "$helper"
expect_failure snap-000001
printf '%s\n' '#!/bin/sh' 'echo "vfat utf8,umask=000,offset=1048576,time_offset=-420"' > "$helper"
printf '%s\n' '#!/bin/sh' 'exit 1' > "$fakebin/sync"
chmod +x "$fakebin/sync"
PATH="$fakebin:$PATH" expect_failure snap-000001
assert_equal "truncated" "$(cat "$cache")"
if compgen -G "$cache.tmp.*" > /dev/null
then
  fail "failed update left a temporary map file"
fi
expect_repair

# A lookup may not release a missing image or follow a link to other data.
printf '%s\n' '#!/bin/sh' "touch '$TEST_TMP/released'" > "$fakebin/release"
chmod +x "$fakebin/release"
expect_failure snap-000001 extra
expect_failure snap-000001/../snap-000001
expect_failure snap-000002
ln -s "$snapdir" "$backingfiles/snapshots/snap-000003"
expect_failure snap-000003
rm "$cache"
ln -s "$snapdir/snap.bin" "$cache"
expect_failure snap-000001
[ -L "$cache" ] || fail "lookup changed a symlink"
[ ! -e "$TEST_TMP/released" ] || fail "lookup tried to release a snapshot"
[ "$(stat -c %s "$snapdir/snap.bin")" = 2097152 ] || fail "lookup changed the image"

echo "mount helper tests passed"
