# Develop Plex integration

Plex integration handles server-data packages and read-only database comparison.
Package replacement and database matching are separate workflows with their
own recovery and validation contracts.

## Trace database comparison

**Debug → Plex - Compare Databases…** reaches
`Python/features/plex/database/queries.py` and `comparison.py`. Use copies of databases
when exploring the UI. The synthetic SQLite fixtures cover movie/episode
matching, missing relationships and supported schema differences:

```sh
python3 dev.py test desktop --exact-file Python/features/plex/tests/desktop/test_plex.py
```

`database/queries.py` opens SQLite read-only, defaults missing optional columns to null and rejects missing structural columns. `database/comparison.py` pairs movies by GUID and episodes by series identity, season and index. Optional hash matching still pairs each duplicate at most once.

## Package and restore behavior

**Manage PMS** requires a matching `<folder>-PMSDATA` remote under the selected credential context. `declaration.py` opens the dialog, `pms_data/folders.py` resolves paths, `pms_data/packages.py` handles files, `pms_data/package_publication.py` publishes them and `pms_data/actions.py` runs the dialog's commands. See [rclone transfers](../../rclone/development/transfers.md).

Stop Plex before packaging and restoring. Use an account that can access server data. Windows creates split `pms_data.7z.001` and exports registry settings. macOS creates `pms_data_mac.zip` and copies its plist. Linux creates `pms_data_linux.zip`. `PLEX_MEDIA_SERVER_APPLICATION_SUPPORT_DIR` points to the parent of `Plex Media Server`.

Stage and verify before publication. Unreadable source directories fail. `PackagePublication` keeps the old generation in `.logistics-plex-recovery-<id>`. Conflicts or rollback errors retain it and `journal.json`. Inspect before explicit `PackagePublication.recover(path)`. Recovery checks originals before removing published files and preserves changed files or occupied targets for manual resolution. No-overwrite moves and checkpoints support retry. Committed cleanup failure retains recovery data. Block clear, sync, rebuild and restore on recovery artifacts. Reviewed sync rechecks at launch.

Restore to a sibling staging directory. Reject overlap, links and ZIP entries outside `Plex Media Server/`. Keep legacy macOS archives readable. Unix restores modes without special bits. Keep logged `Plex Media Server.previous-<id>` until the server checks out. If final move fails, attempt to restore the original. Preferences and registry imports occur separately.

```sh
python3 dev.py test desktop --exact-file Python/features/plex/tests/desktop/test_plex_publication.py
```

Expect promotion and rollback retries to preserve originals and concurrent changes. Native registry, 7-Zip and Linux service ownership require host checks. See [operator workflows](../user/user.md) and [mobile availability](../user_mobile/user_mobile.md).
