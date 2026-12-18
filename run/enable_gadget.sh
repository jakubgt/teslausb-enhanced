#!/bin/bash -eu

source /root/bin/envsetup.sh

function ensure_live_drives_unmounted () {
  local mounted_targets target
  # Read the kernel mount table once so a failed inspection cannot look like
  # four successfully unmounted drives. These are the live image mountpoints
  # installed by setup; immutable snapshot mounts are intentionally allowed.
  # --raw already disables tree output; --list and --raw are mutually exclusive.
  if ! mounted_targets=$(findmnt --kernel --raw --noheadings --output TARGET) ||
     [ -z "$mounted_targets" ]
  then
    echo "error: unable to verify that live USB images are unmounted" >&2
    return 69
  fi
  while IFS= read -r target
  do
    case "$target" in
      /mnt/cam | /mnt/music | /mnt/lightshow | /mnt/boombox)
        echo "error: refusing USB export while $target is mounted" >&2
        return 69
        ;;
    esac
  done <<< "$mounted_targets"
}

if [[ "${TESLAUSB_GADGET_LOCK_HELD:-}" != 1 ]]
then
  readonly gadget_lock_dir=/run/teslausb
  readonly gadget_lock_file="$gadget_lock_dir/gadget-operation.lock"
  [[ ! -L "$gadget_lock_dir" ]] || {
    echo "error: gadget lock directory is a symbolic link" >&2
    exit 69
  }
  mkdir -p -- "$gadget_lock_dir"
  chmod 0700 -- "$gadget_lock_dir"
  [[ ! -L "$gadget_lock_file" &&
     ( ! -e "$gadget_lock_file" || -f "$gadget_lock_file" ) ]] || {
    echo "error: gadget lock is not a regular file" >&2
    exit 69
  }
  exec 9> "$gadget_lock_file"
  chmod 0600 -- "$gadget_lock_file"
  flock -w 30 9 || {
    echo "error: another USB gadget operation is running" >&2
    exit 75
  }
  export TESLAUSB_GADGET_LOCK_HELD=1
fi

# Every caller, including startup and post-archive recovery, must preserve the
# guarded snapshot's refusal to expose an image that is still mounted locally.
ensure_live_drives_unmounted

if ! configfs_root=$(findmnt -o TARGET -n configfs) || [[ ! -d "$configfs_root" ]]
then
  echo "error: configfs not found"
  exit 1
fi
readonly gadget_root="$configfs_root/usb_gadget/teslausb"

# Check before creating the gadget, so missing backing storage at boot
# doesn't leave a partial configfs tree that prevents a later retry.
function verify_backing_images () {
  local images="$1" image
  [[ -f "$images/cam_disk.bin" ]] || return 69
  for image in cam_disk.bin music_disk.bin lightshow_disk.bin boombox_disk.bin
  do
    [[ ! -L "$images/$image" ]] || return 69
    [[ -e "$images/$image" ]] || continue
    [[ -f "$images/$image" && -r "$images/$image" && -s "$images/$image" ]] || return 69
  done
}

# Optional drives occupy consecutive LUNs after the camera in the same order
# as below. Never bind a partial, stale or unexpected mapping.
function verify_gadget_luns () {
  local root="$1" images="$2" storage="$1/configs/c.1/mass_storage.0" image lun=0 file
  local -a luns
  verify_backing_images "$images" || return 69
  [[ -L "$storage" && "$storage" -ef "$root/functions/mass_storage.0" ]] || return 69
  for image in cam_disk.bin music_disk.bin lightshow_disk.bin boombox_disk.bin
  do
    [[ -e "$images/$image" ]] || continue
    file=$(cat "$storage/lun.$lun/file") || return 69
    [[ "$file" == "$images/$image" ]] || return 69
    ((++lun))
  done
  luns=("$storage"/lun.*)
  (( lun > 0 && ${#luns[@]} == lun )) || return 69
}

# Startup, post-archive recovery and --verify-web all require the same local
# checks under the gadget lock. Vehicle attachment is asynchronous and optional.
function ensure_gadget_export () {
  local root="$1" controller_dir="$2" images="$3" attempt udc controller owner bound
  for attempt in {1..6}
  do
    verify_gadget_luns "$root" "$images" || {
      echo "error: incomplete or incorrect USB drive mappings" >&2
      return 69
    }
    udc=$(cat "$root/UDC") || return 69
    if [[ -n "$udc" ]]
    then
      # Never disconnect or rewrite an active gadget, even if verification fails.
      [[ "$udc" =~ ^[[:alnum:]_-][[:alnum:]_.-]*$ ]] || return 69
      owner=$(cat "$controller_dir/$udc/function") || return 69
      [[ "$owner" == "${root##*/}" ]] || {
        echo "error: USB controller is not bound to TeslaUSB" >&2
        return 69
      }
      return 0
    fi

    # The controller can appear shortly after configfs. Only try a free one.
    for controller in "$controller_dir"/*
    do
      [[ -d "$controller" ]] || continue
      udc=${controller##*/}
      [[ "$udc" =~ ^[[:alnum:]_-][[:alnum:]_.-]*$ ]] || continue
      owner=$(cat "$controller/function") || continue
      [[ -z "$owner" ]] || continue
      ensure_live_drives_unmounted || return 69
      if printf '%s\n' "$udc" > "$root/UDC"
      then
        bound=$(cat "$root/UDC") || return 69
        owner=$(cat "$controller/function") || return 69
        [[ "$bound" == "$udc" && "$owner" == "${root##*/}" ]] || return 69
        verify_gadget_luns "$root" "$images" || return 69
        return 0
      fi
      break
    done
    if (( attempt < 6 )); then sleep 1; fi
  done
  echo "error: no USB controller could be bound within 5 seconds" >&2
  return 69
}

# USB supports many languages. 0x409 is US English
readonly lang=0x409

# configuration name can be anything, the convention
# appears to be to use "c"
readonly cfg=c

if [ -d "$gadget_root" ]
then
  ensure_gadget_export "$gadget_root" /sys/class/udc /backingfiles
  echo "USB gadget verified"
  exit 0
fi

verify_backing_images /backingfiles || {
  echo "error: missing or invalid USB backing image" >&2
  exit 69
}
modprobe libcomposite

mkdir -p "$gadget_root/configs/$cfg.1"

# common setup
echo 0x1d6b > "$gadget_root/idVendor"  # Linux Foundation
echo 0x0104 > "$gadget_root/idProduct" # Composite Gadget
echo 0x0100 > "$gadget_root/bcdDevice" # v1.0.0
echo 0x0200 > "$gadget_root/bcdUSB"    # USB 2.0
mkdir -p "$gadget_root/strings/$lang"
mkdir -p "$gadget_root/configs/$cfg.1/strings/$lang"
echo "TeslaUSB-$(sha256sum < /etc/machine-id | awk '{print $1}')" > "$gadget_root/strings/$lang/serialnumber"
echo TeslaUSB > "$gadget_root/strings/$lang/manufacturer"
echo "TeslaUSB Composite Gadget" > "$gadget_root/strings/$lang/product"
echo "TeslaUSB Config" > "$gadget_root/configs/$cfg.1/strings/$lang/configuration"

# A bare Raspberry Pi 4 or 5 can peak at at over 1 A during boot, but idles around 500 mA.
# A Raspberry Pi Zero 2 W can peak at over 300 mA during boot, but idles around 100 mA.
# A Raspberry Pi Zero W can peak up to 220 mA during boot, but idles around 80 mA.
if isPi5
then
  echo 600 > "$gadget_root/configs/$cfg.1/MaxPower"
elif isPi4
then
  echo 500 > "$gadget_root/configs/$cfg.1/MaxPower"
elif isPi2
then
  echo 200 > "$gadget_root/configs/$cfg.1/MaxPower"
else
  echo 100 > "$gadget_root/configs/$cfg.1/MaxPower"
fi

# mass storage setup
mkdir -p "$gadget_root/functions/mass_storage.0"

lun=0

if [ -e "/backingfiles/cam_disk.bin" ]
then
  echo "/backingfiles/cam_disk.bin" > "$gadget_root/functions/mass_storage.0/lun.${lun}/file"
  echo "TeslaUSB CAM $(du -h /backingfiles/cam_disk.bin | awk '{print $1}')" > "$gadget_root/functions/mass_storage.0/lun.${lun}/inquiry_string"
  ((++lun))
fi

if [ -e "/backingfiles/music_disk.bin" ]
then
  mkdir -p "$gadget_root/functions/mass_storage.0/lun.${lun}"
  echo "/backingfiles/music_disk.bin" > "$gadget_root/functions/mass_storage.0/lun.${lun}/file"
  echo "TeslaUSB MUSIC $(du -h /backingfiles/music_disk.bin | awk '{print $1}')" > "$gadget_root/functions/mass_storage.0/lun.${lun}/inquiry_string"
  ((++lun))
fi

if [ -e "/backingfiles/lightshow_disk.bin" ]
then
  mkdir -p "$gadget_root/functions/mass_storage.0/lun.${lun}"
  echo "/backingfiles/lightshow_disk.bin" > "$gadget_root/functions/mass_storage.0/lun.${lun}/file"
  echo "TeslaUSB LIGHTSHOW $(du -h /backingfiles/lightshow_disk.bin | awk '{print $1}')" > "$gadget_root/functions/mass_storage.0/lun.${lun}/inquiry_string"
  ((++lun))
fi

if [ -e "/backingfiles/boombox_disk.bin" ]
then
  mkdir -p "$gadget_root/functions/mass_storage.0/lun.${lun}"
  echo "/backingfiles/boombox_disk.bin" > "$gadget_root/functions/mass_storage.0/lun.${lun}/file"
  echo "TeslaUSB BOOMBOX $(du -h /backingfiles/boombox_disk.bin | awk '{print $1}')" > "$gadget_root/functions/mass_storage.0/lun.${lun}/inquiry_string"
  ((++lun))
fi

ln -sf "$gadget_root/functions/mass_storage.0" "$gadget_root/configs/$cfg.1"

ensure_gadget_export "$gadget_root" /sys/class/udc /backingfiles
