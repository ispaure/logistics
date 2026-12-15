# Document progress and private history clearing

`services/documents/{progress,progress_identity}.py` own observations and
admitted document identity. Local identity is root-relative when managed;
protected identity includes credential authority and namespace. Load state before
initial layout, observe only displayed locations, and flush through lifecycle
workers. Checkpoints bind compatible revisions and clear generations. Positions
and bookmarks publish independently. Interrupted writes preserve old bytes.

On desktop, a file inside an rclone share synced to `path_remote_local` resolves
to `('local', 'synced', '<share>/<path in share>')` (`services/documents/synced_shares.py`),
whether it was opened through the share or the file browser. Its position,
bookmarks and Neural view belong to the share in Cache & history and survive the
synced folder moving. Files lying directly in the synced folder and dot folders
keep their full-path identity. Mobile copies use the `RcloneCopies://` alias instead.
State saved under the earlier full-path (or video same-file) key is read when the
share key has none. `location_data.sort_synced_history` moves it once at launch,
along with Neural view folders, and records it under the share.

Ordinary files use bounded atomic JSON, including read-only local documents.
Protected providers persist through `credential_state.py` only with approved
credential ZIP password authority. Saved mobile connection metadata, a clear
ZIP and an inner archive password do not supply this key. Otherwise report
session memory. Encrypted lookup keys and opaque filenames live separately for
positions and bookmarks. Preserve unreadable originals and recheck grants.

`ReaderKeys/positions` and `ReaderKeys/bookmarks` encrypt the random lookup keys
with the ZIP password. Repacking or changing the password preserves source
identity and checkpoint names. Imported copy revisions bind binary digests
through SHA-256. Preserve pending observations for retry and use continuous
publication because mobile termination can skip final callbacks.

## Password changes and clearing

Unlock the new ZIP, then supply the old password through Reader history.
`state_migration.py` validates the source, re-encrypts in RAM and verifies before
publication. Preserve unmatched or corrupt ciphertext. The old password is
transient.

Clear positions without keys using the generation fence. Old readers cannot
republish; reopened readers can. Keep bookmarks, documents and Recent. Unloaded
external LocalCrypt sidecars become invalid and are retired on later access.
Clear Recent separately across credential caches and windows. Legacy unloaded
reopen records may also retire; active readers and saved positions remain.

`DocumentCatalog` retains favourites independently of desktop `DocumentRecent`
(ten entries). Mobile recents stay in `mobile/hubs/recent_documents.py:RecentDocuments`
(`recent-documents.json`, sessions and file references). Both stores key file
references by `services/documents/catalog.py:reference_identity`. Private rows require unlocked credential access. iOS resolves
existing relocated Documents paths before deduplication and keeps the newest row.

Run `python3 dev.py test desktop test_unified_progress_core.py` for publication,
encryption and clear fences. Mobile adapter and native disposable probes cover
restoration after relaunch. Supported locators include page/zoom, scroll, UTF-16
line anchors and playback position, subject to revision compatibility.
