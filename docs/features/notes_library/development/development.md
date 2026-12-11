# Notes Library development

Notes Library opens a folder of documents as one library. Files, Search and
Links lead to documents under that root while the active document pane
retains its draft and navigation history. Desktop has a Notes Library
destination. Android and iOS discover marked local and unlocked LocalCrypt
libraries in Documents. The [feature guides](../notes_library.md) show how
to open and navigate a library.

## Trace a search within the library

Open a temporary library with `needle2.md`, `needle10.md` and a
`Body.md` containing “needle”. In document search, the two filename hits
precede the body hit and the numeric part of each filename determines their
order. Filename search only returns the two named files.
In `Python/features/notes_library/library_files.py`, `search` collects the
matches and `ranked_search_rows` orders them. The folder suite verifies
the order and fails if a filename-only search reads a note body.

```sh
python3 dev.py test desktop --exact-file Python/tests/editing/test_notes_library_folders.py
```

## Notes document ownership

`register`, `notes_actions.py` and `ui/page.py` own desktop entry points. `ui/landing.py` is the empty-workspace start view: one primary Open Folder action, local folder drops and Recent libraries derived from the Recent catalog's `editor: notes` rows (deduplicated by library root, reopened through `document_catalog.reopen`). Explicit Open Folder accepts unmarked folders; browser discovery requires `.noteslibrary` or `.obsidian`. Reopen focuses the same normalized root/provider identity. Disable blocks new opens while pending sessions can save or close.

`notes.py` routes Markdown, source, JSON Canvas, Bases and enabled notebooks. `DocumentResource` owns revision-checked writes and preserves encoding, BOM and line endings. The preview service handles images and PDFs; video hands off while retaining the current document. See [shared authoring and source editing](../../text_editor/development/development.md).

### JSON Canvas

The `json_canvas.py` source model preserves unknown JSON values, stable IDs, optional omissions and source stacking order. Only editable fields enter the WebView. A save merges those fields into the original JSON and publishes with the same `DocumentResource` that read the file. Viewport and selection live in the WebView. The two adapters retire the document, cancel queries and discard private state on close or revocation. [JSON Canvas 1.0](https://jsoncanvas.org/spec/1.0/)

`canvas_assets/` draws visible cards and connections. File previews use admitted vault-root paths, a bounded in-memory image cache and existing file services. The Canvas file picker and `.base` projection receive the host visibility predicate. The desktop and mobile JSON Canvas suites cover the normal open route, moves, history, external saves and lock. The focused `notes-workspace` probe runs Canvas, Bases and Graph in separate synthetic vaults. Its Canvas check exercises note previews, pinch, history, conflict retention and an edit to a board with 2,048 cards and 2,047 connections. Run it through `mobile_build.validation.document_storage_tools` with a disposable iOS simulator or an Android emulator with `--android-gpu host`.

## Graph rendering and search

`graph.py:GraphFeed` reads the admitted provider inventory. The
`ConnectionIndex` caches parsed metadata by revision. Links in the note body
and frontmatter share the same edge set. An edit updates the affected nodes
and edges. An unscoped change reconciles the inventory. Keep file exclusions
and provider visibility in both paths.

`graph_view/worker.js` owns search, layout and picking. It requests document
bodies on demand for text filters and token ranges for block, section and task
filters. `graph_view/view.js` renders through WebGL and provides the paged
Nodes list. During active pan or zoom, keep camera movement responsive by
holding positions and deferring label work. Retiring the graph cancels queries
and rejects stale actions. The provider lease stays alive until pending reads
have exited.

```sh
python3 dev.py test desktop --exact-file Python/tests/editing/test_notes_graph.py
python3 dev.py test mobile --exact-file mobile_build/tests/editing/test_notes_library_graph_mobile.py
```

The host tests cover link updates, exclusions, query scopes, worker filters and
retirement. For performance, use `notes_graph_desktop_probe.py` with Build
Manager scratch. Use the native `notes-workspace` probe for mobile WebView
painting, viewport and touch. [Library graph controls](../user/graph.md)

## Navigation, search and links

- `ui/notes_library.py` shares Files, Search and Calendar across tabs. `ui/document.py:NotesDocumentPane` owns each tab's editor, history, Links and lease. Normal navigation resolves Save/Discard/Cancel. Explicit new-tab navigation opens or focuses a separate pane.
- `library_files.search` cancels work on scope switches, restores each scope's query and invalidates results on mutation. Ordinary local filename search publishes saved names before per-hit filesystem validation, retaining that list while refreshing the index and then replacing it with reconciled results. Provisional folder landing notes are inferred from saved matching paths without opening files. Mobile cached-row clicks and actions independently revalidate the selected item. Updates preserve selection and scroll where possible. The 300 ms typing delay and SQL lookup still precede display; filename mode never reads note bodies. Content search reads visible Markdown. LocalCrypt validates ciphertext revisions and keeps decoded names out of the ordinary index.
- `notes_links.py` tries current folder, root, then unique contained suffix. Extensionless lookup tries exact names before adding `.md`. Try decoded spelling first and literal only on no match. Reject ambiguity, hidden entries and links outside admitted storage. `connection_index.py` caches parsed Markdown by revision, invalidates on mutation and retires with the session.
- Rename stays in the parent and can rename a matching landing note. Move retains basename and requires an unoccupied contained destination outside the moved subtree. `navigation.py:PathChange` updates history after commit. Keep the draft and path if a required save fails. A failed refresh leaves the committed move authoritative.

## Mobile browsing and document lifecycle

`Python/mobile/notes_discovery.py` scans captured sources up to marked roots and publishes rows for the current request. Compatibility host `Python/mobile/obsidian.py` receives callbacks from `composition/notes.py:notes_host`. Within the feature, `mobile/notes_library.py:VaultBrowser` owns Files and history. `library_tree.py` projects visible rows for native and widget lists, and `library_panels.py` owns retained queries and scroll. `library_opening.py:LibraryDocuments` prepares, admits and retires documents. `preparation.py` owns deferred reads and cleanup.

Back dismisses transient controls and cancels pending loads first. Before returning from an open Search result, flush the editor and resolve Save/Discard/Cancel. Restore row and viewport for the same scope/query. Cancel or failed save retains the draft. Publish a replacement only after access, navigation generation and WebView admission checks. Hold the lease until abandoned workers retire. Lock invalidates callbacks before hiding content.

`mobile/library_file_forms.py` presents the new document, new folder and rename forms. `VaultBrowser` runs their file commands. A move applies its committed path change to saved references, history, positions and folder rows before releasing the command guard, even if the initiating callback is cancelled. A live reader reopens in place, and the originating screen must still be current to restore its drawer.

```sh
python3 dev.py test mobile --exact-file mobile_build/tests/editing/test_notes_library_panels.py
python3 dev.py test mobile --exact-file mobile_build/tests/documents/test_notes_library.py
```

Expect restored panels, guarded publication and retired private access. For native rows, keyboard and return flows, use the Notes Library and `notes-markdown-feedback` probes. [Mobile commands](../../../development/build-release/mobile-launchers.md)

### Files and Links drawers

From **Browse Notes Library** or **Links**, follow `VaultBrowser` to
`mobile/drawers.py:NotesDrawers`. Files stays beside the document on wide or
vertically folded layouts. Compact Files and Links use overlays. The feature
owns those transitions, the pending File actions choice and Back. It cancels
choices and retires overlays when the library closes. On iOS, Files and Search
row actions open a UIKit alert after the selected file or folder has been
validated. The alert displays that item's filename and can be cancelled by
Back or drawer disposal. The drawer pauses its window-level dismissal gesture
while a row alert is active so UIKit receives the alert's taps. Android keeps the in-drawer action chooser.

`drawer_gestures.py` binds UIKit recognizers and Android touch listeners.
It defers to breadcrumbs, web content and embedded editors where those surfaces
own the gesture. `notes_swipe.py` handles the Markdown document's own swipe
admission. `drawer_motion.py` owns drawer animation and respects reduced motion
and the Android E Ink setting. Disposal detaches opening observers, restores
any replaced Android listener and finishes pending dismissals.

`Python/mobile/composition/notes.py:notes_drawer_host` supplies the
current window, fold division, appearance, scroll clearance and privacy gate.
The host-created overlay remains registered with screen privacy, which detaches
private panels before showing the unlock screen.

```sh
python3 dev.py test mobile test_notes_drawers.py
python3 dev.py test mobile test_screen_privacy.py
```

Expect retained Files across fold changes, child scrolling and selection to
keep their own gestures, and no private overlays while locked. Use the
`notes-drawers` native probe for rotation and gestures on disposable devices.

## Data views and playlists

Standalone `.base` files use `bases.py:BaseSession`. The editor evaluates the selected view over visibility-scoped rows from `ConnectionIndex.files`. Navigation keeps the catalog within the editor's session. Refresh re-reads the base, and index invalidation refreshes metadata on the next query. The Canvas preview supplies its embedding path and named view to `base_card`. Results use the same filters and sort order, capped to five rows and four columns for the card.

`base_config.py` bounds YAML size, parser events and depth before round-trip loading. Structured edits change the selected fields. `base_expression.py` interprets a fixed grammar with syntax, nesting and evaluation limits. Unknown filters fail with a diagnostic. Property edits re-read a contained Markdown file, compare the displayed revision and write the patched frontmatter through `DocumentResource`. Desktop and mobile share the local table surface. The Qt page uses an off-the-record profile, and the mobile wrapper follows document WebView privacy and worker retirement.

Kanban boards are Markdown notes whose frontmatter has `kanban-plugin`. `kanban.py:is_kanban` routes them after the Markdown read: `preparation.prepare_document` returns kind `kanban` on desktop, and the mobile Markdown open hands them to `mobile/library_kanban.py`. `kanban.Board` divides the source into frontmatter, preamble, `##` lists, cards, the `***`/`## Archive` block and the `%% kanban:settings` footer. Each list keeps its raw text until an edit touches it, so an unchanged board round-trips byte for byte. A touched list is rendered with the board's most common gap between cards. `kanban_surface.KanbanSession` re-reads the file before each command and compares it with the drawn source's `stamp`. A mismatch is still accepted when `untouched` finds that every list the command names is identical in both versions. The edit is applied to the current text and saved through the same `DocumentResource`. The session keeps up to 30 undo entries. Each entry pairs the earlier source with the stamp of the source it produced, and undo stops when the file no longer matches. The desktop `ui/library_kanban.py` and mobile `mobile/library_kanban.py` subclass the Bases web hosts, which now take a bridge channel, a JavaScript namespace, a session factory and a command runner. `kanban_view/board.js` draws lists and cards and builds inline Markdown through DOM nodes. Cards and list headers drag with the same engine. Mouse drags start after a 5 px movement. Touch drags lift after a 380 ms hold, and earlier movement remains a pan. Window focus or visibility triggers a refresh, and a `draw` with an unchanged stamp leaves the DOM alone. Link selection returns `link` (resolved by `open_note(…, resolve_link=True)`) or `external` for web and mail URLs. Tests: `test_notes_kanban.py` (model, session, undo, concurrent edits, creation and routing) and `test_notes_library_kanban_desktop.py` (Qt dialog, card and list mouse drags, touch hold, undo, Alt+arrow moves, checkbox and links). [Kanban board controls](../user/kanban.md)

Kanban coverage: `Python/tests/editing/test_notes_kanban.py` checks the model and session, `test_notes_library_kanban_desktop.py` drives the QtWebEngine page with mouse, touch, keyboard and undo, and `mobile_build/tests/editing/test_notes_library_kanban_mobile.py` checks the mobile host bridge. On a disposable simulator, the `notes-kanban` probe draws a synthetic board in the native WebView. It drags a card into the complete list with WebKit pointer events, checks undo restores the exact bytes, adds a card through the dialog and follows a card link:

```sh
PIP_FIND_LINKS=WHEEL_DIRECTORY mobile_build/.venv/bin/python -m mobile_build.validation.document_storage_tools ios \
  --probe notes-kanban --output tmp/evidence/RUN_ID/ios-kanban
```

`WHEEL_DIRECTORY` is the release-wheel directory that `logistics_build.native_tooling.wheel_status` reports, because some requirements have no iOS wheel on PyPI. Screenshots are saved under the output's `viewer-layout/`. In-app window captures leave WKWebView content blank, so the probe writes `viewer-layout/screen-capture-request` and the iOS runner saves a simulator screenshot beside the result. To check press-and-hold with real touches, also set `SIMCTL_CHILD_LOGISTICS_KANBAN_TOUCH=1`. After adding its card, the probe writes `viewer-layout/touch-ready` and waits up to five minutes. Hold **Shaders** in Doing, drag it to the screen edge until Done scrolls in, and drop it there. The probe requires `touchstart`, a lifted card and an active drag before it passes.

Run the focused desktop suites `test_notes_bases.py` and `test_notes_library_bases_desktop.py` and the mobile host suite `test_notes_library_bases_mobile.py`. The native Notes Library probe exercises file dispatch, numeric sort and editing a synthetic row on the installed renderer. [Bases controls and compatibility](../user/bases.md)

Desktop and mobile `playlist_panel.py` keep playlist commands in a top icon toolbar and entry commands in trailing menus. On iOS the trailing entry button presents a UIKit alert. The alert names the selected entry and the playlist owner rechecks its ID before applying the choice. Entries display basenames. Drag position selects the gap before or after a row and paints an insertion line. Entry clicks use ordinary document opening. Queue speech opens each admitted foreground note, waits for its reader, and maps words to that rendered document. Document speech actions route to the active playlist controls while playing or paused. Locked continuation uses prepared passages without opening documents. The pane has no transcript or playback-status field. File actions resolve `NotesLibrary.playlist_note` to a Markdown file or the folder's same-named landing note, without listing descendants. `test_notes_library_desktop.py`, `test_notes_library_panels.py`, `test_playlist_speech.py` and `test_notes_playlists.py` cover these routes, cancellation, word mappings and queue editing.

`dataview.py` discovers top-level fences and brokers bounded read-only requests. `dataview_script.py` implements an independent API subset in a disposable worker without network or writes. Trust defaults on. Generated content stays outside source/save baselines. Navigation retires workers. `test_text_editor_dataview.py` checks Chromium execution and source preservation. [Supported script surface](../user/user.md#json-data-views-in-notes-library)

`playlists.py` scopes stable entry IDs and positions to provider identity and library root. Credential-bound buckets are encrypted, with session memory for providers without a persistent key. Preserve unreadable buckets for recovery. Remove/repair stops an active entry. Locked continuation uses bounded prepared passages, a generic title and zero provider reads. Unlock and press Play to resume after exhaustion. `test_playlist_speech.py` checks locked seeking.

Desktop `desktop/settings/playlists.py` and mobile `mobile/settings/playlists.py`
use the same store for confirmed deletion across libraries and clearing locked
records. Both refresh unlocked credentials before deleting and keep source notes.
`test_notes_library_settings.py` covers cancellation, duplicate names, session-only
queues and credentials changing during confirmation; `test_settings_ui.py` covers
the mobile actions and privacy dismissal.
