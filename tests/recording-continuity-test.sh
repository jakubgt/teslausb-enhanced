#!/bin/bash -eu

# No block device, system mount, USB gadget or live camera is used.
set -eu
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
fixture=$(mktemp -d)
trap 'rm -rf -- "$fixture"' EXIT

# Exported fake commands are invoked indirectly by the production worker.
# shellcheck disable=SC2317,SC2329
function log { printf '%s\n' "$*" >> "$LOG_FILE"; }
# shellcheck disable=SC2317,SC2329
function sleep { sample=$((sample + 1)); }
# shellcheck disable=SC2317,SC2329
function pgrep {
  case "$strategy" in
    error) return 2 ;;
    disconnected) return 1 ;;
    multiple) printf '1\n2\n' ;;
    *) printf '1\n' ;;
  esac
}
# shellcheck disable=SC2317,SC2329
function awk {
  if [[ "$2" == */stat ]]; then echo 77; return; fi
  case "$strategy" in
    quiet) echo 100 ;;
    burst) if [ "$sample" -lt 4 ]; then echo 100; else echo 500; fi ;;
    continuous) echo "$sample" ;;
    malformed) echo '?' ;;
    unreadable) return 1 ;;
    *) return 2 ;;
  esac
}
export LOG_FILE="$fixture/idle.log" sample=0 strategy
export -f log sleep pgrep awk
for strategy in continuous error multiple malformed unreadable
do
  if bash -eu "$repo/run/waitforidle"; then
    echo "idle check allowed $strategy" >&2
    exit 1
  fi
done
for strategy in quiet burst
do
  bash -eu "$repo/run/waitforidle"
done
strategy=quiet
token=$(bash -eu "$repo/run/waitforidle" --sample)
[ "$token" = 1:77:100 ]
bash -eu "$repo/run/waitforidle" --verify "$token"
for changed in 1:77:101 2:77:100 1:78:100 disconnected
do
  if bash -eu "$repo/run/waitforidle" --verify "$changed"; then exit 1; fi
done

# Unloaded libcomposite can remove configfs. At least one controller must
# exist, and every controller function must be readable and unbound.
sed "s@/sys/class/udc/@$fixture/udc/@g" "$repo/run/waitforidle" > "$fixture/idle"
strategy=disconnected
if bash -eu "$fixture/idle" --sample; then exit 1; fi
mkdir -p "$fixture/udc/first" "$fixture/udc/second"
: > "$fixture/udc/first/function"
if bash -eu "$fixture/idle" --sample 2>/dev/null; then exit 1; fi
echo "mass storage" > "$fixture/udc/second/function"
if bash -eu "$fixture/idle" --sample; then exit 1; fi
: > "$fixture/udc/second/function"
[ "$(bash -eu "$fixture/idle" --sample)" = disconnected ]
bash -eu "$fixture/idle" --verify disconnected
unset -f sleep pgrep awk

# Load the real transfer gate. Force each failure before the next step, using
# private paths for all state; explicitly check that cleanup never runs.
archive_loop="$repo/run/archiveloop"
export TEST_REPO="$repo" TEST_DIR="$fixture"
for name in archive_overlay_verified transfer_camera_archive archive_teslacam_clips
do
  # shellcheck disable=SC2016
  definition=$(sed -n "/^function $name () {$/,/^}$/p" "$archive_loop" |
    sed -e 's@/root/bin/snapshot_lock.sh@"$TEST_REPO/run/snapshot_lock.sh"@g' \
        -e 's@/backingfiles/snapshots@"$TEST_DIR/snapshots"@g' \
        -e 's@/mutable/teslausb/archive-verified.tsv@"$TEST_DIR/verified"@g')
  [ -n "$definition" ]
  eval "$definition"
done

# shellcheck disable=SC2317,SC2329
function mount { printf 'mount\n' >> "$TEST_DIR/calls"; [ "$failure" != mount ]; }
# shellcheck disable=SC2317,SC2329
function findmnt {
  case "$failure" in
    findmnt) return 2 ;;
    wrongfs) echo tmpfs ;;
    *) echo overlay ;;
  esac
}
# shellcheck disable=SC2317,SC2329
function umount { printf 'unmount\n' >> "$TEST_DIR/calls"; }
# shellcheck disable=SC2317,SC2329
function archive_inventory { printf 'inventory\n' >> "$TEST_DIR/calls"; return 1; }
# shellcheck disable=SC2317,SC2329
function archive_is_reachable { return 0; }
# shellcheck disable=SC2317,SC2329
function clean_cam_mount { printf 'unsafe\n' >> "$TEST_DIR/calls"; }
# shellcheck disable=SC2317,SC2329
function archive_status_write { :; }
# shellcheck disable=SC2317,SC2329
function archive_timestamp { :; }
export ARCHIVE_WORK_ROOT="$fixture"
printf 'verified\n' > "$fixture/verified"
: > "$fixture/calls"
if protect_recording_space=true archive_teslacam_clips; then exit 1; fi
[ "$(<"$fixture/calls")" = inventory ] # No mount or cleanup after failed preflight
for failure in mount findmnt wrongfs inventory
do
  : > "$fixture/calls"
  if archive_teslacam_clips; then exit 1; fi
  grep -qx mount "$fixture/calls"
  if grep -q unsafe "$fixture/calls"; then exit 1; fi
  if [ "$failure" = inventory ]; then
    grep -qx inventory "$fixture/calls"
  elif grep -q inventory "$fixture/calls"; then
    exit 1
  fi
  if [ "$failure" != mount ]; then grep -qx unmount "$fixture/calls"; fi
done

# Literal names, including shell punctuation and spaces, reach the size check.
# An unresolved name must abort the batch, never silently produce an empty list.
mkdir -p "$fixture/root/SavedClips/event"
# shellcheck disable=SC2016
name='SavedClips/event/clip (test) $value ; 1.mp4'
truncate -s 100000 "$fixture/root/$name"
touch "$fixture/root/SavedClips/event/short clip.mp4"
printf '%s\n' "$name" 'SavedClips/event/short clip.mp4' > "$fixture/candidates"
bash "$repo/run/detect_encrypted_clips.sh" --prune-archive-list "$fixture/candidates" \
  --archive-root "$fixture/root" --short-list "$fixture/ignore_files"
[ "$(<"$fixture/candidates")" = "$name" ]
[ "$(<"$fixture/ignore_files")" = 'SavedClips/event/short clip.mp4' ]
printf 'SavedClips/event/missing.mp4\n' > "$fixture/candidates"
if bash "$repo/run/detect_encrypted_clips.sh" --prune-archive-list "$fixture/candidates" \
    --archive-root "$fixture/root" 2>/dev/null; then exit 1; fi

# A low/unknown reserve defers the startup copy without delaying USB. Any
# later attempt must still take the regular idle guard.
eval "$(sed -n '/^function prepare_camera_snapshot () {$/,/^}$/p' "$archive_loop" |
  sed -e "s@/run/teslausb/snapshot-deferred@$fixture/deferred@g" \
      -e 's@/root/bin/guarded_snapshot.sh@fake_guard@g')"
# shellcheck disable=SC2317,SC2329
function fake_guard { printf '%s\n' "$*" >> "$TEST_DIR/calls"; }
# shellcheck disable=SC2317,SC2329
function update_encrypted_clip_status { :; }
: > "$fixture/calls"
result=0
prepare_camera_snapshot nofsck --connect-after-copy || result=$?
[ "$result" = 99 ] && [ -f "$fixture/deferred" ] || exit 1
[ "$(<"$fixture/calls")" = inventory ]
prepare_camera_snapshot '' --connect-after-copy --require-idle
[ ! -e "$fixture/deferred" ]
grep -qx -- '--connect-after-copy --require-idle' "$fixture/calls"
# shellcheck disable=SC2317,SC2329
function archive_inventory { [ "$*" = check-reserve ]; }
prepare_camera_snapshot nofsck --connect-after-copy
grep -qx -- '--connect-after-copy nofsck' "$fixture/calls"

# A failed local binding can never be reported as a successful connection.
eval "$(sed -n '/^function connect_usb_drives_to_host() {$/,/^}$/p' "$archive_loop" |
  sed 's@/root/bin/enable_gadget.sh@fake_enable@g')"
# shellcheck disable=SC2317,SC2329
function fake_enable { return 69; }
result=0
connect_usb_drives_to_host || result=$?
[ "$result" = 69 ]
grep -q 'USB drive export failed verification' "$LOG_FILE"
if grep -q 'Local USB drive export verified' "$LOG_FILE"; then exit 1; fi

printf 'recording continuity and archive failure tests passed\n'
