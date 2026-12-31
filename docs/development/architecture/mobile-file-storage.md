# Mobile file storage and sharing

Use [mobile file storage settings](../../user_mobile/settings/settings.md#file-storage)
for paths users see. This page covers collection locations, iOS storage
migration and native file sharing. For opening and saving documents through
those locations, see [Document storage sessions](document-storage.md).

Code names keep each sense of "location" apart: `services/documents/collection_drive.py`
owns the collection drive, `services/documents/phone_storage_paths.py` the public phone
folders and reference aliases, `services/location_data.py` the private data kept per
Workspace location, and `mobile/documents/document_title_bar.py` a document's title and
storage row. `app.show_workspaces` opens the Workspaces screen.

## Android collection drive selection

`services/documents/collection_drive.py` binds a selected volume to its `Logistics/.logistics-storage` marker. Copies, encrypted copies and ordinary Files move together; credentials and mappings stay private. An absent drive stalls access and intake. `mobile/settings/storage.py` opens system All files access for user approval. The migration checkpoints text, blocks active transfers/provider readers, stages and hashes files, rejects links and conflicting trees, then writes the pointer last. Original trees remain for recovery. Restart after success.

**Use these files** runs `recover_location`. It validates the retained root
and existing collection folders, creates missing companion folders and activates
the location without walking the files. Empty setup requires empty destinations.
Android API 24–29 uses mounted app-owned directories. API 30+ uses mounted
volumes and All files access.

See [document publication](document-storage.md#publication-and-compatibility)
for the SD/FUSE move fallback. Run
`python3 dev.py test mobile test_storage_location.py` for location checks.
Verify SD-card writes and removal on hardware.

## Incoming files and Inbox

`mobile/system/incoming_files.py` publishes into **On My Phone / On My Tablet**. iOS uses public Documents; Android uses collection Files. The layout journal copies legacy Inbox contents and moves Received Files entries with numbered conflict suffixes. Apple's system Inbox remains outside the ordinary provider. Android `ReceiveActivity.java` streams ACTION_SEND/MULTIPLE content URIs. UIKit `IncomingFiles.m` handles cold/warm file URLs. `ShareViewController.m` writes into the App Group for the main app to consume on open.

`incoming_build.py` embeds `io.github.ispaure.logisticsmobile.inbox`. Enable `group.io.github.ispaure.logisticsmobile` on both identifiers, keep the existing team and refresh both profiles. Use [matching TestFlight profiles](../build-release/mobile-testflight.md#app-store-signing-in-the-manager).

### Native handoff contract

Android stages in `no_backup/Incoming` under the app container. iOS Open In
uses `Library/Application Support/Logistics/Incoming`, and the Share extension
uses `Incoming` under the App Group container. Each queue has the same layout.

```text
Incoming/
  .producer.lock
  .consumer.lock
  failed                  # Optional iOS Open In marker
  <id>.partial/
    payload
    metadata.json         # Written after streaming
  <id>.ready/
    payload
    metadata.json
    receipt.json          # Written by Python before publication
```

The native receiver creates one `<id>.partial` directory per attachment under
the producer lock. It streams the original bytes to `payload` and writes a
UTF-8 JSON object with one string field to `metadata.json`, such as
`{"name":"café.txt"}`. Python accepts a nonempty filename of up to 240 UTF-8
bytes, excluding `.`, `..`, slashes, backslashes, and ASCII control characters
below U+0020.
The receiver renames the directory to `<id>.ready` within the same queue after
both files are complete. Native IDs are UUIDs. The consumer accepts uppercase
or lowercase hex and hyphens in IDs of 32–36 characters, including compact IDs.

Android stages outside backups. iOS excludes the queues from backup and stages
files with protection until the first user authentication. Native limits are
100 attachments per share, 1 GiB per file, and 4 GiB per queue. Android also
limits a receive batch to 2 GiB. Receivers remove failed or cancelled copies.
The consumer skips partials and removes those older than 24 hours. The optional
`failed` marker signals a native iOS Open In failure once.

Python takes `.consumer.lock`, validates the metadata and hashes the regular,
single-link payload. Linked paths are rejected. Each JSON record is limited to
4 KiB. For an admitted ready directory, Python first writes `receipt.json` with
the chosen destination `name`, the payload `sha256` hex digest and the byte
`size`. It then verifies a copy staged on the destination volume and publishes
it with an exclusive rename. An occupied name gets a numbered suffix before
the extension. On retry, a matching destination lets Python retire the ready
directory without creating a second file. A changed destination or invalid
record leaves the ready directory available for retry. Cancellation leaves
unadmitted work queued, and admitted work settles under the mutation lock.
Retired hosts receive no UI updates.

Run `python3 dev.py test mobile test_incoming_files.py` for interrupted and
completed staging, malformed metadata, duplicate names, receipt retry and host
retirement. The manager's `android.incoming` and `ios.incoming` suites use the
same fixture layout to inspect native queues on disposable devices. They exercise
real Sharesheets or Files **Open With** and check bytes, names, reopening after
restart and ownership cleanup. iOS profiles distinguish Share extension receipt
from main-app Open In. iPad additionally verifies scene routing with existing
windows preserved. Physical App Group provisioning remains a device check.

## Outgoing file shares

File menus capture the row’s provider, logical path and available revision.
`mobile/files/item_commands.py` uses those references for favourites and handing off
files. `mobile/system/outbound_share.py` checks the source before and after streaming
saved bytes into an app-private cache. Protected providers use the document
export confirmation. The source is checked again before the share sheet opens.

UIKit receives a file-content representation and the cache copy is removed on completion or
cancellation. Android hands off a read-only content URI scoped to one share.
The Android provider rejects new opens after 15 minutes. The share flow
cleans cancelled or expired staging, and startup prunes stale copies.

Run `python3 dev.py test mobile test_document_menus.py` for item ownership and
protected staging. Run `python -m mobile_build.validation.file_sharing.outbound.android
--output tmp/evidence/<run-id>` in the mobile tooling environment for
the Android share sheet, generated receiver, exact bytes and expiration.
Use `python -m mobile_build.validation.file_sharing.outbound.ios --output
tmp/evidence/<run-id>` in the same environment for the iPhone share
sheet, separate Share extension, exact bytes and staged-copy cleanup.

## iOS shared Local storage

`mobile/platform/ios/storage_migration.py` relocates old Toga Documents data to `Library/Application Support/Logistics` before services start. Exclusive moves and private journals preserve original identities and stop on conflicts. Public Documents retains ordinary files and `Rclone Copies`; encrypted copies stay private. The plist exposes Documents through Files as **Logisticks**. Open upgrades once before file sharing, since the plist capability takes effect at installation.

Every launch requires Documents' backup exclusion before migration or registration. Run `python3 dev.py test mobile test_ios_storage.py` for migration, missing sources, conflicts and backup failures. Verify actual Finder/Files visibility separately.


## Publishing local folder snapshots

A Workspaces listing request reads the provider and prepares the folder tree
and selection lookup on its worker. The browser publishes the result only if
the request still owns its route, provider and credential generation. The
native adapter binds rows on the UI thread and defers cover work to visible
rows. Retained refreshes reconcile the folder without replacing its search
descendants or resetting its viewport.
