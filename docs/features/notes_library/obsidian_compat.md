# Obsidian compatibility

[Notes Library guides](notes_library.md)

Notes Library reads and edits Obsidian vaults, opens them in the Obsidian app
on desktop, and supports these Obsidian formats and plugin syntaxes. All of
this is the **Obsidian compatibility** sub-feature of Notes Library
(`notes_library.obsidian_compat`), in
`Python/features/notes_library/subfeatures/obsidian_compat/`.

## Turn Obsidian compatibility on or off

It is on by default. Turn it off under **Settings → Features → Notes Library →
Sub-features → Obsidian compatibility** (on Android and iOS, the same switch is
on the Notes Library feature page). While it is off:

- a folder holding only `.obsidian` is no longer a Notes Library, and the
  vault's attachment folder, exclusions and property types are not used;
- Kanban boards open as the Markdown notes they are stored in, `.base` files
  open as ordinary files, and Dataview blocks show as written;
- **Base** and **Kanban** leave the New document menus, and the Workspaces
  **Open … Vault** action disappears.

Notes, canvases and boards keep working, and nothing in the library changes.
Turning it back on takes effect without a restart.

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
- Notes with `kanban-plugin` frontmatter open as boards; see [Kanban boards](user/kanban.md).
- `dataview` (query language) and `dataviewjs` blocks in notes render their results;
  see [Data views](#data-views) and [the user guide](user/user.md#json-data-views-in-notes-library).
- From `.obsidian/app.json` the library honours `attachmentFolderPath` (until the library
  chooses its own attachment folder) and `userIgnoreFilters` (left out of the Neural view
  and search). Property types come from `.obsidian/types.json` when it exists, and choosing
  a type in the Properties panel updates it. Workspaces and the mobile Documents hub treat a
  folder holding `.obsidian` as a Notes Library.

## Data views

Notes Library runs the Dataview plugin's `dataview` and `dataviewjs` blocks in reading
mode with an independent implementation. Blocks run in a disposable browser worker
with no network, DOM or write access; the host answers its read requests (page
index, note metadata, queries, `dv.io.load`, `dv.view`). Both kinds of block render
through the same list, table and note-link output, and errors show inline as
`Data view error: …`. Wikilinks in displayed string values link to notes when they resolve within the library, including `dv.fileLink()` values joined with labels or indentation.

### Query language (`dataview` blocks)

The host parses and evaluates each query over the library's notes:

- Query types: `LIST`, `LIST expr` (shown as `link: value`), `LIST WITHOUT ID expr`,
  `TABLE expr [AS "Name"], …` and `TABLE WITHOUT ID …`. The first column is `File`, or
  the group name after `GROUP BY` (`Group` without `AS`).
- Commands, applied in written order: `FROM`, `WHERE`, `SORT expr [ASC|DESC], …`,
  `LIMIT n`, `GROUP BY expr [AS name]` (rows get `key` and `rows`, groups sorted by key;
  a grouped `LIST` nests each group's notes) and `FLATTEN expr [AS name]`. Lines that
  start with `//` are comments.
- Sources: `""` (every note), `"folder"` (folder tree or one file), `#tag` (with nested
  tags), `[[note]]` (notes linking to it), `[[]]` (this note) and `outgoing([[note]])`,
  combined with `and`, `or`, `-`/`!` and parentheses.
- Expressions: numbers, `"text"`, `true`/`false`/`null`, `[lists]`, `{objects}`,
  `[[links]]`, fields (property names, case- and space-insensitive), `file.*`,
  `this.*` (the note holding the block), `row`, member access and `[index]` (on lists
  it collects the field from every item; on links it reads the linked note), `+ - * / %`
  (`+` joins text, adds durations to dates), `= != < > <= >=`, `and`/`&&`,
  `or`/`||`, `!`, unary `-` and lambdas `(x) => expr`. `date(today)` and `dur(1 day)`
  accept unquoted words.
- Functions: `startswith`, `endswith`, `contains`, `icontains`, `econtains`,
  `containsword`, `regexreplace`, `regexmatch`, `regextest`, `lower`, `upper`,
  `replace`, `split`, `join`, `substring`, `truncate`, `padleft`, `padright`,
  `length`, `default`, `ldefault`, `choice`, `round`, `floor`, `ceil`, `trunc`,
  `min`, `max`, `sum`, `product`, `average`, `date`, `dur`, `dateformat`,
  `striptime`, `link`, `embed`, `elink`, `meta`, `number`, `string`, `list`/`array`,
  `object`, `filter`, `map`, `reduce`, `sort`, `reverse`, `flat`, `unique`, `all`,
  `any`, `none`, `nonnull`, `firstvalue` and `typeof`.
- Results: text, numbers and booleans as written, links as note links, lists
  comma-separated, dates as `MMMM dd, yyyy`, durations as `1 day, 2 hours`, missing
  values as `-`, and `No results to show.` for an empty result.

Query gaps: `TASK` and `CALENDAR` queries, `csv()` sources, inline `key:: value`
fields, `file.tasks`/`file.lists`, Luxon date formats other than the common
`dateformat` tokens, month/year durations (counted as 30/365 days) and per-row
errors other than in `WHERE` (a `WHERE` row that fails is dropped; the block fails
only when every row does). Regular expressions use Python's engine with JavaScript
group names and `$1`/`$&` replacements; patterns are limited to 512 characters and
searched text to 64 KiB. Queries are limited to 16 KiB, 64 nesting levels, a fixed
evaluation step budget and 10,000 result rows.

### Scripts (`dataviewjs` blocks)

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

Other `dv` members: `current()`, `page(path)`, `pagePaths`, `execute(query)` (renders a
query), `query(query)` and `tryQuery(query)` (return its result), `fileLink(path, embed,
display)`, `sectionLink`, `blockLink`, `array`, `isArray`, `compare`, `equal`, `date`
(ISO text, `today`, `now`, `tomorrow`, `yesterday`, a link's day), `list`, `table`,
`header`, `paragraph`, `span`, `el` (`p`, `div`, `span`, `h1`–`h6`, `strong`/`b`,
`em`/`i`, lists and links), `container.createEl`, `io.load`, `view` and
`app.vault.getMarkdownFiles()`. `app.vault.getFiles()` includes other visible library
files such as boards and bases. `app.vault.getRoot()` exposes the folder tree through
`children`. File and folder paths are relative to the open library, and `parent`
points to the containing folder. Lists and table cells show links as note links, arrays
comma-separated and dates as `MMMM dd, yyyy`.

Known gaps: dates are JavaScript `Date` objects rather than Luxon values (no
`toFormat`, durations or `dv.luxon`); tasks and list items (`file.tasks`,
`file.lists`, `dv.taskList`), inline `key:: value` fields, `dv.io.csv`, embeds and
section targets of links (they open the note), `file.starred` (always false) and
links to missing notes in `file.outlinks` are not supported. Unsupported `dv` members
show a block error.

## Plugins

Formats that an Obsidian community plugin defines live under
`subfeatures/obsidian_compat/plugins/`, one folder per plugin:

- **Dataview** (`plugins/dataview/`): `dataview` and `dataviewjs` blocks; see [Data views](#data-views).
- **Kanban** (`plugins/kanban/`): Markdown notes with `kanban-plugin` frontmatter open as
  boards; see [Kanban boards](user/kanban.md).

Formats of Obsidian itself, such as Bases tables (`bases/`), and vault handling
(`vaults/`) stay at the top of `obsidian_compat/`.

## Code and tests

Notes Library never imports this package. `__init__.py` holds the sub-feature's
`register()` (the vault folder actions and the **Base** launcher, in
`declaration.py`) and `install()`, which fills Notes Library's extension slots
from `extension.py`: the Base and Kanban document types, the vault settings and
the Dataview note views (see `features/notes_library/core/extensions.py`).

| Area | Path under `subfeatures/obsidian_compat/` |
| --- | --- |
| Finding vaults, registering them and opening Obsidian | `vaults/detection.py`, `vaults/registry.py`, `vaults/launch.py`; Workspaces actions in `vaults/folder_actions.py` |
| Dataview blocks | `plugins/dataview/blocks.py` (block plans), `plugins/dataview/file_access.py` (the `ViewFiles` read broker), `plugins/dataview/js_runtime.py` (the worker, its data arrays and `dv` object, and the page bridge helpers), `plugins/dataview/dql/` (`parser.py`, `evaluate.py`, `functions.py` for `dataview` queries), `plugins/dataview/pages.py` (page fields and metadata from the link catalog), `plugins/dataview/values.py` (links, dates, ordering and the worker value format), `plugins/dataview/desktop/views.py`, `plugins/dataview/mobile/views.py` |
| Kanban boards | `plugins/kanban/` (`board.py` model and session, `surface.py`, `keymaps.ini`, the board page in `assets/`), editors in `plugins/kanban/desktop/editor.py` and `plugins/kanban/mobile/editor.py` |
| Bases tables | `bases/` (`config.py`, `expression.py`, `query.py`, `surface.py`, `assets/`), editors in `bases/desktop/editor.py` and `bases/mobile/editor.py` |
| `.obsidian` settings | `vault_config.py` (`VAULT_FOLDER`, attachment folder, exclusions), `property_types.py` |
| Notes Library slots and launchers | `extension.py`, `declaration.py`; the switch is covered by `tests/desktop/test_obsidian_compat_switch.py` |

`vaults/registry.py:_write_registry` publishes a registration while preserving unknown
fields and detecting concurrent writes. `vaults/launch.py` revalidates the vault, checks
whether Obsidian must close and dispatches the URI. First registration uses atomic
no-replace publication; if URI dispatch fails, retrying reuses the saved ID. Windows uses
AppData and `os.startfile`, macOS Application Support and `open`, Linux native XDG,
Flatpak or Snap with `xdg-open`. Registry selection follows the registered URI handler,
then the most recently modified existing registry; without either it prefers Flatpak,
Snap, then native.

```sh
python3 dev.py test desktop --exact-file Python/features/notes_library/subfeatures/obsidian_compat/tests/desktop/test_notes_library_obsidian_vaults.py
python3 dev.py test desktop --exact-file Python/features/notes_library/subfeatures/obsidian_compat/tests/desktop/test_notes_library_dataview_query.py \
  --exact-file Python/features/notes_library/subfeatures/obsidian_compat/tests/desktop/test_notes_library_dataview_worker.py
```
