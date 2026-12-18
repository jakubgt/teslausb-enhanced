# Changelog

All notable changes to this TeslaUSB distribution are documented here.
The project uses semantic versioning for its own releases while retaining the
upstream TeslaUSB history and MIT license.

## [Unreleased]

## [2.1.2] - 2026-12-18

- Rebuild incomplete snapshot mount settings from the image so interrupted
  writes do not permanently block guarded storage rotation.
- Prioritize USB startup over retention, historical lookups and optional
  recovery work. Keep the offline filesystem check and live encryption guard.
- Verify USB drive mappings and controller ownership. Retry late controller
  detection and log host configuration and write activity across restarts.

## [2.1.1] - 2026-12-12

- Defer periodic snapshots when writes continue or activity cannot be read.
  Keep snapshots if comparison fails. Count only nonempty completion records.
- Show recent USB writes, snapshot delays and recorder status. Send explicit
  Connect and Disconnect requests and disable sync without a destination.
- Preserve private copies when the Trash index is lost and hide moved clips
  immediately, even when a refresh fails.
- Preserve repair fragments in a bounded private store with explicit export
  and discard. Protect recording space and skip encrypted footage.
- Require reliable inventory, space measurements and matching SHA-256 records
  before archive cleanup. Check the staged rclone destination during setup,
  read back files and manifests, and report large transfers accurately.
- Block unattended recreation of existing drives. Require verified Enhanced
  source for managed upgrades and retain recovery state on rollback errors.
- Update the pinned arm64 image builder, checkout action and Chromium tests.

## [2.1.0] - 2026-11-14

- Preserve the newest completed snapshot during low-space rotation, prefer
  eligible incomplete snapshots, and refuse snapshot deletion until mount and
  loop-device checks positively establish that it is no longer in use. Unknown
  or invalid backing-filesystem space metadata also stops rotation safely.
- Check the configured rclone archive destination with bounded requests and
  retry backoff instead of using a one-second Internet ping as an archive gate.
- Add an explicit diagnostics-sharing flow with bounded redaction, an editable
  preview, and a download of the reviewed text. Keep the full local report.
- Allow formatting of modern UI source while retaining the legacy web-asset
  exclusion, and add a stable `tools/modern-install.py` compatibility entry point.

The runtime changes passed automated validation and were exercised on an
existing Raspberry Pi Zero 2 W installation, including new six-camera footage,
completed snapshots, restored USB recording, and a diagnostic-sharing download
that matched the reviewed preview. Fresh-card testing of a rebuilt image is
separate from these installed-runtime checks.

## [2.0.0] - 2026-11-13

Published the original verified version-2 image with its recorded source and
checksums. Historical release tags and asset hashes remain intact.

- Add the modern six-camera UI, latest-day/hour navigation, event controls,
  recording freshness, download feedback, and Device tools without BLE pairing.
- Refresh modern UI files together after an update, including browsers that
  retained older scripts and styles. Preserve authenticated cache revalidation.
- Give the nginx log directory an explicit root owner and mode 0755, so log
  files remain usable during reloads with kernel file protections enabled.
- Replace recording-card placeholders with lazy first-frame stills. Keep
  single-camera original playback as the default, add bounded browser loading
  before playback, and use small stills for the six-camera overview.
- Remove the modern viewer's on-device Low video option, which exceeded the
  Zero 2 W's processing budget. Preserve explicit original playback and
  clear still-image fallbacks without endless smaller-preview preparation.
- Add 30-day Trash and restoration for Saved/Sentry clips, permanent deletion,
  and separate Trash/restored-copy storage reporting.
- Preserve the Classic UI, optional media-drive file tools, archive controls,
  diagnostics and log downloads, and explicit power/USB confirmations.
- Make both automatic and manual release-image builds draft-only, require
  validated main-dev source, and verify tag identity and uploaded digests.
  Publication is a separate deliberate step.

## [1.2.0-rc.5] - 2026-08-18

Promoted to the project's official **Latest** release on 2026-09-07. The
existing `v1.2.0-rc.5` tag, published Raspberry Pi Zero 2 W image, and checksum
assets are unchanged by this promotion. The previously published rc.4 image
does not contain these repairs.

### Viewer and runtime corrections added 2026-09-07

- Temporarily suspend viewer media transfers during explicit list refresh/day
  selection so six HTTP/1.x video requests cannot starve metadata requests.
  Preserve per-camera position/audio/rate and playback intent, guard stale
  callbacks, and make failed restoration bounded and retryable. Car recording
  is not interrupted; slow Wi-Fi can still limit high-resolution playback.
- Release browser video downloads, including paused streams, when leaving the
  dashboard Viewer so Tools/health requests have available connections. Restore
  saved playback state for the current selection on return, after any pending
  refresh/day change; do not start media while away. This is browser-only
  dashboard navigation, with no USB/service or background-tab behavior change.

- Add day-scoped recording lists, a latest-available-day default, manual
  Refresh recordings, and separate snapshot/index/browser-refresh timestamps.
  Preserve the legacy complete-list API and its bounded numeric `_`
  cache-buster. Reject malformed or unknown query parameters.
- Replace per-link subprocess/character-by-character listing overhead with
  bounded metadata scans grouped by target directory. Prevent overlapping scans
  per web-worker UID, defer browser status polling during list loading, and
  fail explicitly on timeout or unreadable/oversized indexes. Failed refreshes
  retain the previous library; successful refreshes do not duplicate entries
  and preserve the selected media where possible. Correct timeout/network
  event ordering in viewer, API, maintenance download, and log-tail requests.
- Extend Advanced maintenance with actual backing/mutable space, the exact
  cleanup reserve, read-only mount status, finalized snapshot metadata, aged
  clock evidence, and bounded recovery-backup allocation summaries. Unknown
  values remain unknown; shared allocations are not reclaimable-space claims.
  Add only the fixed read-only `maintenance-health` privileged action, with
  protected helper paths, bounded output, and no shell or arbitrary-path
  authority. This is an explicit addition to the September 4 privilege scope.
- Log completed snapshot releases separately from pre-deletion attempts, with
  explicit UTC and verified unmount/no-mount evidence. Do not alter deletion
  policy or remove retained recovery backups.
- Configure BusyBox system logging to use a bounded volatile RAM ring without
  file-rule precedence opening root log files. Fix exact fstab mountpoint
  detection so `/var/log/nginx` cannot masquerade as `/var/log`; add a 32 MiB
  parent tmpfs when absent.
- Document the supported next-boot cloud-init disable marker only for the
  diagnosed, already-provisioned legacy read-only-filesystem failure. Do not
  generically disable undiagnosed services, purge cloud-init, clear its state,
  or reprovision. New image builds already disable cloud-init in their recipe.
- These corrections are included in the published rc.5 image. Publication
  does not automatically update installed cards.

### Runtime corrections added 2026-09-04

- Read the complete NTP daemon status instead of requesting variables that
  suppress its synchronization header, including correct binary leap flags.
  Accept NTPsec's exact clock-step diagnostics alongside its JSON result, and
  step using a fresh sample from the validated responding numeric address.
  This avoids stale multi-address replies without disabling IPv6. Keep bounded
  retries, request spacing, service restoration, and actual clock verification.
- Correct the incompatible `findmnt --list --raw` mount check and exercise the
  real util-linux parser in regression tests.
- Check unmounted FAT/exFAT images read-only first, require clean verification
  after repairs, and provide bounded temporary compressed-RAM swap on small
  boards without creating SD-card swap files. Owned temporary devices tolerate
  brief cleanup contention without ever resetting active or unrelated swap.
- Preserve filesystem-check exit statuses, serialize live checks with USB and
  snapshot operations, and block cleanup/export after failed checks. Terminal
  filesystem failures require attention; ordinary lock contention remains
  retryable. Linux process-group interruption and real-lock tests cover these
  boundaries. Windows checkouts preserve Linux line endings.
- The bundled dashboard has a collapsible Advanced maintenance panel with
  read-only SSH status, a validated copyable connection command, and bounded
  downloads of saved diagnostics and maintenance logs. It adds no browser
  shell, SSH configuration mutations, or extra sudo privileges. Diagnostic
  generation now requires an explicit action instead of running on page load.
- Periodic snapshots acquire the shared storage lock before disconnecting USB.
  Busy cleanup defers the snapshot instead of holding the camera drive offline
  while old snapshots are deleted. The inherited lock descriptor is checked
  against the actual snapshots directory.
- Startup and periodic snapshots reconnect USB immediately after the immutable
  copy-on-write copy, before snapshot filesystem checks, indexing, comparison,
  and duplicate deletion. Archive operations retain their separate disconnected
  workflow. Live encrypted or uninspectable recordings still block snapshots.
- Network time synchronization runs independently of archive configuration,
  with bounded attempts and background retries. Verified time is cached as an
  explicitly unsynchronized offline lower bound; diagnostics report the last
  verification separately from the current clock.
- Dashboard USB status uses the active camera LUN, controller binding, and
  host connection state. A prepared gadget no longer implies a connected
  camera drive, and connection status does not claim that Tesla is recording.
  Binary storage quantities are labeled GiB/MiB.
- USB re-export refuses live image mountpoints that remain mounted, including
  failed-unmount recovery. Worker processes receive graceful stop signals so
  clock-service restoration is not skipped during application maintenance.
- These runtime corrections are included in the published rc.5 image.

### Fixed

- First-boot command-line normalization removes the standalone Raspberry Pi OS
  `resize` trigger, preserves the generated root identity and unrelated
  options, and enforces exactly one `rootwait` plus one `modules-load` token
  whose module list begins with `dwc2,g_ether`. Deduplicated extra modules are
  preserved. Image verification now rejects any image that violates those
  invariants.
- Transaction recovery is installed only after the backing-file layout has
  created and mounted `/mutable`, preventing the first setup from blocking on a
  mount that cannot exist yet.
- Completed read-only boots no longer emit harmless boot-log write errors, and
  a failed `run_once` hook remains available for a later retry.
- The read-write remount helper resolves the real boot mount behind the
  `/teslausb` link, verifies both root and boot postconditions, and fails
  explicitly instead of silently leaving `/boot/firmware` read-only.
- Camera-only diagnostics no longer report the optional media-drive web mount
  as missing; that mount is required only when a Music, LightShow, or Boombox
  image exists.
- An empty `TeslaCam/EncryptedClips` placeholder is treated as clear while any
  file, hidden entry, directory, link, non-directory object, or unknown
  inspection state remains protected. Unknown results invalidate stale
  dashboard status instead of leaving an earlier clear result visible.
- The offline configuration wizard no longer contains mojibake-prone text and
  validates `CAM_SIZE` against the advertised microSD capacity. Unsupported,
  unitless, overflowing, undersized, and over-capacity values are rejected.
- Configuration validators accept only size units implemented by the runtime,
  preventing generated settings from reaching invalid shell arithmetic.

### Documentation

- Added conservative camera-image ceilings for common microSD capacities and
  clarified the difference between decimal card labels and GiB configuration
  values, including the reserve needed for system partitions, metadata,
  snapshots, and optional media images.
- Recorded the rc.4 first-boot resize defect as a known published-image issue
  rather than associating that artifact with the rc.5 source repairs.

## [1.2.0-rc.4] - 2026-08-08

Fourth release candidate for the downloadable Raspberry Pi Zero 2 W image. It
supersedes the unpublished `v1.2.0-rc.3` draft; the rc.3 native image build
completed, but post-build verification failed before any image assets were
uploaded or published.

### Fixed

- Offline image verification now runs the trusted checked-in verifier with the
  privileges required to inspect root-only log, network, and credential paths,
  then validates and returns only the generated manifest outputs to the Actions
  runner account.
- Loop-device attach and detach calls use syntax compatible with the hosted
  Ubuntu arm64 runner while retaining canonical image paths and strict
  `/dev/loopN` validation before cleanup.
- Fresh release tags are validated from GitHub's creation response and given a
  bounded visibility interval before draft creation, avoiding the tag-to-release
  propagation race observed during the rc.3 build without blindly retrying a
  release creation request.

All feature, security, provenance, and physical-hardware testing boundaries
documented for the preceding candidates remain in effect.

### Known issue discovered after publication

- Although `rpi-resize.service` was disabled, the published rc.4 image retained
  a standalone `resize` token in `cmdline.txt`. Raspberry Pi OS therefore
  expanded the root filesystem during early boot, consuming the free space
  TeslaUSB needed for its backing-file and mutable partitions. Do not treat
  rc.4 as containing the complete resize repair; use an rc.5-or-newer image
  after it has been built and verified.

## [1.2.0-rc.3] - 2026-08-08

Third release candidate for the downloadable Raspberry Pi Zero 2 W image. It
supersedes the unpublished `v1.2.0-rc.2` draft; no rc.2 image assets were
published.

### Fixed

- Legacy `resize2fs_once` and initramfs `firstboot` cleanup is idempotent when
  current Trixie images omit those paths.
- The current Trixie `rpi-resize.service` is disabled so first boot preserves
  the unpartitioned card space required for TeslaUSB's backing-file and mutable
  partitions. Offline image verification rejects any enabled resize unit.
- The first-boot SSH marker is installed on the FAT boot partition at
  `/boot/firmware/ssh`; verification rejects the obsolete root-filesystem
  `/boot/ssh` location.
- Trixie's `rpi-swap` and `systemd-zram-generator` packages are purged alongside
  the legacy swap package, and `dpkg-db-backup.timer` is disabled. Image
  verification enforces the no-swap and disabled-backup-timer state.

All feature, security, provenance, and physical-hardware testing boundaries
documented for the preceding candidates remain in effect.

## [1.2.0-rc.2] - 2026-08-08

Second release candidate for the downloadable Raspberry Pi Zero 2 W image. It
supersedes the unpublished `v1.2.0-rc.1` draft; no rc.1 image assets were
published.

### Fixed

- The GitHub-hosted arm64 runner capacity gate now queries available bytes with
  compatible GNU `df` options while retaining the fail-closed 25 GiB minimum
  required before starting pi-gen.
- Trixie image customization removes the legacy `resize2fs_once` SysV init
  script idempotently. Current Trixie images omit that path, and its absence no
  longer aborts the image build.

All feature, security, provenance, and physical-hardware testing boundaries
documented for rc.1 remain in effect for this candidate.

## [1.2.0-rc.1] - 2026-08-08

Release candidate for a download-and-flash Raspberry Pi Zero 2 W experience.

### Added

- A release-triggered native arm64 pi-gen workflow that builds a compressed
  Raspberry Pi OS Lite Trixie image, verifies its filesystems read-only, tests
  the XZ stream, and attaches the image, SHA-256, provenance metadata, and
  installed-package manifest to the matching GitHub release.
- A self-contained offline configuration wizard on the image's boot partition.
  It recommends conservative Zero 2 W settings, generates the web password with
  Web Crypto, redacts secrets in its review, and downloads only
  `teslausb_setup.json` without network, analytics, or browser storage access.
- Static release-image verification for the MBR/FAT/ext4 layout, arm64/Trixie
  userspace, Zero 2 W boot artifacts, USB OTG configuration, locked first user,
  absent active credentials/device identity, and exact embedded-source manifest.

### Changed

- Fresh image configuration now requires an explicit uppercase two-letter
  `WIFI_COUNTRY` before enabling Wi-Fi. The build no longer hard-codes the US
  regulatory domain. Existing configs without the field remain readable and
  receive a compatibility warning.
- The recommended first-boot profile uses a 40 GB camera image, no archive
  until deliberately configured, a named timezone, web authentication, no
  destructive `DATA_DRIVE`, and temperature reporting after archive activity.
- Low-space snapshot rotation stops the current pass and reports an error if a
  snapshot release fails, preventing a tight retry loop until the next
  scheduled space check.

### Release-candidate boundary

- The image build is provenance-traceable but not claimed to be bit-for-bit
  reproducible because Debian and Raspberry Pi package repositories are not
  snapshot-pinned.
- Automated image inspection does not replace a physical-device test. This tag
  remains a prerelease until the exact published bytes complete first boot,
  2.4 GHz Wi-Fi, web authentication, USB gadget enumeration, reboot, power-cycle,
  and vehicle data-port checks on a Raspberry Pi Zero 2 W.
- `EncryptedClips` behavior remains detection/warning only. The image contains
  no user Wi-Fi, archive, Tesla, web, or SSH credentials.

## [1.1.0] - 2026-08-08

Follow-up quality-of-life release for Raspberry Pi Zero 2 W and current
Raspberry Pi OS.

### Added

- A guarded, manual USB gadget repair action with two-step dashboard
  confirmation, an exclusive operation lock, rate limiting, bounded helpers,
  backing-image preflight, and post-rebuild UDC/LUN verification.
- Transactional `/root/bin` application releases with SHA-256 manifests,
  content-addressed staging, atomic activation, service health checks,
  automatic failure recovery, and an explicit manual rollback command.
- A strict `teslausb_setup.json` format with native Boolean/integer/array
  types, a fixed variable allowlist, root-only loading without shell
  evaluation, and a safe legacy-to-JSON migration command.
- Detection-only support for Tesla `EncryptedClips`, including archive-log,
  dashboard, and `/api/v1/status` warnings.

### Changed

- Image builds now target 64-bit Raspberry Pi OS Lite based on Debian Trixie
  using pi-gen's `arm64` branch, including current `ntpsec` packages. Raspberry
  Pi Zero 2 W is an explicit supported target.
- Image builds embed the exact checked-out setup source, so private-fork first
  boot requires no GitHub token and cannot drift to an unrelated upstream
  commit.
- Passwordless sudo and cloud-init are disabled in new images. The pi-gen stage
  locks the known image password in the offline root filesystem before first
  boot or SSH startup; rc.local changes or unlocks it only when the operator
  deliberately provisions access.
- Automatic timezone discovery is pinned to tzupdate revision
  `2d41763825fcfae3f2266bf1628ce245ab285f5a` and SHA-256
  `7e6769fcf6c2a19a3492a9d62bd529714081132b12244796a4800269804857cb`;
  the bounded download remains private and cannot execute before verification.
- Legacy executable `.conf` setup files remain compatible but are deprecated
  in favor of declarative JSON.

### Safety and compatibility

- Built-in automation never opens encrypted recording contents, requests keys,
  decrypts, archives, plays, moves, or deletes them. All built-in snapshot
  triggers share a lock across live detection and the block-level copy;
  automatic cleanup retains protected or uninspectable legacy snapshots and
  excludes `EncryptedClips` mutable paths. Live detection pauses camera
  snapshots and camera-clip archiving without blocking independent music sync.
  After the trusted root archive-filter hook, literal and resolved aliases into
  `EncryptedClips` are removed before manifest creation; arbitrary root code is
  outside this built-in policy boundary.
- Transaction rollback covers managed application files only. It does not
  roll back OS packages, firmware, partitions, configuration, credentials,
  archive data, or separately managed third-party binaries.
- Bookworm and 32-bit installs are not upgraded in place. Back up the private
  configuration and flash a clean 64-bit Trixie image before restoring it.
- This GitHub release is source-only unless an explicit `.img` asset is
  attached; use the included pi-gen instructions to create the flashable image.

## [1.0.0] - 2026-08-02

Initial private enhanced release, based on upstream `main-dev` commit
`fb4ed15b46dc41a2ec7c8a7a2fe0783ce1d2ffd9`.

### Added

- Versioned local Web API, archive progress, diagnostics, speed testing, safer
  file operations, and a responsive, accessible dashboard.
- SHA-256 archive manifests, source/destination verification, bounded retries,
  stable mount-identity checks, and race-safe cleanup.
- A local configuration generator, preflight checker, and secret sanitizer.
- Expanded automated validation for shell, Python, JavaScript, nginx, sudoers,
  archive transports, setup security, BLE artifacts, and runtime behavior.

### Security

- Web authentication is enabled by default, CGI actions require same-origin
  POST requests, and nginx/sudo boundaries are narrowed.
- Setup fails closed when destructive drive selection is ambiguous and hardens
  SSH, Samba, Wi-Fi, host validation, and secret handling.
- Optional Web UI and BLE artifacts are pinned and checksum-verified; Python
  dependencies are isolated in a virtual environment.

### Changed

- Network operations and archive retries are bounded for unattended recovery.
- Installation, recovery, API, configuration, and archive-reliability guidance
  now reflect the hardened behavior.

### Known limitations

- Tesla encrypted Dashcam clips are not decrypted, archived, or played.
- Raspberry Pi OS Bookworm is the supported image base for this release.

[1.0.0]: https://github.com/jakubgt/teslausb-enhanced/releases/tag/v1.0.0
[1.1.0]: https://github.com/jakubgt/teslausb-enhanced/releases/tag/v1.1.0
[1.2.0-rc.1]: https://github.com/jakubgt/teslausb-enhanced/releases/tag/v1.2.0-rc.1
[1.2.0-rc.2]: https://github.com/jakubgt/teslausb-enhanced/releases/tag/v1.2.0-rc.2
[1.2.0-rc.3]: https://github.com/jakubgt/teslausb-enhanced/releases/tag/v1.2.0-rc.3
[1.2.0-rc.4]: https://github.com/jakubgt/teslausb-enhanced/releases/tag/v1.2.0-rc.4
[1.2.0-rc.5]: https://github.com/jakubgt/teslausb-enhanced/releases/tag/v1.2.0-rc.5
