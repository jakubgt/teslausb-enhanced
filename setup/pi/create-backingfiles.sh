#!/bin/bash -eu

function log_progress () {
  if declare -F setup_progress > /dev/null
  then
    setup_progress "create-backingfiles: $1"
    return
  fi
  echo "create-backingfiles: $1"
}

log_progress "starting"

CAM_SIZE="$1"
MUSIC_SIZE="$2"
LIGHTSHOW_SIZE="$3"
BOOMBOX_SIZE="$4"
# strip trailing slash that shell autocomplete might have added
BACKINGFILES_MOUNTPOINT="${5/%\//}"
USE_EXFAT="$6"

log_progress "cam: $CAM_SIZE, music: $MUSIC_SIZE, lightshow: $LIGHTSHOW_SIZE, boombox: $BOOMBOX_SIZE mountpoint: $BACKINGFILES_MOUNTPOINT, exfat: $USE_EXFAT"

function first_partition_offset () {
  local filename="$1"
  local size_in_bytes
  local size_in_sectors
  local sector_size
  local partition_start_sector

  size_in_bytes=$(sfdisk -l -o Size -q --bytes "$1" | tail -1)
  size_in_sectors=$(sfdisk -l -o Sectors -q "$1" | tail -1)
  sector_size=$(( size_in_bytes / size_in_sectors ))
  partition_start_sector=$(sfdisk -l -o Start -q "$1" | tail -1)

  echo $(( partition_start_sector * sector_size ))
}

# Note that this uses powers-of-two rather than the powers-of-ten that are
# generally used to market storage.
function dehumanize () {
  echo $(($(echo "$1" | sed 's/GB/G/;s/MB/M/;s/KB/K/;s/G/*1024M/;s/M/*1024K/;s/K/*1024/')))
}

function is_percent() {
  echo "$1" | grep '%' > /dev/null
}

function available_space () {
  freespace=$(df --output=size --block-size=1K "$BACKINGFILES_MOUNTPOINT/" | tail -n 1)
  # reserve 10 GB for filesystem bookkeeping and snapshotting
  # (in kilobytes so 10M KB)
  padding=$(dehumanize "10M")
  echo $((freespace-padding))
}

function calc_size () {
  local requestedsize="${!1}"
  if is_percent "$requestedsize"
  then
    case ${1} in
      CAM_SIZE)
        requestedsize=30G
        ;;
      MUSIC_SIZE)
        requestedsize=4G
        ;;
      BOOMBOX_SIZE)
        requestedsize=100M
        ;;
      LIGHTSHOW_SIZE)
        requestedsize=1G
        ;;
      *)
        log_progress "Percentage-based size no longer supported, use fixed size instead." > /dev/stderr
        exit 1
        ;;
    esac
    log_progress "Percentage-based size no longer supported, using default size of $requestedsize for $1" > /dev/stderr
  fi
  requestedsize="$(( $(dehumanize "$requestedsize") / 1024 ))"
  echo "$requestedsize"
}

function add_drive () {
  local name="$1"
  local label="$2"
  local size="$3"
  local filename="$4"
  local useexfat="$5"
  local mountpoint=/mnt/"$name"

  if image_matches_params "$filename" "$size" &> /dev/null
  then
    return
  fi
  local observed
  if [ -L "$filename" ] || { [ -e "$filename" ] &&
      { ! observed=$(image_identity "$filename") || [ "${approved_images[$filename]:-}" != "$observed" ]; }; }
  then
    log_progress "STOP: $filename changed during setup. No replacement was authorized."
    return 1
  fi

  if [ "$size" -eq "0" ]
  then
    rm -f "$filename" &> /dev/null
    rm -f "$filename.opts" &> /dev/null
    rmdir "$mountpoint" &> /dev/null || true
    return
  fi

  log_progress "Allocating ${size}K for $filename..."
  # Build beside the current image. A failed format must not leave a sparse,
  # unformatted file that passes the next boot's size check.
  temporary_image=$(mktemp -- "${filename}.new.XXXXXXXX")
  truncate --size="$size"K "$temporary_image"
  if [ "$useexfat" = true  ]
  then
    echo "type=7" | sfdisk "$temporary_image" > /dev/null
  else
    echo "type=c" | sfdisk "$temporary_image" > /dev/null
  fi

  local partition_offset
  partition_offset=$(first_partition_offset "$temporary_image")

  loopdev=$(losetup_find_show -o "$partition_offset" "$temporary_image")
  log_progress "Creating filesystem with label '$label'"
  if [ "$useexfat" = true  ]
  then
    mkfs.exfat "$loopdev" -L "$label"
  else
    mkfs.vfat "$loopdev" -F 32 -n "$label"
  fi
  losetup -d "$loopdev"
  loopdev=
  sync -f -- "$temporary_image"
  if [ -n "${approved_images[$filename]:-}" ]
  then
    [ "$(image_identity "$filename")" = "${approved_images[$filename]}" ] || return 1
    mv -Tf -- "$temporary_image" "$filename"
  else
    # Link without replacement, even if a file appeared during creation.
    ln -T -- "$temporary_image" "$filename"
    unlink -- "$temporary_image"
  fi
  sync -f -- "$BACKINGFILES_MOUNTPOINT"
  temporary_image=

  if [ ! -e "$mountpoint" ]
  then
    mkdir "$mountpoint"
  fi
}

function check_for_exfat_support () {
  # First check for built-in ExFAT support
  # If that fails, check for an ExFAT module
  # in this last case exfat doesn't appear
  # in /proc/filesystems if the module is not loaded.
  if grep -q exfat /proc/filesystems &> /dev/null
  then
    return 0;
  elif modprobe -n exfat &> /dev/null
  then
    return 0;
  else 
    return 1;  
  fi
}

function closeenough () {
  DIFF=$(($1-$2))
  if [ $DIFF -ge 0 ] && [ $DIFF -lt 10240 ]
  then
    true
    return
  elif [ $DIFF -lt 0 ] && [ $DIFF -gt -10240 ]
  then
    true
    return
  fi
  false
}

function image_size_kb () {
  echo $(($(stat --printf="%s" "$1")/1024))
}

function image_identity () {
  [ -f "$1" ] && [ ! -L "$1" ] || return 1
  stat -c '%d:%i:%s:%Y' -- "$1"
}

function approve_image_change () {
  local file="$1" size="$2" identity answer
  if [ -L "$file" ] || { [ -e "$file" ] && [ ! -f "$file" ]; }
  then
    log_progress "STOP: $file is not a regular drive image."
    return 1
  fi
  if [ ! -e "$file" ] || image_matches_params "$file" "$size"
  then
    return 0
  fi
  if [ "${TESLAUSB_TRANSACTIONAL_UPGRADE:-0}" = 1 ] || [ ! -t 0 ]
  then
    log_progress "STOP: changing $file would erase its contents. Restore the prior size or back up the drive and run setup interactively."
    return 1
  fi
  identity=$(image_identity "$file") || return 1
  read -r -p "This erases all data on $file. Type ERASE to continue: " answer || return 1
  [ "$answer" = ERASE ] || return 1
  approved_images[$file]="$identity"
}

function release_all_images () {
  local state status=0 mounts target loops configfs_root file
  local lock_dir=/run/teslausb lock_file=/run/teslausb/gadget-operation.lock
  state=$(systemctl show teslausb.service --property=LoadState --value) || [ "$state" = not-found ] || return 1
  case "$state" in
    not-found) ;;
    loaded)
      systemctl stop teslausb.service || return 1
      [ "$(systemctl show teslausb.service --property=ActiveState --value)" = inactive ] || return 1
      ;;
    *) return 1 ;;
  esac
  # Take the same locks, in the same order, as guarded_snapshot.sh.
  SNAPSHOTS_ROOT="$BACKINGFILES_MOUNTPOINT/snapshots"
  source /root/bin/snapshot_lock.sh || return 1
  acquire_snapshot_lock || return 1
  [[ ! -L "$lock_dir" && ! -L "$lock_file" && ( ! -e "$lock_file" || -f "$lock_file" ) ]] || return 1
  install -d -m 0700 -- "$lock_dir" || return 1
  exec 9> "$lock_file" || return 1
  chmod 0600 -- "$lock_file" || return 1
  flock -w 30 9 || return 1
  TESLAUSB_GADGET_LOCK_HELD=1 /root/bin/disable_gadget.sh || status=$?
  [ "$status" = 0 ] || [ "$status" = 2 ] || return 1
  configfs_root=$(findmnt -o TARGET -n configfs) || return 1
  [ -n "$configfs_root" ] && [ ! -d "$configfs_root/usb_gadget/teslausb" ] &&
    [ ! -d /sys/module/g_mass_storage ] || return 1
  mounts=$(findmnt --kernel --raw --noheadings --output TARGET) || return 1
  [ -n "$mounts" ] || return 1
  while IFS= read -r target
  do
    case "$target" in
      /mnt/cam|/mnt/music|/mnt/lightshow|/mnt/boombox)
        umount -d -- "$target" || return 1 ;;
    esac
  done <<< "$mounts"
  for file in "$CAM_DISK_FILE_NAME" "$MUSIC_DISK_FILE_NAME" "$LIGHTSHOW_DISK_FILE_NAME" "$BOOMBOX_DISK_FILE_NAME"
  do
    [ -e "$file" ] || continue
    loops=$(losetup --noheadings --output NAME --associated "$file") || return 1
    [ -z "$loops" ] || return 1
  done
}

function image_matches_params () {
  local image_file="$1"
  local requested_image_size="$2"

  if [ -L "$image_file" ] || { [ -e "$image_file" ] && [ ! -f "$image_file" ]; }
  then
    return 1
  fi
  if [ "$requested_image_size" -gt 0 ]
  then
    if [ -e "$image_file" ]
    then
      local current_image_size
      current_image_size=$(image_size_kb "$image_file")
      if ! closeenough "$requested_image_size" "$current_image_size"
      then
        log_progress "$image_file should be resized (to $requested_image_size from $current_image_size)"
        return 1
      fi
      # TODO check if filesystem matches
    else
      log_progress "$image_file should be created"
      return 1
    fi
  else
    if [ -e "$image_file" ]
    then
      log_progress "$image_file should be deleted"
      return 1
    fi
  fi
  return 0
}

# Check if kernel supports ExFAT 
if ! check_for_exfat_support
then
  if [ "$USE_EXFAT" = true ]
  then
    log_progress "kernel does not support ExFAT FS. Reverting to FAT32."
    USE_EXFAT=false
  fi
else
  # install exfatprogs if needed
  if ! hash mkfs.exfat &> /dev/null
  then
    /root/bin/remountfs_rw
    if ! DEBIAN_FRONTEND=noninteractive apt-get install -y exfatprogs
    then
      log_progress "kernel supports ExFAT, but exfatprogs package does not exist."
      if [ "$USE_EXFAT" = true ]
      then
        log_progress "Reverting to FAT32"
        USE_EXFAT=false
      fi
    fi
  fi
fi

# some distros don't include mkfs.vfat
if ! hash mkfs.vfat
then
  DEBIAN_FRONTEND=noninteractive apt-get -y install dosfstools
fi

CAM_DISK_FILE_NAME="$BACKINGFILES_MOUNTPOINT/cam_disk.bin"
MUSIC_DISK_FILE_NAME="$BACKINGFILES_MOUNTPOINT/music_disk.bin"
LIGHTSHOW_DISK_FILE_NAME="$BACKINGFILES_MOUNTPOINT/lightshow_disk.bin"
BOOMBOX_DISK_FILE_NAME="$BACKINGFILES_MOUNTPOINT/boombox_disk.bin"

CAM_DISK_SIZE="$(calc_size CAM_SIZE)"
MUSIC_DISK_SIZE="$(calc_size MUSIC_SIZE)"
LIGHTSHOW_DISK_SIZE="$(calc_size LIGHTSHOW_SIZE)"
BOOMBOX_DISK_SIZE="$(calc_size BOOMBOX_SIZE)"

if image_matches_params "$CAM_DISK_FILE_NAME" "$CAM_DISK_SIZE" && \
   image_matches_params "$MUSIC_DISK_FILE_NAME" "$MUSIC_DISK_SIZE" && \
   image_matches_params "$LIGHTSHOW_DISK_FILE_NAME" "$LIGHTSHOW_DISK_SIZE" && \
   image_matches_params "$BOOMBOX_DISK_FILE_NAME" "$BOOMBOX_DISK_SIZE"
then
  log_progress "No need to update disk images"
  exit 0
fi

# reduce the value of the given variable by 5%, but only until the specified minimum is reached
function reduce_size () {
  local curval="${!1}"
  local minval=$(( $(dehumanize "$2") / 1024))
  if [ "$curval" -le "$minval" ]
  then
    return
  fi
  local newval=$((curval*95/100))
  if [ "$newval" -ge "$minval" ]
  then
    printf -v "$1" '%s' "$newval"
  else
    printf -v "$1" '%s' "$minval"
  fi
  export "${1?}"
  adjusted=true
}

if [ "$((CAM_DISK_SIZE+MUSIC_DISK_SIZE+LIGHTSHOW_DISK_SIZE+BOOMBOX_DISK_SIZE))" -gt "$(available_space)" ]
then
  log_progress "Total requested size exceeds available space"
  
  while [ "$((CAM_DISK_SIZE+MUSIC_DISK_SIZE+LIGHTSHOW_DISK_SIZE+BOOMBOX_DISK_SIZE))" -gt "$(available_space)" ]
  do
    adjusted=false
    reduce_size CAM_DISK_SIZE "30G"
    reduce_size MUSIC_DISK_SIZE "4G"
    reduce_size LIGHTSHOW_DISK_SIZE "1G"
    reduce_size BOOMBOX_DISK_SIZE "500M"
    if [ "$adjusted" = "false" ]
    then
      log_progress "Failed to adjust sizes to fit available space"
      exit 1
    fi
  done
  log_progress "Adjusted sizes to ${CAM_DISK_SIZE}K / ${MUSIC_DISK_SIZE}K / ${LIGHTSHOW_DISK_SIZE}K / ${BOOMBOX_DISK_SIZE}K"
fi

# Check every final size before changing any of the drives. An automatic
# adjustment to make room for music must not silently reformat the camera.
declare -A approved_images=()
approve_image_change "$CAM_DISK_FILE_NAME" "$CAM_DISK_SIZE"
approve_image_change "$MUSIC_DISK_FILE_NAME" "$MUSIC_DISK_SIZE"
approve_image_change "$LIGHTSHOW_DISK_FILE_NAME" "$LIGHTSHOW_DISK_SIZE"
approve_image_change "$BOOMBOX_DISK_FILE_NAME" "$BOOMBOX_DISK_SIZE"
if ! release_all_images
then
  log_progress "STOP: unable to verify that the recorder and all drives are detached. No drive images were changed."
  exit 1
fi

loopdev=
temporary_image=
function cleanup_new_image () {
  if [ -n "${loopdev:-}" ]; then losetup -d "$loopdev" || return 1; fi
  if [ -n "${temporary_image:-}" ]; then rm -f -- "$temporary_image"; fi
}
trap cleanup_new_image EXIT

add_drive "cam" "CAM" "$CAM_DISK_SIZE" "$CAM_DISK_FILE_NAME" "$USE_EXFAT"

add_drive "music" "MUSIC" "$MUSIC_DISK_SIZE" "$MUSIC_DISK_FILE_NAME" "$USE_EXFAT"

add_drive "lightshow" "LIGHTSHOW" "$LIGHTSHOW_DISK_SIZE" "$LIGHTSHOW_DISK_FILE_NAME" "$USE_EXFAT"

add_drive "boombox" "BOOMBOX" "$BOOMBOX_DISK_SIZE" "$BOOMBOX_DISK_FILE_NAME" "$USE_EXFAT"

log_progress "done"
