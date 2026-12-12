# Transactional application upgrades

TeslaUSB application upgrades on this release target the 64-bit Raspberry Pi
OS Trixie image. A Raspberry Pi Zero 2 W is supported when it is running the
arm64 image; its 512 MB of RAM is sufficient because candidates are staged on
the mutable data filesystem rather than held as a second in-memory runtime.

The Enhanced image uses its bundled setup files at first boot. If they are
missing, setup stops. The application installer no longer fetches a moving
branch from GitHub. Legacy `REPO` and `BRANCH` settings do not select an
update. Keep personal access tokens out of the configuration.

## Updating from a verified source archive

**Check which installer is on the Pi first.** This procedure requires the
Enhanced installer that supports a local archive and a SHA-256, introduced
after v2.1.0. Older versions can ignore the arguments and fetch upstream
code. On an older card, retain the working card and set up a fresh verified
Enhanced image on a spare card instead.

1. Back up configuration, keys and recordings. Disconnect the car's USB data
   cable and use stable power during maintenance. This procedure stops the
   recorder and reboots after successful activation.
2. Choose the exact [Enhanced release](https://github.com/jakubgt/teslausb-enhanced/releases)
   you intend to run. Transfer the **source** tar.gz archive for the chosen
   commit to the Pi. Obtain the expected SHA-256 for those exact bytes from a
   trusted release record or a separate verified build. The image checksum
   covers the compressed disk image only.
3. From a root shell on a supported installation, provide the absolute path
   and the 64-character expected SHA-256, replacing both example values.

   ```sh
   /root/bin/setup-teslausb upgrade /tmp/enhanced-source.tar.gz EXPECTED_SOURCE_SHA256
   ```

If you maintain your own build, use a trusted checkout and independently
verify the full source commit before creating the archive on your workstation.
Keep its digest separately for the comparison on the Pi.

```sh
git archive --format=tar.gz --prefix=teslausb-enhanced-release/ \
  --output=enhanced-source.tar.gz FULL_VERIFIED_COMMIT
sha256sum enhanced-source.tar.gz
```

The installer checks the SHA-256 before unpacking, requires one
`teslausb-enhanced-…` directory, rejects link and device entries, and stages
only the setup and runtime source. It accepts archives up to 32 MiB with up
to 64 MiB of unpacked files. If the trusted checksum is unavailable or the
archive changes, stop and obtain a new trusted copy. A digest calculated
from an untrusted download alone does not establish who produced it. This
procedure does not implement publisher signatures.

## Protecting existing drives

Keep drive sizes unchanged for application upgrades. Unattended setup and
managed updates refuse to delete or recreate existing drive images. Even
adding a music drive may reduce the requested camera size if space is tight.
Interactive setup requires typing `ERASE` for each drive it would replace or
remove. This permanently discards that drive's contents. Restore the
previous settings if you need to keep the files.

An external `DATA_DRIVE` must have the expected TeslaUSB partitions or be a
blank, unused disk on initial setup. Automatic conversion of an existing
ext4 recording partition to XFS has been removed. Migrate to a fresh card
after backing up your recordings.

## Moving from Bookworm

Do **not** change APT sources or attempt an in-place Bookworm-to-Trixie
distribution upgrade. TeslaUSB combines a read-only root filesystem, boot
firmware, USB gadget configuration and data-disk mounts, so a partial OS major
upgrade is not recoverable through the application rollback mechanism.

To move from Bookworm:

1. Preserve `/root/teslausb_setup.json` (or the legacy
   `/root/teslausb_setup_variables.conf`), BLE keys, and any locally maintained
   archive-filter script.
2. Verify that archived recordings are present on the archive destination.
3. Flash a clean current 64-bit TeslaUSB image built on Raspberry Pi OS Trixie.
4. Restore the configuration and keys, then run setup on the clean image.
5. Reconnect the existing archive. Do not copy old OS files over the Trixie
   root filesystem.

The upgrade preflight refuses Raspberry Pi OS major version 12 with this same
instruction. It also refuses non-arm64 kernels, unfinished installations,
unsupported hardware, and systems without the required free staging space.

## What is transactional

During `setup-teslausb upgrade`, application files destined for `/root/bin`
are redirected to a private candidate below
`/mutable/teslausb/application-releases/staging`. Every copied file is checked
immediately with SHA-256. Finalization writes a sorted checksum manifest and a
strict release metadata file containing the version, OS major, architecture,
and source-tree digest.

The first transactional upgrade captures the corresponding live files in a
content-addressed bootstrap release. Stable `/root/bin` links then resolve
through one `current` link. Activation is one atomic link replacement, followed
by runtime syntax checks and required service restart/health checks. The
required service must be enabled and remain active for seven seconds (longer than its
five-second automatic-restart delay) without increasing systemd's restart
counter, so a briefly active crash loop cannot be promoted. Only a healthy
candidate becomes `last-known-good`; otherwise `current` is restored to the
prior release and the old services are restarted.

Before changing `current`, the manager durably writes a `pending-activation`
journal naming both releases. Signals trigger immediate recovery. A dedicated
systemd oneshot, required before `teslausb.service`, performs the same recovery
on the next boot after an uncatchable process kill or power loss. The journal is
removed only after health succeeds and the new `last-known-good` pointer is
durable. `status` reports whether a pending activation exists, and root can run
`teslausb-upgrade recover` explicitly if diagnosing an interrupted activation.
If the manager cannot restore the active link and verify all live entrypoints,
it retains the journal for another recovery attempt. Check storage health and
available space before retrying. Recovery that needs to recreate entrypoints
under `/root/bin` requires a writable root filesystem during maintenance.

Upgrade preparation also fails closed: the required TeslaUSB service must stop,
an installed optional service must stop, the USB gadget must be detached, and
every mounted archive/backing path must unmount. An absent optional service,
mount, or already-detached gadget is accepted. A setup or boot change that
requires a reboot aborts and discards the candidate with instructions to reboot
and retry; the upgrade wrapper never reboots between preparation and atomic
finalization.

Useful root-only commands after installation are:

```text
/root/bin/teslausb-upgrade status
/root/bin/teslausb-upgrade recover
/root/bin/teslausb-upgrade verify /mutable/teslausb/application-releases/releases/<digest>
/root/bin/teslausb-upgrade rollback
```

No additional passwordless-sudo permission is installed for these commands.
Run them from an explicit `sudo -i` session.

## Transaction boundary

The rollback covers version-controlled application entrypoints installed in
`/root/bin`. It does not roll back Raspberry Pi OS packages, boot firmware,
partition changes, disk images, administrator configuration, credentials,
archive data, or separately content-addressed third-party artifacts. Preflight
checks run before services are stopped, and application activation happens only
after the normal setup work succeeds, but a clean image remains the recovery
path for an interrupted OS or storage migration.

Releases are retained rather than automatically deleted. This keeps the last
known-good payload available after a reboot or power loss; administrators can
remove old, inactive digest directories later after confirming the new release
in the car.
