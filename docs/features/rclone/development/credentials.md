# Credential loading and lifetime

`composition/service.py:CredentialService` owns admission. `credentials/desktop_publication.py:DesktopCredentials` and `credentials/mobile/adapter.py` own publication.

## Desktop credential import and unlock presentation

`credentials/packages.py:import_credential_package` copies a validated ZIP (1 MiB cap) without extraction, reuses identical bytes and rejects same-name replacements atomically. Discovery/import prefer the configured Dropbox credential root when present, otherwise the local root. `desktop/page.py:RclonePage` uses cancellable refresh and preserves rows and selection on failure. `credentials/desktop/unlock.py` offers session or persistent unlock; existing saved config survives session-only unlock. [Import UI check](development.md#follow-credential-import-and-unlock)

## Prepare and publish credentials

`prepare_load` validates in memory and returns a service-owned one-use admission. `unlock` publishes it; `load` combines both. Pass passwords separately; keep them out of requests, results and logs. Desktop requires protected credential TXT members and captures ZIP revision/digest plus validated crypt settings. Persistent writes atomically publish per-package `.conf`; session-only uses virtual `.session` paths without plaintext extraction. Desktop publishes sessions on the GUI thread. Revocation, competing publication and cancellation invalidate pending work before commit. Committed credentials survive post-commit cancellation.

Native `credentials/mobile/loading.py` adapts ZIP, vault and SMB admission. Active network/local-reader scopes return `credentials_busy`; retry when idle. Import performs no online I/O. Go `credential_sets.go` copies alias maps while live token updates keep origin-generation checks. Retention stores the original protected ZIP via `NativeCredentialRetention`, validates package identity and captured generation, and reports storage failure independently of successful load. Diagnostics exclude exception text, payload and credential values. [Backend lifetime](remote-browsing.md#native-connection-and-archive-errors)

## Forget and lock

Lock retires access and keeps saved credentials and ZIPs. Native lock covers all loaded packages. Forget serializes with publication. Desktop selected-package Forget removes both saved and live credentials; Clear All removes directly contained saved configs, including legacy `rclone.conf`, while preserving session-only packages. Preserve source ZIPs and offline copies. Native Forget erases live credentials, vault, retained ZIPs and encrypted lists across scenes. Continue independent cleanup after failures, enumerate owned blobs even with a damaged index, keep the index for retry if cleanup fails, and report partial erasure. Navigation waits for worker retirement.

```sh
python3 dev.py test desktop --exact-file Python/features/rclone/tests/desktop/credentials/test_credential_service.py
```

## Remembered desktop session destinations

`remote/desktop_catalog.py` stores schema, ZIP path and remote names in `<account>.session.json`. Lock retains it; Forget removes it. Saved configs suppress duplicate inactive placeholders. Legacy visibility still applies. `WorkspaceUnlockView` resumes the selected route. Check `test_credential_catalog_desktop.py` and `test_folder_sources_ui.py`.

## Mobile SMB connections

Direct SMB shares live in the native `Network shares` and `Session network
shares` packages. `add_smb` appends one remote and `remove_smb` removes one,
reinstalling the package or forgetting it when it becomes empty. Both publish
under the credential lock and advance the credential epoch. `CloudClient.remove_smb`
attaches the device vault first so a saved share can be removed while locked.
`SMBSettings` in `features/rclone/smb/mobile/connection.py` owns the **SMB shares** section of **Settings → Connections**
and prunes the matching `remote_packages` associations. Desktop removal uses
**Forget connection…** from the server menu (below).

## Desktop SMB connections

`smb/desktop_servers.py` validates SMB host and NTLM account settings, obscures the
password via rclone's standard input and probes the share root with private
credentials. `CredentialService` admits the result only after a successful probe.
The Home Server record keeps the connection name and, when requested, an
AES-256 ZIP encrypted with the user's passphrase. Each connection has its own
virtual session path under the app profile. Disconnect and Lock All revoke its
grant and retire dependent browsers, readers and transfers. Reconnect admits a
new generation. Forget also removes the connection record.

```sh
python3 dev.py test desktop --exact-file Python/features/rclone/tests/desktop/smb/test_desktop_smb.py
```

## Mobile credential import

`credentials/mobile/panels.py` builds the buttons; `remote/mobile/browser_view.py` presents connection, picker and password routes. `credentials/mobile/presentation.py:CredentialWorkflow` opens the system picker first through its import steps in `credentials/mobile/package_import.py`. Protected ZIPs take the password route; plain ZIPs go directly to Session-Only/Persistent. Retries reuse the admitted ZIP and choice. Route retirement advances the import epoch and clears pending ZIP, choice and password. Guard callbacks by epoch, client, route and generation through native submission. A stale view skips presentation, metadata and retention after commit. Compatibility callers can import without widgets. A mismatched unlocked package cannot resume a transfer.

```sh
python3 dev.py test mobile test_cloud_import_ui.py
python3 dev.py test mobile test_background_credential_refresh.py
python3 dev.py test mobile test_workflow_ownership.py
```

Expect protected/plain import, retry, stale-result rejection and compatibility forwarding. Use synthetic ZIPs in the disposable native runner to verify actual picker cancellation, password clearing, restore and Forget.

## Embedded credential contexts

`mobile_build/rclone_bridge/` links pinned rclone and AES/ZipCrypto support. The ZIP chooser copies up to 1 MiB while its grant is held. Load clears the password, keeps input for retry after failure and releases the ZIP after success. Remote selection is explicit.

`credential_sets.go` admits up to 32 packages. Aggregate aliases delegate to the original package, with collisions disambiguated by package identity. Crypt lookups stay inside that package. Stable connection hashes let existing copies resolve the same account. Saved contexts persist in the encrypted vault; session contexts remain memory-only. LGCV1 is readable and multi-package saves use LGCV2. `CloudClient` serializes publication and state epochs across scenes. Lock clears all contexts; generation checks reject late operations.

## Home credential unlock

`home_unlock_candidates` filters loaded and Legacy-hidden names using retained metadata. Home and Files unlock for the session, clearing passwords and resolving private edits. Home unlock returns to Home.
