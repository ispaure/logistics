# Obsidian compatibility

[Notes Library guides](notes_library.md)

Notes Library reads and edits Obsidian vaults, opens them in the Obsidian app
on desktop, and supports these Obsidian formats and plugin syntaxes. All of
this lives in `Python/features/notes_library/obsidian_compat/`.

## Open a vault in Obsidian (desktop)

1. Install and launch Obsidian once, and keep **Notes Library** enabled in Logistics Features.
2. Select the containing local folder on **Workspaces** and choose **Open "VaultName" Vault**.
3. If prompted, quit Obsidian completely and retry so Logistics can register the vault in `obsidian.json`.

Discovery looks for `.obsidian` directories up to two levels below the selected folder.
If opening fails, check that Obsidian handles `obsidian://` links and that the vault and
registry are accessible. Invalid registry JSON is reported and preserved. Linux supports
native, Flatpak and Snap handlers.

## Vaults on mobile

For local or unlocked LocalCrypt vaults, open **Documents → Libraries** and choose the
vault under **Notes**; a folder holding `.obsidian` opens as a Notes Library. See
[library discovery](user_mobile/user_mobile.md#notes-library-and-documentation-library).
Download cloud copies locally first. Launching Obsidian and Obsidian plugins are not
available on mobile.

## Supported formats and syntax

- `.canvas` files (JSON Canvas) open in the canvas editor; see [the user guide](user/user.md).
- `.base` files open as tables; see [tables and properties](user/bases.md).
- `dataview` and `dataviewjs` blocks in notes render their results; see
  [the supported `dataviewjs` subset](user/user.md#json-data-views-in-notes-library).
- From `.obsidian/app.json` the library honours `attachmentFolderPath` (until the library
  chooses its own attachment folder) and `userIgnoreFilters` (left out of the library graph
  and search). Property types come from `.obsidian/types.json` when it exists, and choosing
  a type in the Properties panel updates it. Workspaces and the mobile Documents hub treat a
  folder holding `.obsidian` as a Notes Library.

## Code and tests

| Area | Path under `obsidian_compat/` |
| --- | --- |
| Finding vaults, registering them and opening Obsidian | `vaults/detection.py`, `vaults/registry.py`, `vaults/launch.py`; Workspaces actions in `vaults/folder_actions.py` |
| Dataview blocks | `dataview/query.py` (DQL plans and the `ViewFiles` reader), `dataview/script.py` (the `dataviewjs` worker and its `dv` object), `dataview/desktop/views.py`, `dataview/mobile/views.py` |
| Bases tables | `bases/` (`config.py`, `expression.py`, `query.py`, `surface.py`, `assets/`), editors in `bases/desktop/editor.py` and `bases/mobile/editor.py` |
| `.obsidian` settings | `vault_config.py` (`VAULT_FOLDER`, attachment folder, exclusions), `property_types.py` |

`vaults/registry.py:_write_registry` publishes a registration while preserving unknown
fields and detecting concurrent writes. `vaults/launch.py` revalidates the vault, checks
whether Obsidian must close and dispatches the URI. First registration uses atomic
no-replace publication; if URI dispatch fails, retrying reuses the saved ID. Windows uses
AppData and `os.startfile`, macOS Application Support and `open`, Linux native XDG,
Flatpak or Snap with `xdg-open`. Registry selection follows the registered URI handler,
then the most recently modified existing registry; without either it prefers Flatpak,
Snap, then native.

```sh
python3 dev.py test desktop --exact-file Python/tests/editing/test_notes_library_obsidian_vaults.py
```
