#!/bin/bash -eu

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
eval "$(sed -n '/^function ensure_live_drives_unmounted () {$/,/^}$/p' \
  "$repo_root/run/enable_gadget.sh")"

# Exercise the real findmnt parser, not just an argv-accepting shell mock. The
# synthetic mountinfo is supplied through a pipe: no mounts, image files, gadget
# operations, or production mount-table entries are changed by these tests.
command -v findmnt >/dev/null || {
  echo 'These tests require the real util-linux findmnt command' >&2
  exit 1
}
base_mountinfo=$'20 1 8:1 / / rw,relatime - ext4 /dev/fixture-root rw\n21 20 8:2 / /boot/firmware ro,relatime - vfat /dev/fixture-boot ro\n22 20 8:3 / /backingfiles rw,relatime - xfs /dev/fixture-backing rw\n23 20 8:4 / /mutable rw,relatime - ext4 /dev/fixture-mutable rw\n24 20 0:50 / /tmp/snapshots/snap-000123 ro,relatime - tmpfs tmpfs ro'
mountinfo="$base_mountinfo"
# Called by the production function loaded with eval above, before this fixture
# is replaced by the fault-injection implementation below.
# shellcheck disable=SC2317,SC2329
findmnt() {
  command findmnt "$@" --tab-file <(printf '%s\n' "$mountinfo")
}

ensure_live_drives_unmounted
for live_mount in /mnt/cam /mnt/music /mnt/lightshow /mnt/boombox
do
  for mount_mode in ro rw
  do
    mountinfo="$base_mountinfo"$'\n'"25 20 7:1 / $live_mount $mount_mode,relatime - vfat /dev/fixture-loop $mount_mode"
    status=0
    ensure_live_drives_unmounted 2>/dev/null || status=$?
    [ "$status" -eq 69 ] || {
      echo "Real mount-table inspection allowed $live_mount mounted $mount_mode" >&2
      exit 1
    }
  done
done

# Keep deterministic fault-injection cases in addition to real CLI coverage.
mounts=$'/\n/boot/firmware\n/backingfiles\n/mutable\n/tmp/snapshots/snap-000123'
inspection_status=0
findmnt() {
  [ "$*" = '--kernel --raw --noheadings --output TARGET' ] || return 64
  printf '%s\n' "$mounts"
  return "$inspection_status"
}

ensure_live_drives_unmounted
for live_mount in /mnt/cam /mnt/music /mnt/lightshow /mnt/boombox
do
  mounts=$'/\n'"$live_mount"
  status=0
  ensure_live_drives_unmounted 2>/dev/null || status=$?
  [ "$status" -eq 69 ] || {
    echo "USB export was allowed with $live_mount mounted" >&2
    exit 1
  }
done

# Empty or failed mount-table inspection must not imply that export is safe.
mounts=
status=0
ensure_live_drives_unmounted 2>/dev/null || status=$?
[ "$status" -eq 69 ]
mounts=/
inspection_status=1
status=0
ensure_live_drives_unmounted 2>/dev/null || status=$?
[ "$status" -eq 69 ]

# Exercise both entry paths of the real helper with all writable paths under
# a private temporary directory. Simulate the files normally created by configfs.
test_dir="$(mktemp -d "${TMPDIR:-/tmp}/teslausb-enable-gadget.XXXXXX")"
trap 'rm -rf -- "$test_dir"' EXIT
sed -e 's|/root/bin/envsetup.sh|./envsetup.sh|g' \
    -e 's|/run/teslausb|./run|g' -e 's|/sys/class/udc|./udc|g' \
    -e 's|/backingfiles|./images|g' \
    "$repo_root/run/enable_gadget.sh" > "$test_dir/enable.sh"
cat > "$test_dir/envsetup.sh" <<'FIXTURES'
gadget="$PWD/configfs/usb_gadget/teslausb"
findmnt() {
  # All inspections, including retries, must be protected by the operation lock.
  if flock -n ./run/gadget-operation.lock true; then return 1; fi
  case "$*" in
    '-o TARGET -n configfs') echo "$PWD/configfs" ;;
    '--kernel --raw --noheadings --output TARGET')
      echo /
      if [[ -e mounted ]]; then echo /mnt/cam; fi ;;
    *) return 64 ;;
  esac
}
modprobe() { [[ "$1" == libcomposite ]]; }
isPi5() { return 1; }
isPi4() { return 1; }
isPi2() { return 1; }
mkdir() {
  command mkdir "$@" || return 1
  if [[ -d "$gadget/functions/mass_storage.0" && ! -e "$gadget/UDC" ]]; then
    command mkdir "$gadget/functions/mass_storage.0/lun.0"
    : > "$gadget/UDC"
  fi
}
sleep() {
  [[ "$1" == 1 ]] || exit 90
  echo waiting >> waits
  (( $(wc -l < waits) <= 5 )) || exit 91
  case "${simulate:-}" in
    late|remounted)
      # A controller named teslausb lets one inode model both the configfs
      # binding and the kernel's matching function name on a successful bind.
      mkdir -p controller
      ln -s "$PWD/controller" udc/teslausb
      ln "$gadget/UDC" controller/function
      if [[ "$simulate" == remounted ]]; then touch mounted; fi ;;
  esac
}
FIXTURES
(
  cd "$test_dir"
  unset TESLAUSB_GADGET_LOCK_HELD
  mkdir configfs udc images
  printf 'optional' > images/boombox_disk.bin
  gadget=configfs/usb_gadget/teslausb
  lun_file="$gadget/functions/mass_storage.0/lun.0/file"
  expect_refusal() {
    local result=0
    bash -eu ./enable.sh "$@" 2>/dev/null || result=$?
    [[ "$result" == 69 ]] || { echo "Expected exit 69, got $result" >&2; exit 1; }
  }

  # Missing camera storage must not leave a partial initial gadget.
  expect_refusal
  [[ ! -e "$gadget" ]]
  printf 'camera' > images/cam_disk.bin

  # No controller at boot must fail after a bounded wait. A later call can
  # recover the complete unbound gadget, but only if the images are still safe.
  expect_refusal
  [[ ! -s "$gadget/UDC" && $(wc -l < waits) == 5 ]]
  : > waits
  simulate=remounted expect_refusal
  [[ ! -s "$gadget/UDC" && -e mounted ]]
  rm mounted udc/teslausb controller/function
  : > waits
  simulate=late bash -eu ./enable.sh
  [[ $(<"$gadget/UDC") == teslausb && $(wc -l < waits) == 1 ]]
  bash -eu ./enable.sh --verify-web

  # Never rebind a stale active gadget, or bind an incomplete unbound one.
  : > waits
  printf 'stale\n' > "$gadget/UDC"
  expect_refusal
  [[ $(<"$gadget/UDC") == stale && ! -s waits ]]
  printf 'teslausb\n' > "$gadget/UDC"
  : > "$lun_file"
  expect_refusal
  expect_refusal --verify-web
  [[ $(<"$gadget/UDC") == teslausb && ! -s "$lun_file" ]]
  : > "$gadget/UDC"
  expect_refusal
  [[ ! -s "$gadget/UDC" && ! -s waits ]]
  printf './images/cam_disk.bin\n' > "$lun_file"
  rm controller/function
  printf 'another-gadget\n' > controller/function
  expect_refusal
  [[ ! -s "$gadget/UDC" && $(<controller/function) == another-gadget ]]
  : > controller/function
  # A successful write alone is insufficient if the kernel reports no owner.
  expect_refusal
  [[ $(<"$gadget/UDC") == teslausb ]]
)

echo 'USB export safety tests passed'
