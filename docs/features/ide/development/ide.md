# IDE architecture and implementation

Start with the [project settings walkthrough](development.md#follow-a-project-setting).

## Implemented contracts

`ProjectWorkspace` keeps one buffer per resolved file per project. Splits share source, undo and modified state. Cursor, selection and scroll belong to views. Detach the closing editor before Qt deletes it. Prompt once per buffer on close. Opens retain requested group and cursor, fall back to a surviving group and place the cursor before callbacks.

`desktop/layout_state.py` decodes the saved layout once at the start of restore. It queues opens with their saved cursor positions, then uses the decoded plan to apply scroll positions, tab selection, and editor-group widths against the live groups. The file tree's width is not part of the plan: `ui_toolkit/qt/pane_widths.py` keeps it (key `ide.browser`) in logical pixels once dragged; the legacy `splitter` entry is still written for older versions but not restored. Unavailable file records keep their saved data for a future restore. See [checkpoint admission](development.md#workspace-checkpoint-admission).

Git validates the working path before routing. IDE chooses the deepest registered root. Text Editor can serve as fallback. Historical Git previews remain selected.

## Tree, search and navigation

`project_tree/desktop/browser.py` wraps the shared lazy model. Rename blocks pending opens, autosave, cross-project ownership and collisions. It retargets open descendants, snapshots and watchers. Delete allows closed files and empty folders. `project_tree/desktop/git_status.py` overlays dirty buffers and clears stale data on failure. Project splits stay inside their workspace and cap at three columns.
The browser and Project Structure share recursive folder roles from
`projects/registrations.py` and palette-adjusted brushes from `projects/desktop/structure.py`.
Exclusions take precedence over source roots. The browser keeps excluded
directory rows visible and applies the same exclusions as search to file rows.
Roles stay recursive for search and tooltips, but `ProjectFolderRoles.marked()`
drives display. Every folder row draws the Notes Library folder artwork. Only a
folder listed as a source tints its icon, and its name keeps the theme text
color. Excluded folders at any depth tint both the icon and the name, and the
browser adds `excluded_row_color()` as the row background. `ProjectTree.drawRow()`
paints that background itself, because the theme's `QAbstractItemView::item`
stylesheet makes Qt ignore `BackgroundRole`. Git status, including
ignored folders, never colors a folder row and appears only in its tooltip. Files keep their Git colors, and files inside Git-ignored
folders inherit the ignored color.
On macOS the browser uses the shared vnode watcher to re-list affected expanded
directories through the existing model. Model indexes, filters and selection
stay in place.

`search/desktop/find_files.py` searches bounded snapshots, including live buffers, and rejects stale search and preview generations. The scanner publishes the first match during candidate discovery, so it can be opened while the worker continues. Opening a result closes the popup and requests cancellation. The poll retires the search and preview futures, and a replacement search clears its debounce timer when it starts. `analysis/queries.py` serializes Jedi calls. Publish only for the current revision, caret, project and view. Usage navigation caps at 200 project results. Editing remains available without Jedi.

`search/text_search.py` supplies the shared directory cache to `commonUtils.search.files`.
Find in Files reuses saved child names for unchanged folders and enumerates
changed or uncached folders, keeping project exclusions and file masks. It does
not start an index build or wait for background indexing. The database contains
names/metadata, so text matching still reads current files or unsaved buffers.

## Markdown, markers and autosave

Markdown splits share source and source undo. Formatted undo is per-view. Positions use source UTF-16 offsets. Local links carry view modes. See the [shared embedding contract](../../../../Python/commonUtils/docs/development/reference/ui/markdown/markdown.md?checkout#internal-ownership-and-embedding-contracts).

Markers use a verified Git index or saved baseline. Hunk revert is undoable. Staging requires buffer/disk agreement and reviewed complete Git hunks. Autosave captures a snapshot and keeps newer changes dirty. Active writes block final close, manual save and reload. Explicit save or reload resumes autosave after failure.

The workspace watches open files and available parent directories. On replacement
or recreation it re-arms the file watch. Worker reads apply only to the same
buffer and baseline. Clean reload preserves each view’s cursor, selection and
scroll where possible. Dirty buffers keep their draft and show a notice.
Manual and delayed saves use the same guarded publication. The writer stages
the draft beside the target, moves the actual disk entry into private staging
and verifies it, then publishes without replacing an entry created by another
writer. If restoration is blocked, staging retains the displaced file and the
conflict reports its path.

## Validation

Run from the repo root.

```sh
python3 dev.py test desktop --exact-file Python/features/ide/tests/desktop/test_ide_find_files.py
```

Expect live-buffer navigation, shared-index reuse, retry, stale-result suppression and close cancellation. Shared `test_search.py` covers changed-folder fallback, exclusions, links and result limits. For other changes, use `Python/features/ide/tests/desktop/test_ide_browser.py`, `test_ide_markdown.py`, `test_ide_links.py`, `test_ide_usages.py` or `test_ide_drag.py`. Use `Python/features/ide/tests/desktop/test_ide_external_edits.py` for watcher and save-race coverage. Shared markers and autosave use `Python/tests/ui_toolkit/test_editor_changes.py`.

Run `python3 dev.py test desktop test_ide_search_load.py` for the extended timing
check. It uses a generated project in the desktop Hub with an empty or prebuilt
directory cache. It repeats the search with idle, indexing, approved local
transfer and combined workloads. Completion trials use a folder mask and Escape
trials cancel a whole-project search after its first hit. Native and offscreen
runs report queue, worker, first openable result, final delivery, Escape and
retirement timings. Fedora can use Xvfb for the XCB backend. On macOS the
native run needs the foreground: a native trial that fails after another app
takes the foreground is reported as skipped, and the offscreen run still gates
every trial. To time unmasked
completion, run the probe module with `--measure --full-completion` in the
desktop test environment.
