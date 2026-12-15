# Developing the rclone feature

rclone supplies the remote storage used by Cloud browsing, transfers and
LocalCrypt copies. Desktop calls the rclone CLI. Android and iOS use the
embedded Go bridge. Credential loading is the entry point for remote access
and sets the lifetime of grants used by browsers, transfer jobs and readers.

## Follow credential import and unlock

**Settings → Connections → Cloud credentials → Import credential ZIP…** (`desktop/settings/accounts.py` hosts `RclonePage`) calls
`credentials/packages.py:import_credential_package` through `desktop/page.py:RclonePage`.
Import validates and copies the encrypted ZIP and selects the imported
package. Unlock is a separate action that loads credentials for use. The
desktop tests exercise import without unlocking, identical reimport, and
preservation of existing bytes when a different package has the same name.

```sh
python3 dev.py test desktop --exact-file Python/features/rclone/tests/desktop/credentials/test_credential_import_ui.py
```

## Find the owner

| Change | Guide |
| --- | --- |
| Import, unlock, lock, forget | [Credential loading and lifetime](credentials.md) |
| Compare, approve, execute | [Transfers](transfers.md) |
| Offline encrypted mappings and saves | [LocalCrypt](localcrypt.md) |
| Online listings and readers | [Remote browsing](remote-browsing.md) |
| Mounted folders (FUSE sub-feature) | [FUSE mounts](fuse.md) |

Under `Python/features/rclone/`, `credentials/` holds credential packages, sessions, retention and their desktop and mobile controls; `remote/` read-only remote access, the native bridge and mobile remote browsing, downloads and recovery; `smb/` Home Server SMB connections; `transfers/` Pull and Push; `localcrypt/` encrypted local copies and storage locations; and `composition/` the application services. `desktop/` keeps the rclone settings page and `mobile/` the remote activity, controller, host hooks and per-client service composition.

Desktop `declaration.py` registers sources, actions and settings.
`config/config.ini` holds the download-version defaults shown under
**Settings → Features → rclone** (personal overrides keep
`configuration/features/rclone/config.ini`); `config/rclone_conf.py` owns
rclone's own config folder (`~/.config/rclone`) and its `.conf` files.
`services/personal_paths.py:get_marc_dropbox_root()` keeps the historical Windows B-drive and
home-directory fallback that desktop credential discovery uses.
Update `mobile_sources.json` when adding imports needed in the mobile build.

## Mobile ownership

`mobile/service.py` composes services. Controllers adapt workflows to controls; workflows own cancellation and stale-result rejection. Reopen after credential lock/replacement to obtain a fresh grant.

The related desktop owner is [Dropbox](../../dropbox/development/development.md).
