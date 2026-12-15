# Remote browsing and uploads

Enter through **Workspaces → Cloud**, **Workspaces → Server** or desktop
**File Browser → File → Open Remote…**. See [Transfers](transfers.md) for Push/Pull
and [LocalCrypt](localcrypt.md) for encrypted offline copies.

## Desktop browser and unlock

`RemoteBrowserView` clones `RemoteLocation` with account, remote and relative path intact. `credentials/desktop/workspace_unlock.py:WorkspaceUnlockView` uses cancellable ZIP preparation and publishes only while active. Invalid passwords stay inline; source changes retire callbacks. Standalone uses its unlock dialog. Workspaces restores loaded/saved sources and remembered sessions; local copy associations alone create no Cloud placeholders.

Use isolated child credentials, process-private aliases and null config. Check saved revisions and live grants before/after I/O. Readers keep leases beyond tab closure; revocation retires existing readers. CLI failures expose sanitized recovery or exit status, with revocation taking precedence. Keep remote paths out of local mutations, indexes and external launchers.

For **Download locally…**, see [selected-item transfers](transfers.md#download-selected-items).

## Desktop drop uploads

`remote/desktop/uploads.py:RemoteUploads` is the remote tab's `move_actions` drop
destination (`upload_only`), so `desktop/browser/drop_targets.py` always copies and
rejects private or remote sources. It lists the destination on a worker, asks
once through `replace_choice` (Replace, Skip Existing, Cancel), then uploads.
`RemoteResources.upload` relies on rclone: files use `copyto`, which overwrites
only with a completed upload. Replaced folders use `sync` (new ones `copy`), with
`--create-empty-src-dirs`. Sync makes the folder an exact copy and deletes extra
old entries only after successful transfers; rclone skips deletions after errors.
A file/folder type clash is refused, and nothing is removed.

Direct SMB connections open the same `RemoteLocation` and provider as other
rclone remotes, including drop uploads. The connection row lists the shares and keeps browse scope
independent of local folders with the same name. SMB diagnostics distinguish
unreachable servers, rejected sign-in and missing shares without exposing raw
rclone output. Validate with loopback-only generated shares and a disposable
profile. Compare path and directory flags with the mobile native bridge and
exercise credential revocation while the desktop browser and a reader are open.

## Mobile listings and connection admission

`remote/mobile/browser_workflow.py` owns captured-location requests; `CloudBrowserPresentation` adapts controls. Restore a failed listing only for the same host, client and credential generation. `mobile/activity.py` owns status and rejects late callbacks. Online rows skip thumbnails; identity checks and native decoding run off the UI thread.

A listing in flight publishes `RemoteBrowserState.abandon_listing`. The app's route change (`LogisticsMobile._cancel_abandoned_cloud_listing`) calls it when the new screen or tab no longer contains the Cloud browser; the listing then restores the previous folder silently. The browser has no Cancel button, and its **Search this folder** opens as a field above the list (`_open_inline_search`), since a field placed in iOS's navigation bar action row is not shown.

Loaded and retained packages supply Cloud rows. A matching copy scopes only its own account; stale mappings leave the loaded remote accessible while transfer identity checks still hold. Resolve aliases and published fingerprints before native probes. Test mixed saved/session credentials and duplicate remote names with `test_multi_credentials.py` and `test_folder_discovery.py`.

## Mobile reader opening and cache

`remote/mobile/readers.py:RemoteReaders` hands off an independent grant. `remote/mobile/source.py:RemoteSource` owns revision-bound ranges and remains re-exported by `readers`. EPUB/ZIP uses `remote_cache_open` to fetch a validated RAM snapshot (128 MiB per file and across the shared cache); member reads use opaque tokens without further network I/O. Release on failure, close or revocation. Keep plaintext out of temporary files. [Reader lifecycle](../../../development/architecture/document-storage.md#trace-a-mobile-provider-reader)

Remote editors and metadata saves are read-only. Unsupported files offer a local copy. Archive password retry binds the item and generation and clears the field. [Selected-item transfers](transfers.md#download-selected-items)

## Mobile document history

Saved credentials need matching fingerprints for ordinary history. Protected session lists use AES-256 ZIPs keyed by the original ZIP password in native memory. Store references only, scoped by package and window. Clear on Forget and preserve malformed archives for recovery. Reopen online history with current loaded credentials, while offline copies still require matching identities.

## Native connection and archive errors

Go `main.go:clients` retains backend lifetimes, detaches cancellation hooks on normal completion and retires contexts on cancellation. `remoteRootFs` checks rooted identity, including colon-bearing paths. `crypt_stream.go:archiveContents` reports cancellation/deadline separately from inner passwords and sanitizes unencrypted member failures. Check `backend_lifetime_test.go`, `operation_scope_test.go` and `file_archive_test.go`.

## Remote reader validation

```sh
python3 dev.py test desktop --exact-file Python/features/rclone/tests/desktop/remote/test_remote_browser.py
python3 dev.py test mobile --exact-file Python/features/reading/tests/mobile/pdf/test_remote_readers.py
```

Desktop synthetic CLI cases require pinned rclone. Mobile stubs cover recovery, bounds and revocation. Go `remote_document_test.go` covers native ranges, revision checks and cancellation; use `LOGISTICS_REMOTE_BRIDGE` with `test_remote_bridge_native.py` for a rebuilt host library.
