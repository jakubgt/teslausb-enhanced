# Archive reliability

TeslaUSB builds a SHA-256 manifest for every non-empty transfer batch. CIFS and NFS destinations are verified locally. Rsync uses a checksum dry run. Rclone downloads the destination data for comparison and requires a match for every listed file, even with providers that lack a common checksum. It also reads back the published manifest. This uses additional bandwidth and may incur download charges. Source links are removed only after verification and publication under `.teslausb-manifests/` at the destination.

Live-drive cleanup is a separate step. It requires a verified archive mount, a complete inventory, reliable space readings and a matching record in `/mutable/teslausb/archive-verified.tsv`. The old list of filenames can still prevent duplicate transfers, but cannot authorize deletion. TeslaUSB compares each eligible file against its archived hash again before freeing space. An unreadable inventory, failed transfer or missing evidence leaves affected files in place.

The source is fingerprinted before and after hashing and checked again immediately before removal. If a recording changes during transfer or cleanup, TeslaUSB retains it and retries instead of deleting it using stale metadata. Retries use bounded exponential backoff. The failure count and next-attempt timestamp are written atomically to `/mutable/teslausb/archive-retry.state`, so a service restart does not reset a failing transfer into a tight loop.

Cleanup considers only enabled recording categories and aims for 20 GB of free space on the camera drive. Each pass allows about 20 seconds for hash checks. A later cycle can continue the work if more space is needed.

During startup, the car can be recording while a transfer uses a retained snapshot. TeslaUSB checks the backing storage reserve before starting the transfer and every ten seconds during it. A low or unreadable reserve interrupts the transfer, releases the lock for storage cleanup and keeps the files pending for a later sync. Check storage before retrying.

Transfer history is scoped to the configured destination. The first sync after upgrading or changing that destination can re-offer retained recordings, including files previously removed from the archive. Repointing the same remote name or changing server contents behind an unchanged configuration cannot be detected from the destination name alone.

Current progress is written atomically to `/mutable/teslausb/archive-status.json` and exposed by `/api/v1/status`. It reports pending and transferred file/byte counts, timestamps, the latest result, and a short message. The dashboard shows an activity indicator while a transfer is running without confirmed totals. With no archive destination, Sync now is disabled.

Advanced retry and transport bounds can be adjusted with `ARCHIVE_RETRY_ATTEMPTS_PER_RUN`, `ARCHIVE_RETRY_BASE_SECONDS`, `ARCHIVE_RETRY_MAX_SECONDS`, `ARCHIVE_RSYNC_TIMEOUT`, `RSYNC_SSH_CONNECT_TIMEOUT`, `RCLONE_CONNECT_TIMEOUT`, and `RCLONE_IO_TIMEOUT`. Defaults favor unattended recovery and refuse unbounded waits. Increase a timeout only when a known slow archive requires it.

These checks detect incomplete or changed transfers; they do not make an untrusted archive server trustworthy. A server administrator can still replace both recordings and manifests after upload. Keep independent backups for footage that must be preserved.
