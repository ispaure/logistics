# Transfer planning, review and execution

Desktop **Workspaces → Cloud → Pull** follows `declaration.py:_get_actions` through `transfers/actions.py` to `transfers/workflow.py:sync_transfer`. Mobile starts in `transfers/mobile/review_ui.py`.

## Follow a transfer

1. Build a platform plan with captured credentials, mapping and options. Mobile validates an immutable `CopyMapping`.
2. Interactive `TransferService.review` compares read-only. Full approval compares again and asks again if changed. Incomplete approval cancels and retires comparison before execution.
3. `execute` consumes approval once and checks the binding. Retrying an interactive execution requires fresh review.
4. Keep review validity (mapping/record state) separate from execution access (credential lifetime). Cancellation keeps committed writes.

For a readable mobile Pull, the bridge validates the destination root and
checks the paths rclone lists or writes during the sync. It skips destination
links when listing and rejects writes that would use a linked path. LocalCrypt
and Push keep their preflight checks. An interactive review can still run a
read-only comparison before execution.

Android Pulls to a public FAT-family volume stage up to ten files in parallel
with preallocation disabled. Writers reserve the reported size of each staged
file against shared free space with a 16 MiB margin. They can wait for an
existing stage to finish when space is tight. Out-of-space errors and reported
I/O failures on destination file writes end the attempt. Readable SD Pulls
accept size matches with a modification-time difference of up to one second to
account for rounded card timestamps.
Comparison otherwise uses rclone's standard equality checks and concurrency.
Verified replacements move the previous file aside on the card before publishing
the new file into the empty destination. The volume's replacement journal lets
the next Pull restore an uncommitted previous file or finish committed cleanup.
Mobile document saves on those volumes use the same publication helper.

## Completion notifications

Logistics opts desktop browser copy, move and export, integrated rclone sync,
and staged downloads into completion notices. Mobile managed sync and selected
downloads enter through `TransferExecution.run`. Desktop previews and terminal
launches outside the integrated progress window have their own progress and
completion handling. Mobile admits one managed transfer writer at a time.

For another user-started transfer, allocate one `start_transfer_notice()` from
`services.transfer_notices` at execution admission. Pass the verified
terminal outcome to `finish_transfer_notice` on the UI thread after the worker retires.
Use a fixed, human-facing name for the details destination. Mark the result
observed if its progress view is visible in the foreground. Keep cancellation
feedback in the progress UI. The 30-second threshold allows time to navigate
away and filters routine short copies and immediate failures. Keep names, paths,
errors and credentials in the protected details view. Revalidate access and
job ownership before opening details.

Desktop publishes to the existing notification center and toast. Workspace
actions retains each unread job if the system tray cannot show it. Native tray
activation can open the Workspace actions destination. Qt does not report
whether the OS displayed an accepted tray message. Mobile keeps a bounded
in-memory queue for foreground delivery, including results deferred while the
OS or the app's settings prevent background delivery. The adapters schedule
only local notices. They do not start, extend or resurrect transfer execution.
A terminated process can't publish a new terminal event. The download
recovery journal continues to own resumable work.

## Download selected items

Desktop **Download locally…** runs `transfers/remote_download.py` under the browser's
credential grant. Mobile starts in `remote/mobile/downloads.py` and uses the
existing Transfers execution, cancellation and progress controls. Small files,
directories and explicitly approved full restarts use the staged CLI or native
rclone copy. Folder downloads include empty directories. Completion refreshes
the published parent and preserves the retained browser selection.

Desktop SMB uses this full-copy path for every selected item. A staged copy
publishes to the chosen local destination only after the worker rechecks the
credential grant. The remote browser exposes download and export operations.

Desktop **Save Selected Items To…** batches sibling files into one staged
rclone copy with up to ten transfers. It sends the exact filenames on standard
input and checks their revisions against one folder listing before and after
the copy. Each verified file publishes separately without replacing an existing
destination. A failed batch can fall back to individual copies. Folder copies
also use the desktop concurrency policy, including its single-transfer rule
for `-VM` paths.
Single selected files of at least 256 MiB prefer the resumable worker when the
source supports it. Smaller full copies use rclone directly.
For a full single-file copy of at least 64 MiB from a cloud source with a usable
checksum, rclone uses parallel ranges. The worker verifies the staged bytes
against that checksum and retries with one stream if the ranged copy fails.

For files of at least 8 MiB, `transfers/download_recovery.py` records the job
ID, selection, physical destination, parent and partial inode, source version,
logical offset, stored-prefix SHA-256 and publication state. The worker syncs
each range before advancing the atomic journal. An inode-bound reservation
recovers a stage created just before a crash. An unrelated replacement is
preserved. Workspace sync filters out the reserved partial names. Restart verifies the local
prefix, trims an uncommitted tail and checks space for the remainder. A
publishing job verifies the complete stage or the exclusively renamed target
before retiring its journal. A destination lock serializes competing workers.
The desktop worker streams across successive checkpoints on a single request.
For transient connection errors it checks the version and reconnects at the
last verified byte, with up to seven consecutive retries and increasing delay.
The progress window shows when it is reconnecting. Cancellation and source or
credential changes still stop the worker and preserve the last checkpoint.

Desktop binds journals to the active configuration and uses the credential ZIP
cipher for session-only accounts or the existing credential-derived cipher for
saved settings. The mobile bridge uses credential-password encryption for
session jobs and device-protected encryption for saved credentials. The queue
is loaded only through a current grant. The remote File menu on desktop and
the Transfers screen on mobile reopen or discard a selected job.

Plain HTTP recovery requires a strong ETag, identity encoding and an exact
conditional range response. The desktop adapter also supports a local alias,
crypt over supported range backends and selected cloud files with a usable
checksum. On mobile, `download_range.go` binds ordinary bytes to a provider
checksum. Crypt reads bind to the file header and authenticate each complete
64 KiB block and the final short block. For a matching LocalCrypt destination
the worker persists those original ciphertext bytes, including the header
once. A transfer that needs fresh encryption offers the existing full copy.

Resumable mobile folder downloads use up to ten concurrent member writers with
one shared bandwidth limit. The sealed folder journal records each active
member's checkpoint and any out-of-order completions. A completed contiguous
prefix is folded into its checksum, keeping journal size bounded. Serial
checkpoints from older builds resume with the same verified bytes. The native
bridge admits concurrent download readers while retaining exclusive admission
for credential changes and managed syncs. Stop cancels all active download reads.

The recovery regression tests cover changed sources and partials, disk space,
writer contention, stage creation, explicit restart approval, repeated interruption
and both sides of publication. The
host acceptance probe runs workers in separate processes against generated
loopback HTTP and WebDAV data, using TLS for the native bridge modes. It measures
server payload bytes and compares the final digest with the independent generator.
Run from the repository root
with the desktop environment, `PYTHONPATH=Python:.` and the checkout's pinned
Go, desktop rclone and mobile environment installed.

```sh
.venv/bin/python -m mobile_build.validation.documents.download_recovery --mode desktop-http --receipt tmp/evidence/recovery/http.json
.venv/bin/python -m mobile_build.validation.documents.download_recovery --mode native-crypt --receipt tmp/evidence/recovery/crypt.json
```

Run the Android acceptance on a Manager-owned disposable emulator from the same
checkout. It drives the destination picker and Transfers controls and force-stops
the QA app at 16 MiB. The ranged server checks each resumed request against the
remaining bytes. The probe verifies the final plaintext SHA-256 for a password
session, saved credentials and a matching LocalCrypt destination. It also compares
the stored LocalCrypt ciphertext with the desktop rclone fixture, records Android
KeyInfo for the vault key and declines the byte-zero prompt on a source without
a checksum. The QA build trusts a generated loopback certificate in its private
app directory.

```sh
mobile_build/.venv/bin/python -m mobile_build.validation.probe_runner android --probe download-recovery --output tmp/evidence/android-recovery
```

The probe checks free capacity and removes its managed scratch directory.
The default fixture is 64 MiB plus 137 bytes. Use `--size` for larger runs.

## Play files during a transfer

Each transfer attempt owns its in-memory file list. Search covers all retained
relative names before paging. Each member carries a separate player identity.
Completed folder members can open on their verified staging inode. Publication
retargets that identity under the same lock as the folder rename. The player
keeps its decoder, loopback URL and track selection. Stopping a transfer retires
unpublished readers. Published files retain their original credential checks.

The recovery writer admits fast-start MP4 after a complete leading `moov`
box and a verified prefix. A reader opens a bounded local handle per request.
Ordinary partial reads verify source-block hashes. An unlocked mobile
LocalCrypt download authenticates ciphertext ranges with the destination's
captured grant. Reads beyond the prefix may use a separate revision-checked
source request. Outstanding waits observe cancellation and replacement seeks.

Integrated desktop workspace Pulls probe eligible MP4s on local aliases and
supported checksum-providing remotes. A successful rclone copy event admits
the destination. A remote preview must match the finished bytes before it can
keep its identity. The mobile bridge reports source-block digests on ordinary
sequential writes and emits destination identity after rclone's final move.
Native multithread writes report completion. Raw encrypted workspace mirrors
keep their existing LocalCrypt access path.

Host coverage includes a throttled real rclone Pull, generated AVC/AAC playback,
publication while playing and paused, interruption and resume, staged folder
search, and authenticated reads through the rebuilt mobile bridge.

## Review and progress presentation

Portable `transfers/{service,review,presentation}.py` own review and bounded display models. Desktop uses Qt. Mobile review and progress use native controls in `transfers/mobile/{surface,native_fallback}.py`. Review prepares comparison snapshots off the UI thread and displays up to 30 rows per page. An incomplete-start control stays attached as snapshots arrive. Full approval still binds the rendered comparison revision. Android batches layout during a native render, and byte updates reuse the same controls. Retire scans on close and redact private progress on revocation.

Replace a stalled setup or review WebView once, then use `native_fallback.py`
with the same action guards. The progress page uses these native controls from
its first presentation, independently of the tab progress ring. Coalesce
ordinary progress, retain terminal snapshots and show verification separately
from completion. Unknown totals stay indeterminate. Browsing retains jobs.
Stop binds confirmation to the active epoch. Copy, verification and stopping
each have their own progress display. The detail screen and shortcut use the
same phase counters. A missing total or a count greater than the total leaves
the percentage blank. Resumable desktop downloads report verification as
they hash the staged bytes before publication.

## Native owners

| Change | Owner under `transfers/mobile/` |
| --- | --- |
| Schema and outcomes | `models.py`, `records.py` |
| Mapping and plan admission | `planning.py`, `plan.py` |
| Writer locks, preflight and save/verify order | `jobs.py:MirrorJobs` |
| Bridge polling and presentation lifecycle | `transport.py`, `execution.py`, `review_ui.py` |
| Transfers screen (Open transfers, Choose local copy) | `transfers_screen.py:MirrorUI` |

Read schema 3 and atomically save schema 4. Validate the record key, mapping, connection identity and distinct cipher identity; retain the old catalogue on invalid state. Keep dictionary and tuple compatibility for programmatic clients. Validate legacy outcomes before converting to `TransferOutcome`; conflicts stay incomplete.

## Find desktop transfer controls

Start at `transfers/desktop/progress.py:transfer_presentation` for the dry-run labels and removal counters used by desktop transfers. `transfers/progress.py:RcloneProgressParser` converts stats to shared `ProcessUpdate`. commonUtils `ui/tasks/process_transfer_progress.py` renders the transfer table. `ui/tasks/process_progress.py` owns the bar, logs, Cancel and Close. The runner supplies the exit result. `desktop/pages/workspace_actions.py:WorkspaceActionsPage` owns tabs and docking. Setup and review live in `transfers/desktop/`.

Old `transfers.sync._watch_transfer` and `transfers.progress.add_removal_statistics` delegate with `FutureWarning`. Use `transfers.desktop.progress` for new calls. `rclone_sync` preserves legacy results. `launch.py:LaunchMode` distinguishes preview, wait, GUI and terminal. Only `SUCCEEDED` means completed; private sessions without GUI run synchronously to protect secrets.

## Python–Go boundary

`remote/mobile/bridge_protocol.py` validates wire envelopes, sizes and outcomes.
`CloudClient` frees the native buffer after decoding and before returning or
publishing the result. Go `protocol.go` handles admission, `requests.go`
dispatches and `operation_scope.go` owns cancellation and publication.

`mobile_build/rclone_bridge/protocol_contract.json` holds synthetic request and
reply examples for thumbnails and credential operations. The Go checks
dispatch requests and verify reply fields and error codes. The mobile host
checks use the same replies to verify Python serialization, exception mapping
and credential publication. Record the reason for each intentional difference
between the Python and Go encoded request limits in the fixture.

## Mobile transfer appearance

Edit setup and review light/dark defaults and older-engine fallback pairs in
`transfers/assets/surface.css`. E Ink has overrides. `surface.py` injects
palette roles through `services.appearance_palette.css_variables()`. The
native progress controls use the host appearance.
Use `rclone-transfer` to check rendering and selected crypt downloads.

## Mobile sync shortcut layout

`mobile/workspaces/transfer_status.py` mounts the 48-point/dp root shortcut. Nested readers hide it. Use `probe_runner --probe sync-status` for bounds, rotation and reader animation retirement. [Mobile commands](../../../development/build-release/mobile-launchers.md)

## Checks for a change

```sh
python3 dev.py test desktop --exact-file Python/features/rclone/tests/desktop/transfers/test_transfer_adapters.py
python3 dev.py test mobile --exact-file Python/features/rclone/tests/mobile/transfers/test_mirror_ui.py
python3 dev.py test mobile --exact-file Python/features/rclone/tests/mobile/remote/test_bridge_protocol.py
```

Expect captured-option, revocation, incomplete-approval and wire-validation checks. Mobile Pull can replace an open file while retaining its draft; later save detects conflict. Push requires save or close. Use Go fixtures for engine behavior and the managed native probes for rendering.
