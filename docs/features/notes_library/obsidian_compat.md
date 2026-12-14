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
- `dataviewjs` blocks in notes render their results; see [Data views](#data-views)
  and [the user guide](user/user.md#json-data-views-in-notes-library).
- From `.obsidian/app.json` the library honours `attachmentFolderPath` (until the library
  chooses its own attachment folder) and `userIgnoreFilters` (left out of the library graph
  and search). Property types come from `.obsidian/types.json` when it exists, and choosing
  a type in the Properties panel updates it. Workspaces and the mobile Documents hub treat a
  folder holding `.obsidian` as a Notes Library.

## Data views

Notes Library runs the Dataview plugin's `dataviewjs` blocks in reading mode with
an independent implementation of its read-only API. Scripts run in a disposable
browser worker with no network, DOM or write access; the host answers its read
requests (page index, note metadata, `dv.io.load`, `dv.view`).

`dv.pages(source?)` returns a data array. Supported members: `where`/`filter`, `map`,
`flatMap`, `mutate`, `sort(key, direction, comparator)`, `sortInPlace`,
`groupBy(key)` (`{key, rows}` groups sorted by key), `distinct`, `limit`, `slice`,
`concat`, `indexOf`, `find`, `findIndex`, `includes`, `join`, `first`, `last`,
`every`, `some`, `none`, `forEach`, `to`/`into`, `array()`, `values`, `length`,
indexing (`pages[0]`), iteration and swizzling (`pages.file.name` collects and
flattens a field). Sources: `""` or none (every note), `"folder"` (folder tree or one
file), `#tag` (including nested tags), `[[note]]` (notes linking to it) and
`outgoing([[note]])`, combined with `and`, `or`, `-` and parentheses.

Pages expose `file.name`, `path`, `folder`, `ext`, `link`, `size`, `tags` (with parent
tags), `etags`, `inlinks`, `outlinks`, `frontmatter`, `aliases`, `day` (a date in the
name or a `date` property), `mtime`/`ctime` where the storage reports them, and every
property at top level. Property values that are wiki links become links. Names, paths
and folders arrive first; the first read of a property, tag or link fetches every
note's metadata from the library's link catalog and runs the block again, so blocks
that only use names and folders never read note contents.

Other `dv` members: `current()`, `page(path)`, `pagePaths`, `fileLink(path, embed,
display)`, `sectionLink`, `blockLink`, `array`, `isArray`, `compare`, `equal`, `date`
(ISO text, `today`, `now`, `tomorrow`, `yesterday`, a link's day), `list`, `table`,
`header`, `paragraph`, `span`, `el` (`p`, `div`, `span`, `h1`–`h6`, `strong`/`b`,
`em`/`i`, lists and links), `container.createEl`, `io.load`, `view` and
`app.vault.getMarkdownFiles()`. Lists and table cells show links as note links, arrays
comma-separated and dates as `MMMM dd, yyyy`.

Known gaps: dates are JavaScript `Date` objects rather than Luxon values (no
`toFormat`, durations or `dv.luxon`); tasks and list items (`file.tasks`,
`file.lists`, `dv.taskList`), inline `key:: value` fields, `dv.io.csv`, embeds and
section targets of links (they open the note), `file.starred` (always false) and
links to missing notes in `file.outlinks` are not supported. Unsupported `dv` members
show a block error.

## Code and tests

| Area | Path under `obsidian_compat/` |
| --- | --- |
| Finding vaults, registering them and opening Obsidian | `vaults/detection.py`, `vaults/registry.py`, `vaults/launch.py`; Workspaces actions in `vaults/folder_actions.py` |
| Dataview blocks | `dataview/query.py` (block plans and the `ViewFiles` read broker), `dataview/script.py` (the worker, its data arrays and `dv` object), `dataview/pages.py` (page fields and metadata from the link catalog), `dataview/values.py` (links, dates, ordering and the worker value format), `dataview/desktop/views.py`, `dataview/mobile/views.py` |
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
