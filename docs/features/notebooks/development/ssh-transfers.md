# reMarkable upload preparation and mutation qualification

The desktop **Debug → Notebooks → Retrieve RMDOC from reMarkable Tablet…** browser shows the current folder under **My files** and keeps **Retrieve…** available for selected notebooks. `remarkable_ssh.list_snapshot` builds the display tree from native UUID metadata. `export_document` streams opaque members unchanged. `remarkable/desktop/destination.py` uses native Save mode, sets the suffix before confirmation and checks destination revision. See [streaming local exports](../../../development/architecture/document-storage.md#streaming-local-exports).

```sh
python3 dev.py test desktop --exact-file Python/features/notebooks/tests/desktop/test_remarkable_retrieval.py
```

## Mobile browsing and retrieval

The Server tab in Workspaces opens Computer first. The reMarkable tab uses the mobile Go SSH client to read metadata or the members of one UUID. The client verifies the session’s approved SHA256 host-key fingerprint during every authenticated handshake. Fingerprint discovery sends no password. A disconnected window closes its request signals, forgets credentials and invalidates pending results.

`features/notebooks/remarkable/mobile/tablet_credentials.py` models the address, port and saved tablets (name, root password, verified fingerprint) and seals them. Its optional `chosen` list names the connection fields the person saved, even at the USB default, so Settings shows **↶** only for those. A file written before that list existed treats a value other than the default as saved. `mobile/settings/remarkable_credentials.py` keeps the sealed file under the `tablets` `ProtectedVault` namespace. A Keychain/Keystore-wrapped 256-bit key derives HMAC-SHA256 encryption and authentication subkeys; the file is encrypt-then-MAC and fails closed on tampering. App reset erases the `tablets` Keychain service. `tablet.connect_saved` probes the host key, selects only saved tablets verified with that fingerprint and tries their passwords in name order, skipping login failures. It raises `TabletSetupError` with a pointer to Settings when nothing matches. `mobile/settings/remarkable.py` owns verification (probe, trust prompt, authenticated listing) and the Workspaces panel only reads the store.

Both hosts use `remarkable_archive` for metadata and archive checks and `TabletSnapshot` for folder membership. Metadata listings return through JSON with a 16 MiB limit. `TabletSession.receive` passes a pipe’s write end as `output_fd`; Go streams the tar (up to 320 MiB, 256 MiB of members) into it while a reader thread builds the RMDOC, then drains the pipe so Go never blocks. Tablet bytes reach storage only through the destination provider, so a LocalCrypt destination never receives plaintext. The constructed RMDOC stays in memory up to `TABLET_MAX_ARCHIVE` (128 MiB), matching desktop sends. The destination picker dispatches a single retrieval through Transfers. `DocumentResource.publish` creates an exclusive copy, verifies staged bytes and verifies the reopened destination. Ordinary and unlocked LocalCrypt destinations retain their provider policies.

The host regression in `Python/features/notebooks/tests/mobile/test_remarkable_workspace.py` checks ordinary and encrypted destinations with generated records. The Go tests in `mobile_build/rclone_bridge/remarkable_test.go` use temporary loopback SSH identities. A disposable Android guest exercised phone and tablet layouts, declined trust, a failed login, reconnect in a nested folder and a Local retrieval. All five notebook members matched the synthetic peer after reopening the saved archive. The iPhone and iPad runtime, native LocalCrypt retrieval and physical tablet compatibility still require separate checks.

## Mobile Send

Mobile implements the desktop `QualifiedSendRoute` contract in `features/notebooks/remarkable/mobile/tablet.py` (`TabletSendRoute`) and drives it through the shared `remarkable_send.send_notebook` and `reconcile_send`. `features/notebooks/remarkable/mobile/panel.py:TabletPanel` (Workspaces → Server → reMarkable) reaches the app through a `TabletPanelHost` that `Python/mobile/app/composition/notebooks.py` composes, and reads one `.rmdoc` from the system document picker (**Send notebook here…**) or from an on-device provider (**Move… → reMarkable**). The Move picker lists qualified tablet folders by native UUID. `read_item` reads through the provider inside `document_operation` and compares revisions, keeping LocalCrypt plaintext in memory. Both paths share `send_document`, which runs `prepare_upload`, confirms title and folder (**Keep both** on a casefolded name collision) and allocates a fresh UUID. Move streams back the sent members to verify their digests and verifies the tablet entry before removing the captured source revision. **Check Send Status** reconciles unresolved targets by endpoint and pinned fingerprint for the lifetime of the app process.

`send_payload` re-keys the document’s own members to the new UUID into a pipe (`STREAM_LIMIT`, 320 MiB) whose read end is passed as `input_fd`. A writer thread produces the stream and the read end is drained after the request, so the writer never writes to a closed pipe. The last member is an empty `<id>.sendcomplete` marker, sets `visibleName`, `parent` and `lastModified` in metadata and drops root `.template` members. Absolute, backslash, empty, `.` and `..` member paths are rejected. Before submitting, the route re-reads the snapshot and raises `SendRejected` when the destination ancestry, ID or name check changed.

The Go bridge action `remarkable_send` accepts only a pipe descriptor, streams it to SSH stdin (capped at 320 MiB) and runs one shell script over the pinned SSH session in the Xochitl store:

- Refuses when any `<id>` or `<id>.*` exists, when the parent is not a live `CollectionType`, when a stage exists, when Xochitl is inactive or became active less than 120 s ago (by `ActiveEnterTimestampMonotonic` against `/proc/uptime`, well beyond the default start-limit interval), or when `systemd-run` is missing.
- Stages the payload in `.logistics-send-<id>` on the same filesystem, refuses unsafe tar paths, a stream without the final `.sendcomplete` marker (a cut-off pipe can still parse as a shorter tar) and any member not named `<id>` or `<id>.<suffix>`.
- Runs a detached `systemd-run --wait --collect` unit `logistics-send-<id>`. It stops Xochitl, rechecks ID absence and parent, moves the members, syncs and records `published`. Its exit trap removes moved members on failure, syncs, starts Xochitl and writes the outcome, so an SSH drop cannot leave the interface stopped.

Refusals exit with status 3 and one stderr line. Any error is followed by `remarkable_send_status`; `absent` (no running unit, no metadata, stale stage removed) turns it into `SendRejected` with the tablet’s reason. `busy` and `present` leave settlement to readback. Each send restarts Xochitl once, which is why the restart guard exists (see the 3.29.1.0 start-limit note below). Desktop still ships without a qualified route.

`TabletSendTests` in `Python/features/notebooks/tests/mobile/test_remarkable_workspace.py` cover fresh IDs, metadata, Keep both, declined and non-RMDOC picks, a tablet refusal, an interrupted send resolved by status without resubmission, and unsafe paths. The Go script is not covered by an SSH shell fixture and has not run on hardware.

The Server source tab appears whenever Notebooks is on; its Computer sub-tab additionally needs rclone (`WorkspacesScreen.server_groups`). The tablet uses the native engine through `prepare_cloud`, which does not depend on the rclone feature.

## Desktop bulk download

`remarkable_download.plan_download` expands selected native UUIDs from the current immutable browser snapshot, removes selected descendants already covered by an ancestor, and allocates safe relative names in stable order. Its limits are 1,024 entries and 64 path components. Local names are reserved using Unicode normalization and case folding. A conflicting folder gets a fresh sibling or is skipped with its subtree. The batch creates folders exclusively and records the local directory identities for subsequent writes.

Each notebook uses the same read-only SSH export and archive verification as **Retrieve…**. POSIX reuses one SSH session per attempt and stages and publishes relative to the pinned directory descriptor. Windows holds open the local directory ancestry through publication. Exclusive creation preserves files that appear after the preview. Each verified UUID is recorded only after publication and is omitted from retry. Retry retains the original plan and uses the current snapshot to check that unfinished UUIDs are still visible. The result is available while the browser remains open.

Host regression coverage includes mixed selections, recursive duplicate and unsafe names, empty folders, both conflict choices, cancellation and disconnect during a streamed archive, retry after reconnect, concurrent local file creation, POSIX directory substitution and single **Retrieve…**. The test tablet supplies generated archives without a physical connection.

## Desktop Send workflow

**Send to tablet…** is visible and disabled in the shipped browser. The desktop host accepts an explicitly qualified route for the connected tablet. The regression tests inject an in-memory fake endpoint.

The host prepares one local RMDOC and asks for confirmation of its notebook title and the current tablet folder. With a same-name item, the prompt offers **Keep both** and **Cancel**. The route must guard the folder ancestry and collisions when it commits. Publication must allocate the fresh UUID supplied by the host and preserve existing notebooks. A successful readback selects the new copy in the refreshed folder so it can be retrieved immediately.

After an interrupted submission, **Check Send Status** reads the original UUID without resubmitting. The host verifies the notebook title and parent UUID. It permits a new submission after finding the copy or after the route confirms the original can no longer appear. An unresolved check survives closing and reopening the browser within the running desktop app.

The fake round trip covers My files and a nested folder, same-name handling, source and existing notebook preservation, and retrieved ink, images and PDF bytes. Physical indexing and native editing still require tablet qualification.

## Desktop folder upload

The connected browser can preview a local folder against its current tablet snapshot. `remarkable_upload_source.scan_upload` visits at most 1,024 entries and 64 path components, including the selected folder. It bounds the total compressed input to 256 MiB for archives within the single-send file limit. The scan records empty directories, unsupported entries and individual validation failures. Each eligible notebook goes through `prepare_upload`. The plan retains local file and folder identities, the source digest and the archive title. Publication reopens and validates one file at a time and checks its digest against the preview.

`commonUtils.filesystem.pinned` provides the pinned directory handles used by bulk download and upload, and the bounded regular-file reads (`read_pinned_file`) shared with single-send. It checks provider-owned filesystem boundaries before access. Missing native titles or parent fields may have display fallbacks in the tablet browser. Write verification requires the native fields and a unique readable observation of each UUID.

`remarkable_upload.plan_upload` reserves a fresh UUID for each new folder and notebook. The confirmed plan binds every target to the UUIDs and names of its ancestors. **Merge folders** reuses one unambiguous existing folder and skips other collisions. **Keep both** allocates numbered siblings and **Skip** omits the matching subtree. Sibling comparisons use Unicode normalization and case folding. The preview requires an explicit choice on conflict. A changed connection generation, route, snapshot or destination invalidates confirmation.

`UploadBatch.run` records the intended UUID before each submission. After an interruption it looks up the original UUID and verifies its type, title, immediate parent and named ancestry. A missing UUID can be retried only when the original route confirms that the previous submission can never appear. Retry checks previously verified folders and notebooks before publishing unfinished items. The final snapshot is checked against the whole confirmed tree. Progress and per-item outcomes are available in the browser. The unfinished plan survives reopening the browser in the same app process. After app exit an operator would need separate reconciliation before retrying on hardware.

The desktop launcher supplies no batch writer. Its **Upload** confirmation requires an independently qualified `QualifiedFolderRoute` for the same tablet. A single-send route alone enables no batch publication. The batch route must enforce create-only UUID, ancestry and name checks at commit and return authoritative readback and settlement. Only the in-memory fixture implements folder creation here.

Run the generated-tree and desktop browser checks with `python3 dev.py test desktop --exact-file Python/features/notebooks/tests/desktop/test_remarkable_upload.py`. They exercise empty folders, repeated names and source IDs, invalid and unrelated files, links, late conflicts, archive changes, cancellation after notebook creation, and a lost folder acknowledgement across browser windows. Independent tablet qualification still requires collection creation and indexing, a supported folder-targeting notebook import, a pen edit and verified re-export, and interrupted batch recovery without duplicate IDs. Direct publication also requires a qualified service restart strategy and verified service health on the target firmware.

## Local preparation and recovery

- `remarkable_transfer.prepare_upload` validates a bounded RMDOC (128 MiB compressed, 256 MiB expanded, 65,536 entries), native UUIDs and active scenes/resources. Modern `cPages` requires integer `formatVersion: 2`. Preserve deleted records and opaque members. Stock/blank and supported PDF notebooks stay byte-identical. Custom artwork uses portable PDF backgrounds with ink and resources preserved. Reject unavailable templates, unsupported active objects, encrypted PDFs and EPUB-backed documents. Retrieval retains its permissive opaque path.
- `UploadReceipt` records source/candidate and per-member hashes, IDs, order and background conversion. Keep personal receipts private. `compare_upload_members` reports missing, changed and unexpected staged names. A complete match proves byte identity for the scoped copy. Native visibility, indexing and recovery require device checks.
- `remarkable_ssh.read_sidecars` reads explicit bounded UUIDs. `ssh_connection` reuses one authenticated OpenSSH master and retires its private socket. Live reads can span revisions. Treat display-tree repairs as presentation only.
- `remarkable_mutations.plan_metadata_change` guards target and ancestor hashes for rename, move, trash and explicit-destination restore. Preserve unknown fields, reject malformed ancestry and keep no-op bytes. `remarkable_transaction.prepare_metadata_transaction` builds commands for one metadata replacement. Local planning performs no tablet writes.

## Direct publication requirements

The experimental transaction checks target, ancestor and payload hashes before stopping Xochitl/rm-sync. It checks them again after the stop and before the atomic rename. A detached systemd job handles publication and bounded restart. Recovery checks that both services are active before recording restoration and releasing the lease. Keep the token before submission. Reconcile unexpected stages or changed destinations before retrying. Require a terminal job, service-restoration receipt and expected owned files before cleanup. Retain recovery files and the lease on failed restart. See [Xochitl storage guidance](https://developer.remarkable.com/documentation/xochitl).

Before stopping services, the transaction requires both services to have been active for longer than their configured start-limit intervals. It compares the service activation times to a current-boot monotonic journal timestamp. A missing journal timestamp or unreadable service limit rejects the operation before stopping. This is verified locally with synthetic services. [systemd unit start limits](https://www.freedesktop.org/software/systemd/man/latest/systemd.unit.html#StartLimitIntervalSec=) · [systemd monotonic activation timestamps](https://www.freedesktop.org/software/systemd/man/latest/org.freedesktop.systemd1.html#Properties%C2%B6)

New transactions record the kernel boot ID before submission. Publication and recovery refuse a changed or unknown boot. Inspection reports boot continuity, the unit's `LoadState` and whether a start was requested. Once a start has been requested, even a failure or timeout leaves recovery in observation mode. It completes the receipt only after both services are active. Cleanup requires a clear lease and regular owned files. Native write qualification is still pending.

Before enabling native mutations, qualify fresh IDs and asset publication for upload/copy, real collection identities and ancestry for create/move, and trash/restore semantics on owned synthetic content. Separately exercise conflicts, disconnects, restart/index visibility and recovery on the exact hardware and firmware. Use native USB import, pen edit, re-export and member comparison for package acceptance. [Official transfer instructions](https://support.remarkable.com/articles/Knowledge/importing-and-exporting-files)

## Evidence and exact device work needed

Run `test_remarkable_transfer.py`, `test_remarkable_mutations.py` and
`test_remarkable_transaction.py` under `Python/features/notebooks/tests/desktop/` for the
host contracts. Include legacy and version-2 packages with mixed ink,
images and PDF assets in native USB round trips. Verify the re-export after
a pen edit. An HTTP success alone cannot establish that imported members
survived.

The desktop browser supports read-only retrieval; mobile adds the single-notebook
send described above. Before admitting a desktop writer, qualify exact-folder publication, reindexing, native editing and
readback on the target firmware, as well as interruption and duplicate
prevention. On firmware 3.29.1.0 a repeated-stop trial hit the Xochitl
systemd start limit and triggered a reboot. Direct SSH publication remains
unqualified until the restart guard and recovery are verified on hardware.
Keep run-specific details with their [validation artifacts](../../../development/testing/validation-artifacts.md).

For an inventory and desktop render rehearsal, use
[read-only corpus validation](corpus-validation.md).
