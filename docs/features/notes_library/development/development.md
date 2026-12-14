# Notes Library development

Notes Library opens a folder of documents as one library. Files, Search and
Links lead to documents under that root while the active document pane
retains its draft and navigation history. Desktop has a Notes Library
destination. Android and iOS discover marked local and unlocked LocalCrypt
libraries in Documents. The [feature guides](../notes_library.md) show how
to open and navigate a library.

## Package layout

`Python/features/notes_library/` keeps the library core at its top level and groups each document format in its own package. Host code is split by platform: `ui/` is desktop (Qt) and `mobile/` is Android and iOS (Toga).

| Location | Owns |
| --- | --- |
| `notes.py`, `library_files.py`, `catalog.py`, `navigation.py`, `preparation.py` | Opening a library, file operations, the file and link catalog, navigation history and document preparation |
| `notes_links.py`, `link_policy.py`, `connection_index.py` | Wiki links, backlinks and the connections index |
| `graph.py`, `graph_view/` | The library graph and its page |
| `canvas/` | `.canvas` and `.bettercanvas`: `json_canvas.py` (source model), `board_package.py` (the package), `runtime.py` (page requests), `surface.py` (page and previews), `sub_boards.py`, `embedded_notebooks.py` and the editor page in `assets/` |
| `bases/` | `.base` files: `config.py`, `expression.py`, `query.py` (sessions and views), `surface.py` and the table page in `assets/` |
| `kanban/` | Kanban boards: `board.py` (model and session), `surface.py` and the board page in `assets/` |
| `dataview.py`, `dataview_script.py`, `property_types.py` | Data views and note properties |
| `drops.py`, `ui/library_drops.py`, `mobile/library_drops.py` | Files dropped on open documents: the rules, and the desktop and mobile hosts |
| `library_settings.py`, `attachments.py`, `ui/library_settings_dialog.py`, `mobile/library_settings_form.py` | The library's own settings (`.noteslibrary/settings.json`), where attachments are saved, and the settings screens |
| `playlists.py`, `playlist_queue.py` | Playlists |
| `ui/`, `mobile/` | Desktop and mobile hosts: `library_canvas.py`, `library_base.py` and `library_kanban.py` host the format packages; `library_commands.py` (desktop) assembles menus and shortcuts |

`mobile_sources.json` lists every file the mobile app ships; add new modules and page scripts there.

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

The `canvas/json_canvas.py` source model preserves unknown JSON values, stable IDs, optional omissions and source stacking order. Only editable fields enter the WebView. A save merges those fields into the original JSON and publishes with the same `DocumentResource` that read the file. Viewport and selection live in the WebView. The two adapters retire the document, cancel queries and discard private state on close or revocation. [JSON Canvas 1.0](https://jsoncanvas.org/spec/1.0/)

`canvas/assets/` draws visible cards and connections. File previews use admitted vault-root paths, a bounded in-memory image cache and existing file services. The Canvas file picker and `.base` projection receive the host visibility predicate. The desktop and mobile JSON Canvas suites cover the normal open route, moves, history, external saves and lock. The focused `notes-workspace` probe runs Canvas, Bases and Graph in separate synthetic vaults. Its Canvas check exercises note previews, pinch, history, conflict retention and an edit to a board with 2,048 cards and 2,047 connections. Run it through `mobile_build.validation.document_storage_tools` with a disposable iOS simulator or an Android emulator with `--android-gpu host`.

### Canvas editor runtime

`canvas/surface.py:_canvas_template` inlines `services.web_assets.smooth_zoom_script()` and `live_markdown_script()`, then the editor scripts in load order: `model.js`, `drawing.js`, `cards.js`, `editor.js`, `media.js`, `gestures.js`, `ink.js`, `markdown_input.js`, `inplace.js`, `kanban.js` and `actions.js`. Desktop hosts the page in `ui/library_canvas.py` (QWebEngineView); mobile hosts it in `mobile/library_canvas.py` (Toga WebView). The page queues requests with `board.send()`. The host collects them with `drain()` and passes each to `canvas/runtime.py:query()`, which returns `(action, args)`. The host either calls that page method or handles `open`, `url`, `reveal`, `pens`, `promoted`, `boardCreated` and `editEmbedded` itself. `.base` previews (`runtime.slow_request`) run in their own lane on both hosts, so a slow library query never holds up notebook or PDF pages; closing a board cancels both lanes. A failed or cancelled preview query still answers the page (`receivePreview` with a message), and the page drops preview requests outstanding for more than 15 seconds, so one failure never stops later pages from loading. Until a picture arrives and decodes, `board.preview()` returns `PREVIEW_LOADING` (or `PREVIEW_QUEUED` past the per-frame request budget) and `drawing.js:paintLoading` draws a pulse and ring from the board palette; `board.draw()` repaints every `LOADING_FRAME` ms only while a moving placeholder is in view. The `still` start option (mobile e-ink) or `prefers-reduced-motion` freezes it, and saved thumbnails skip it. Every state change sends `board.commandState()` (dirty, undo, redo, selection, embedded selection, drawing), which the host keeps as `page_state` for its menus.

The page toolbar (`#tools`) is one row of icon buttons whose labels are their `aria-label` and hover title. `fitTools()` in `editor.js` runs on every toolbar resize. When the row overflows, it hides add buttons in reverse `ADD_PRIORITY` order and shows **+** (`#addMore`), which opens the full Add menu. Undo, redo, **Draw** and **Save** never fold away. Ink options (`#inkTools`) float in the `#context` bar at the top centre of the board, just under the toolbar, as the notebook editor's pen options do, so showing them never moves the board. A `ResizeObserver` in `editor.js` sets `--context-space` on `#stage` to the bar's height, which moves the parent-board trail and notices below it. Card actions float in `#cardbar` above the selection. When the theme changes, `board.theme()` calls `board.inkTheme()`, which redraws the open swatches and saved-pen dots so black and white match the ink they paint.

Markdown cards (text cards, stored notes and library notes) edit in the live Markdown view that the other editors use, not in a second implementation. `inplace.js:openTextEditor` takes `options.markdown` and builds its input with `markdown_input.js:createMarkdownInput()`; heading, to-do and table cards keep `plainInput()`'s textarea. Both return `{element, value, focusEnd()}`. The grammar is inlined from `services/web_assets`: `live_markdown_script()` writes `livePatterns` (`commonUtils.formats.markdown.editing.web_patterns()` plus `FENCE_OPEN`), `syntaxActive` and `liveSpans` (`WEB_EDITING_JS`), then `live_markdown.js`, whose `liveSegments(text, heading)` splits a source line into styled parts (`live-bold`, `live-italic`, `live-code`, `live-marker`) carrying the interval of the construct that owns each marker. `fenceClose()` mirrors `fence_close()`. The mobile formatted note editor (`services/documents/authoring/markdown_live_script.py`) builds its decorations from the same script, so a grammar or marker change reaches both. The card editor's source stays plain text: a `contenteditable` with one `div.ln` per line, rebuilt from the source after each `input` (after `compositionend` for IME), with the caret mapped through source offsets. New lines, `*`/`_`/`` ` `` over a selection, Ctrl/Cmd+B and I, paste, cut and copy edit the source directly, and the editor keeps its own undo history because rebuilding replaces the text nodes the browser's undo tracks. Keystrokes less than `TYPING_STEP` (1 s) apart share one undo step. `board.command()` sends `undo`, `redo`, `selectAll` and `delete` to `inPlace.input.command()` while the editor has focus, so the desktop Edit menu and mobile Note actions act on the text, not the board. Dropped text is inserted as plain source at `caretRangeFromPoint`, and text dragged within the editor moves. Both inputs expose `initial`, the opening text with line breaks normalized as a text box reads them; `finish` saves only when `value` differs from it, so opening and closing a card with `\r\n` line breaks changes nothing. On `selectionchange`, markers whose interval `syntaxActive` matches get `.on`; `editor.css` collapses the others to `font-size:0` and draws inactive bullets as `•` over their marker, so moving the caret never changes the text. Code-block lines (`live-pre`) are never parsed inline, and their fences show while the caret is in the block. `tests/editing/test_canvas_markdown_cards.py` covers styling, marker visibility, typing, Enter, wrapping, undo steps, menu commands, dragging, line breaks, scrolling a long note to the caret, saving, code blocks and the plain heading card; `tests/test_mobile_markdown_editing_dom.py` covers the mobile editor on the shared script.

`hit()` in `gestures.js` skips drawing cards unless they are selected, so ink never captures ordinary clicks or drags. It returns `{id, connect: side}` over a side dot (`SIDES`, `sidePoint`); dragging from one to another card's dot calls `connectSides()`, which adds the edge and selects it. The lower-right resize grip (`paintGrip`) works without selecting first. The wheel over a selected text card calls `scrollCard()`; Ctrl or Command with the wheel zooms through the shared smooth zoom (see [UI architecture](../../../development/architecture/ui-architecture.md#smooth-zoom-in-documents-and-boards)).

The ink bar's **Lasso** mode (`setInkMode('select')`, key V) takes pointer input in `ink.js`: a tap or loop calls `selectInk(polygon)`, which picks strokes at least half inside the loop, selects whole drawings it fully covers and splits partly picked strokes into a new drawing in one undo step. A press on selected ink falls through to the canvas move gesture. The eraser (key E) is `partial`, which cuts strokes at the rubbed segments, or `whole`, which removes any stroke a segment of it touches; `eraserSize` sets its radius. Up to three saved pens (`INK_PRESETS`) go to the host as `{op: 'pens'}`; `better_canvas/pens.py` validates them with the notebook brush rules and keeps them in `board-pens.json` beside the desktop preferences (`FilePens`) or in the mobile preferences (`PreferencePens`). `test_ink_ignores_plain_drags_until_the_select_tool_picks_it` covers the lasso.

Cards are drawn by `fillCard`, `outlineCard` and `cardShape` in `drawing.js` with a 10 px corner radius; file cards get a 30 px title band. Shadows are skipped on mobile and when more than 80 cards are in view (`board.busyPaint`), text layouts are cached (`textLayouts`, 600 entries) and the device pixel ratio is capped at 2 on mobile. Notebook and PDF cards request one page at a time with `{page, edge}`; `canvas/surface.py:page_edge` rounds the on-screen size up to 320, 800, 1600 or 2400 pixels (1600 at most on mobile), and `pageCounts` keeps each card's page count for the page badge and buttons. Edges accept an optional `style` (`dashed` or `dotted`, `json_canvas.EDGE_FIELDS`) beside the JSON Canvas `fromEnd` and `toEnd`.

`canvas/json_canvas.py:CARD_FIELDS` lists the editable fields per card type; all are strings except `STRUCTURED_FIELDS` (`strokes`, `viewBox`, which `validate_drawing` checks, and a file card's `page`, the 0-based page a notebook or PDF card was left on). `turnPage` records `page` through `editRows`, so it saves and undoes like any card edit; page 0 removes the field, and read-only boards keep the page in `board.pages` instead. `editRows(..., {page: true})` keeps `board.pageOnly` while page turns are the only unsaved change; `quiet()` reports it in `state()` and `commandState()`. Desktop `can_leave` and the mobile `autosave_on_leave` property save quiet boards without asking on any storage, and mobile hides "Unsaved changes" for them. The rich cards in `cards.js` (heading, to-do, table, color swatch and column) store only strings, so other JSON Canvas readers keep them as unknown nodes. Search indexes their text, to-do items and table cells.

### Better Canvas boards

`better_canvas/package.py` owns the `.bettercanvas` package: a zip with `manifest.json` (format `logistics-bettercanvas`, version, created and modified times), `board.json` in the JSON Canvas structure, and optional `notes/`, `assets/` and `thumbs/` members. `BoardArchive.from_bytes` refuses foreign or newer formats, unsafe or unexpected member names, encrypted members, more than 4,096 members, more than 256 MiB expanded or a `board.json` above 16 MiB. `notes.py:document_kind` routes the suffix to the `canvas` kind, so both hosts reuse the JSON Canvas editor. `canvas/runtime.py:canvas_snapshot` returns a `BoardSnapshot`. Its `pool` keeps every `notes/` and `assets/` member seen during the session, so undoing a card removal still finds its file. `encode` writes only the members that cards still reference, plus `thumbs/board.png` from the page's `boardThumbnail()`. The thumbnail is painted in the theme active when the board was saved. `validate_canvas` and `canvas/json_canvas.py:canvas_index` recognise the archive by its zip signature.

- **Single writer** (`better_canvas/members.py`): every write to a package goes through `update_members` (one attachment) or `save_board` (the board, merged with attachments saved elsewhere since it opened), one at a time per file (`board_lock`). `AttachmentResource` presents one member as a document resource; `watch` tells open boards that an attachment changed so they refresh the card.
- **Files tree**: desktop `ui/notes_library.py:list_board` lists a board's members (`package.board_contents`) as child rows carrying `BOARD_MEMBER_ROLE`. Mobile keeps expanded boards in `VaultBrowser.boards` (`toggle_board` reads them off the UI thread); `mobile/library_tree.py` projects them as `member` rows below `board` rows, and `tree_rows.py` routes their disclosure to `toggle_board`. Member rows have no file actions or drag. Choosing a member replaces the current document, like any file: a stored notebook opens at `Board.bettercanvas/assets/<name>.rmdoc`, anything else opens the board and calls `show_member` (desktop `LibraryCanvasEditor`, mobile `LibraryCanvas`, queued until the page starts), which runs the page's `focusMember()`. `members.split_board_path` recognises any member path; `notes.breadcrumb_folders` stops at the board, and both breadcrumbs open the board itself.
- **Sub-boards** (`better_canvas/sub_boards.py`): a board card is a file card that points to another `.bettercanvas`. `create_sub_board` names new boards in a folder named after the parent; `board_card` reads the child's title, card count and PNG thumbnail (512 KiB at most). `board_trail` builds the breadcrumb from parent folders.
- **Ink** (`canvas/assets/ink.js`): strokes are quarter-unit integer `(x, y, width)` triples relative to the drawing card. Brush profiles come from `features.notebooks.brushes` (`canvas/surface.py:_ink_profiles`). Dark boards swap black and white like notebooks. Nothing is stored in a reMarkable format.
- **Paper on cards**: hosts pass `options.paper` (`{notebook, pdf}`, from `services.documents.paper_appearance`) and call `board.setPaper()` when a choice changes. `board.darkPaper(name)` resolves System against the board's theme and is part of each picture key. Notebook pictures are drawn dark in Python; PDF pictures are laid on white and, on dark paper, inverted in `editor.js:paperPage`.
- **Video**: vault and embedded videos stream through the library's `MarkdownMedia` loopback transport (`notes.stream_video`, `stream_document_video`).
- **Embedded notebooks** (`better_canvas/embedded_notebooks.py`): in a tabbed library, **Edit notebook** opens `Board.bettercanvas/assets/<name>.rmdoc` in a new tab. `members.split_member_path` recognises that path and `embedded_notebooks.prepare_board_notebook` opens the member through an `AttachmentResource`, so the breadcrumb shows the board and saving rewrites only that member. A board opened on its own uses a notebook window with the same resource. On mobile, `LibraryCanvas.edit_embedded` handles `editEmbedded` by opening that path in place of the board (the usual leave prompt applies; a card not yet saved asks to save the board first). `services/documents/mobile_notebooks.py:notes_editor` reads it through an `AttachmentResource`, the library holds the board file, and Back reopens the board from disk. `mobile_build/tests/documents/test_notes_library_boards.py` covers the mobile tree, routing, saving and the page request.

Mobile `mobile/autosave.py:autosave_while_shown` runs while an editor is the shown document (started in `library_opening._adopt_embedded`): editors stamp `edited_at` through `mark_edited` (text and Markdown `changed`, board `mark`, base `changed`, the notebook's `changed` callback), and the loop flushes and saves after 2 s without an edit on lasting writable storage; a failed save waits for the next edit. Desktop `ui/autosave.py:LibraryAutoSave` saves the document in front through the page's `save_current_document` once it is dirty (`unsaved`) and input has been quiet for 1.5 s, on storage where `autosaves` holds (writable and persistent by `DocumentPolicy`). Save visibility follows the shared [save controls](../../../development/architecture/document-storage.md#save-controls) rule (`shows_save`). On desktop, `NotesDocumentPane.refresh_save` shows the pane's one `save_button` (it calls `save_current_document`) for notebooks, Markdown while edited, bases and Kanban; `LibraryTextEditor.save_button` and the board page's `#save` (the `showSave` start option, applied after the edit-tool pass that would otherwise show it again) are the text and board editors' own. On mobile, `VaultBrowser.refresh_save` adds `save_button`, an `icon_button('save')`, to `native_note_buttons` once the document in front is dirty and the library does not save it, and calls the host's `sync_document_bar`; iOS pins it as the prominent checkmark. `mark_edited`, the shown-document loop, `retire_editor` and the notebook `changed` callback refresh it, and the mobile board page shows no `#save` of its own. Where the library autosaves, Markdown saves on leave instead of asking, and the text editor and Markdown (`commonUtils` `_finish_save`) keep text typed during the write marked unsaved.

Leaving a dirty board, text file, base or Kanban note in a library calls `canvas/runtime.py:saves_on_leave`: on persistent, writable storage the editor saves and the navigation resumes from `resume_after_save`, as notebooks do; otherwise the editor asks.

`ui/standalone_document.py` opens canvases, boards and bases outside a library window, with a private `NotesLibrary` rooted at `notes.standalone_root`. It defers deletion until background previews or saves stop. `new_document_data` provides the empty file for the app-wide New Document menus on desktop and mobile.

### Dropping and pasting files into documents

A drop or a paste takes the same three steps on both platforms. What arrives is a `services/documents/dropped_files.py:DroppedFiles`: `(path, directory)` entries from a library tree (`library` names that window) or the system (`library` is None), plus `PastedFile` pictures (name and bytes) copied from the clipboard. `drops.py` holds the rules and touches no widget:

1. `usable_files(target, items)` splits the items into ones the document kind can use and refusal messages. Targets come from `drop_target(path)`: `markdown`, `canvas`, `board` (`.bettercanvas`) and `notebook` (`.rmdoc`, pictures only).
2. `prepare_drop(library, target, document, items, local=…)` runs off the GUI thread. System files (`attachments.import_file`) and pasted pictures (`attachments.save_attachment`) are saved in the note's attachment folder without replacing anything. It returns `PreparedDrop(content, copied)`: link text for notes (`prepare_links`, spelled by `link_target`, the shortest path suffix no other file in `NotesLibrary.file_inventory()` ends with, so `link_policy.resolve_link` reads it back to the same file), vault paths for board cards, or picture data URLs for notebooks.
3. The host places the content where the file landed (or at the text cursor for a paste).

The attachment folder comes from `library_settings.attachment_rule(library)`: the library's `attachmentFolder` in `.noteslibrary/settings.json`, else the vault's `attachmentFolderPath` in `.obsidian/app.json`, else next to the note. Both use the same spelling (`attachments` from the library root, `/` for the top level, `./` or `./sub` next to the note), and `attachment_folder(root, note, rule)` turns a rule into a library folder. `ensure_settings_folder` turns an older empty `.noteslibrary` marker file into the settings folder; playlists (`playlists.py`) share it. `save_settings` keeps keys it doesn't know. **File → Library Settings…** (`ui/library_settings_dialog.py`) and mobile **Library settings…** (`mobile/library_settings_form.py`, which picks the folder with `LibraryDestination`) edit it. Mobile **Add image or video** passes the same folder to `media_attachments.copy_attachment(folder=…)`; `Attachment.url` is then a relative path from the note.

On desktop, `services/documents/ui/file_drops.py` installs one application event filter (`enable_file_drops()`). For a drag carrying files (`read_drop`: the Files tree's `LIBRARY_PATHS` data from `NotesTree.mimeData`, local URLs, or a picture with no text), it walks up from the widget under the pointer to the first `file_drop_surface(widget)` that offers a surface, and runs `run_drop` after the drag ends. Pastes take the same path: `enable_file_drops` also registers `paste_files` with commonUtils' `markdown.images.set_mime_handler`, which every Markdown editor (`ImageDropMixin`) asks first in `canInsertFromMimeData`/`insertFromMimeData`, so Ctrl+V, the Edit menu and the context menu all reach it. `run_drop` gets `position=None` for a paste. A surface may define `choose(anchor, dropped, items)` to ask questions on the GUI thread before the work starts.

`ui/library_drops.py` has the three library surfaces; each answers `document()`, `locate()` (a text cursor or page point) and `place()`. `DocumentPresentation.file_drop_surface` offers `MarkdownDrops` over the reading, Source and Formatted text areas and `NotebookDrops` over a notebook; `LibraryCanvasEditor.file_drop_surface` offers `CanvasDrops`, so standalone board windows take drops too. A surface that declines a drag (a board given system files) leaves it to the page, which embeds them. Markdown is inserted with `services/documents/ui/markdown_drops.place_markdown`: Source gets the text, and Formatted gets it parsed by its own `setMarkdown`, since typed text would be saved with the `!` of `![[…]]` escaped. Refusals use `commonUtils.ui.display_msg_box_ok`. The pages expose `board.dropFiles(files, x, y)` and `board.linked(file, point)` (`canvas/assets/editor.js`) and `window.notebookDropImage(src, x, y)` (`notebooks/assets/images.js`, which shares `insertPicture` with **Add image** and places queued pictures one at a time). A plain canvas's own uploads and pastes send `embed`; `canvas/runtime.query` saves them as attachments and answers `linked`.

Markdown files outside a library (`services/documents/ui/markdown.py:ProgressMarkdownWindow` and the IDE's `MarkdownDocument`) offer `markdown_drops.MarkdownFileDrops`. It links files by relative path (`services/documents/authoring/attachment_links.py`), and its `choose` step asks where to save pasted pictures and files no relative path reaches (another drive), refusing a destination that still can't be reached. Notes in private or online storage, and unsaved notes, refuse with an explanation.

On mobile, `LibraryDrag.start` attaches `mobile/library_drops.py:DocumentDrop` to the open document's view (`open_document`: the reader, formatted or Source editor, board web view or notebook page) for the length of the drag, and `end` detaches it. Drops call the same `usable_files` and `prepare_drop`; refusals use `host.show_error` (the `services.mobile_prompts.message` OK dialog), since the commonUtils dialog is desktop-only. Notes insert through `FormattedMarkdownInput.insert_link_at`, which places the caret with `markdownCaretAt` and reuses the attachment capture and insert bridge. Pictures pasted into the mobile formatted editor (`markdown_script.py`) are held by the page, which sends `?paste=<token>` once the host has opted in (`dataset.pastePictures`, set when `FormattedMarkdownInput` gets `paste_picture`). `FormattedMarkdownInput.pasted` captures the caret, reads the picture back in base64 chunks (`markdownPastedPicture`, up to `PASTE_LIMIT`, PNG/JPEG/GIF/WebP), calls the host's `paste_picture(picture)` and inserts the returned attachment with the attachment bridge. A library note (`LibraryMarkdown.paste_picture`) saves it with `prepare_drop`; other notes (`mobile/composition/presentation.py`) save it next to the note with `media_attachments.save_pasted`, kept in `AttachmentDraft` until saved. Source editing pastes text only.

`tests/editing/test_notes_library_drops.py` covers link spelling with duplicate names (checked against the resolver), attachment folders, library settings and copies, pasted pictures (library and standalone, Source and Formatted), Markdown drops through real drag events, the reading view, canvas card placement at the drop point and on save, plain-canvas uploads, board linking, notebook picture conversion (BMP to PNG), relative links and save prompts outside a library, refusal dialogs, the settings dialog and the mobile flow with stand-in editors. `tests/test_mobile_markdown_editing_dom.py` covers inserting a link at a page point and holding a pasted picture for the host; `mobile_build/tests/documents/test_markdown_attachments.py` covers saving and linking it; `mobile_build/tests/editing/test_notes_library_settings.py` covers the mobile settings form.

### Menus, shortcuts and right-click

`services/documents/ui/commands.py` is the shared command model. A `Command` names its menu (`File`, `Edit`, `Insert` or `View`), group, shortcut and `enabled`/`checked` callables. `context=True` adds it to right-click menus through `fill_context_menu`. `scope="document"` attaches the key to the document widget instead of the window, for keys that other panes also use. `merge(layers)` combines layers from the outside in: an inner command with the same id replaces the outer one, and an inner shortcut is removed from outer commands. `CommandMenus` builds the window's menus from those layers, keeps the app's **Add to Favourites** entry, claims its keys from other actions in the window, and re-checks `enabled` when a key is pressed. Windows with more menus pass `menus=` (readers add Navigate) and an in-page bar with `bar=`; `adopt_action` and `adopt_menu` show an existing `QAction` or self-filling `QMenu` (such as Open recent) in place, and `adopt_menu_bar` moves a hand-built menu bar onto `CommandMenus` unchanged.

`ui/library_commands.py` supplies the library layer and the document layer. Editors that define `commands()` publish their own list (`LibraryCanvasEditor`); the Markdown viewer's existing actions are adopted with `adopt_action`, and the text and notebook editors are adapted there. A pane's `document_stack.currentChanged` and an editor's `commands_changed` call `refresh_commands`. A nested document keeps its own window: a notebook opened from a board uses the notebook window's menus. On mobile, `LibraryCanvas.canvas_commands()` adds the board commands to **Note actions**.

`test_notes_library_better_canvas.py` covers the format, standalone windows, ink, previews, video, sub-boards, rich cards, the command model and embedded notebooks. `tests/files/test_folder_sources_ui.py` covers Workspaces › Server › reMarkable.

## Graph rendering and search

`graph.py:GraphFeed` reads the admitted provider inventory. The
`ConnectionIndex` caches parsed metadata by revision. Links in the note body
and frontmatter share the same edge set. An edit updates the affected nodes
and edges. An unscoped change reconciles the inventory. Keep file exclusions
and provider visibility in both paths.

`graph_view/worker.js` owns search, layout and picking. It requests document
bodies on demand for text filters and token ranges for block, section and task
filters. `graph_view/view.js` renders through WebGL and provides the paged
Nodes list. The layout's cooling falls to zero on the last step, momentum that opposes a node's force is dropped, a node's step shrinks with the total stiffness of its links so hubs cannot overshoot, and each neighborhood shift is spread over four steps, so the settle decelerates without oscillating or jumping. Each step reuses typed per-scene arrays and a flat quadtree, so it allocates nothing. The automatic fit after settling eases the camera; Fit and Home move it at once. Ctrl+wheel zooms: a pinch follows directly and mouse-wheel notches ease through the shared smooth zoom; other wheel input pans. During active pan or zoom, keep camera movement responsive by
holding positions and deferring label work. A mouse press on a node, or a 450 ms touch hold without movement, sends `grab`; the worker pins that node at the pointer through `hold` messages and keeps the layout warm (heat at least 0.3, frames capped at 70 % of the schedule) until `release`, and carries its linked notes by a per-ring share of each movement (`followStrength`, 0.7 then 0.35), shifting each touched neighborhood anchor by its members' mean share so the tether does not pull them back. Presses that miss a node pan, as do right and middle drags; the page suppresses the context menu. Retiring the graph cancels queries
and rejects stale actions. The provider lease stays alive until pending reads
have exited.

On desktop the graph is a document history entry: `notes.GRAPH_ENTRY` (a string that cannot name a file) and `entry_name()` for tab and breadcrumb text. `DocumentPresentation.open_note` routes it to `show_graph`, which adds `ui/library_graph.py:GraphPage` to the tab's document stack; leaving the page disposes its feed and WebEngine view. The page loads with `host_chrome=True`, which hides the HTML header; `GraphControls` (filter, Nodes, Settings) sits in the tab's `tools_bar`, the row under the breadcrumbs, and drives `notesGraph.setQuery` and `showPanel`, while `panel` and `query` actions keep it in sync. On mobile, `MobileGraph.start` pushes `GRAPH_ENTRY` into the library's history, and `_open_note` routes the entry back to `open_graph`. The page loads with `host_chrome="filter"`, keeping only its filter field. `library_chrome._graph_actions` puts the graph's Nodes and Settings icon buttons in `document_row`, the row under the breadcrumbs, and removes Note actions and Edit from the secondary row, and `refresh_breadcrumbs` shows the title alone. Leaving for a file keeps the entry (`close(navigating=True)`); closing in place makes the restored page current, with the graph as Forward.

`graph_cache.py:GraphCache` persists the `ConnectionIndex` rows (path, revision, metadata), the graph rows last shown, the vault exclusions and the last settled positions as compressed JSON. It stores them as `graph.z` in the library's [per-location data](../../../development/architecture/configuration-and-data.md#per-location-data) folder: plain under `Local/`, sealed with the credential key under `LocalCrypt/` or `Other/`. Mobile passes its private `Location Data` folder and the app through `NotesHost.graph_cache`. Hosts that return `False` save nothing. It writes nothing into the library, so read-only and synced folders need no write access. `GraphFeed` loads it before the first scan. `_preview` sends the saved rows (`reset`, `rows`, `complete`) at once, so the graph is drawn before any file is listed. The first fresh scan then corrects that view in place: `exclusions`, `remove` for vanished ids and `rows` only where `_row_data` differs from the saved row, with no second `reset`. Opening a node still waits for the scan to admit it. On iOS, `reader_edges.compact_apple_reader` finds the embedded graph (`_graph_embedded`) and `graph_canvas_edges` extends its web view beside a vertical rail with the notebook's progressive native blur (`layout_notebook_rail`) and below the Home indicator. It passes the remaining clearances to `notesGraph.viewport` with page rails of 0. A visible Files pane keeps its place, and Reduce Transparency keeps an opaque inset.

The loaded cache also seeds the index: `ConnectionIndex.seed` adds the rows without replacing live ones, and `note()` reuses a row only while the file keeps that revision, so changed files are read again. Saved positions go to the worker as a `positions` packet; when at least 90 % of the first scene's nodes have one, the layout starts late in its cooling schedule. After each settle the page asks the worker for a `snapshot` and returns it as a `layout` action, which `remember_layout` validates and the feed thread saves along with fresh metadata after a scan or edit. Protected libraries are cached only while their credential key is available. Session-bound identities are never cached. Property values JSON cannot represent exactly are skipped and read again.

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

Standalone `.base` files use `bases/query.py:BaseSession`. The editor evaluates the selected view over visibility-scoped rows from `ConnectionIndex.files`. Navigation keeps the catalog within the editor's session. Refresh re-reads the base, and index invalidation refreshes metadata on the next query. The Canvas preview supplies its embedding path and named view to `base_card`. Results use the same filters and sort order, capped to five rows and four columns for the card.

`bases/config.py` bounds YAML size, parser events and depth before round-trip loading. Structured edits change the selected fields. `bases/expression.py` interprets a fixed grammar with syntax, nesting and evaluation limits. Unknown filters fail with a diagnostic. Property edits re-read a contained Markdown file, compare the displayed revision and write the patched frontmatter through `DocumentResource`. Desktop and mobile share the local table surface. The Qt page uses an off-the-record profile, and the mobile wrapper follows document WebView privacy and worker retirement.

Kanban boards are Markdown notes whose frontmatter has `kanban-plugin`. `kanban/board.py:is_kanban` routes them after the Markdown read: `preparation.prepare_document` returns kind `kanban` on desktop, and the mobile Markdown open hands them to `mobile/library_kanban.py`. `kanban.Board` divides the source into frontmatter, preamble, `##` lists, cards, the `***`/`## Archive` block and the `%% kanban:settings` footer. Each list keeps its raw text until an edit touches it, so an unchanged board round-trips byte for byte. A touched list is rendered with the board's most common gap between cards. `kanban_surface.KanbanSession` re-reads the file before each command and compares it with the drawn source's `stamp`. A mismatch is still accepted when `untouched` finds that every list the command names is identical in both versions. The edit is applied to the current text and saved through the same `DocumentResource`. The session keeps up to 30 undo entries. Each entry pairs the earlier source with the stamp of the source it produced, and undo stops when the file no longer matches. The desktop `ui/library_kanban.py` and mobile `mobile/library_kanban.py` subclass the Bases web hosts, which now take a bridge channel, a JavaScript namespace, a session factory and a command runner. `kanban_view/board.js` draws lists and cards and builds inline Markdown through DOM nodes. Cards and list headers drag with the same engine. Mouse drags start after a 5 px movement. Touch drags lift after a 380 ms hold, and earlier movement remains a pan. Window focus or visibility triggers a refresh, and a `draw` with an unchanged stamp leaves the DOM alone. Link selection returns `link` (resolved by `open_note(…, resolve_link=True)`) or `external` for web and mail URLs. Tests: `test_notes_kanban.py` (model, session, undo, concurrent edits, creation and routing) and `test_notes_library_kanban_desktop.py` (Qt dialog, card and list mouse drags, touch hold, undo, Alt+arrow moves, checkbox and links). [Kanban board controls](../user/kanban.md)

Kanban coverage: `Python/tests/editing/test_notes_kanban.py` checks the model and session, `test_notes_library_kanban_desktop.py` drives the QtWebEngine page with mouse, touch, keyboard and undo, and `mobile_build/tests/editing/test_notes_library_kanban_mobile.py` checks the mobile host bridge. On a disposable simulator, the `notes-kanban` probe draws a synthetic board in the native WebView. It drags a card into the complete list with WebKit pointer events, checks undo restores the exact bytes, adds a card through the dialog and follows a card link:

```sh
PIP_FIND_LINKS=WHEEL_DIRECTORY mobile_build/.venv/bin/python -m mobile_build.validation.document_storage_tools ios \
  --probe notes-kanban --output tmp/evidence/RUN_ID/ios-kanban
```

`WHEEL_DIRECTORY` is the release-wheel directory that `logistics_build.native_tooling.wheel_status` reports, because some requirements have no iOS wheel on PyPI. Screenshots are saved under the output's `viewer-layout/`. In-app window captures leave WKWebView content blank, so the probe writes `viewer-layout/screen-capture-request` and the iOS runner saves a simulator screenshot beside the result. To check press-and-hold with real touches, also set `SIMCTL_CHILD_LOGISTICS_KANBAN_TOUCH=1`. After adding its card, the probe writes `viewer-layout/touch-ready` and waits up to five minutes. Hold **Shaders** in Doing, drag it to the screen edge until Done scrolls in, and drop it there. The probe requires `touchstart`, a lifted card and an active drag before it passes.

Run the focused desktop suites `test_notes_bases.py` and `test_notes_library_bases_desktop.py` and the mobile host suite `test_notes_library_bases_mobile.py`. The native Notes Library probe exercises file dispatch, numeric sort and editing a synthetic row on the installed renderer. [Bases controls and compatibility](../user/bases.md)

Desktop and mobile `playlist_panel.py` keep playlist commands in a top icon toolbar and entry commands in trailing menus. On iOS the trailing entry button presents a UIKit alert. The alert names the selected entry and the playlist owner rechecks its ID before applying the choice. Entries display basenames. Drag position selects the gap before or after a row and paints an insertion line. Entry clicks use ordinary document opening. Queue speech opens each admitted foreground note, waits for its reader, and maps words to that rendered document. Document speech actions route to the active playlist controls while playing or paused. Locked continuation uses prepared passages without opening documents. The pane has no transcript or playback-status field. File actions resolve `NotesLibrary.playlist_note` to a Markdown file or the folder's same-named landing note, without listing descendants. `test_notes_library_desktop.py`, `test_notes_library_panels.py`, `test_playlist_speech.py` and `test_notes_playlists.py` cover these routes, cancellation, word mappings and queue editing.

`dataview.py` discovers top-level fences and brokers bounded read-only requests. `dataview_script.py` implements an independent API subset in a disposable worker without network or writes. Trust defaults on. Generated content stays outside source/save baselines. Navigation retires workers. `test_text_editor_dataview.py` checks Chromium execution and source preservation. [Supported script surface](../user/user.md#json-data-views-in-notes-library)

`playlists.py` saves each playlist, with its playback checkpoint, as
`.noteslibrary/playlists/<id>.json` inside the library, through the library's own
provider (`DocumentResource.publish` with the read revision, `delete_document_tree`).
Entry paths are stored relative to the library root, so playlists follow the library
when it is moved, synced or copied, and a LocalCrypt library encrypts them, names
included, like its notes. Nothing is kept in app storage. `.noteslibrary` is the
library's settings folder: older libraries have an empty `.noteslibrary` marker file,
which the first save replaces with the folder, and an Obsidian vault without a marker
gains the folder; `.obsidian` is never read or changed. A marker file with content is
left alone and the save fails; a provider that reports no sizes is asked for the
marker's bytes first. Deleting a playlist that another device changed since it was
read fails instead. While reading aloud, the checkpoint is saved every
`CHECKPOINT_SECONDS` (30) and at once on pause, stop or close, so a synced or
encrypted library is not rewritten on every word. Library detection (`vault_root`, `notes_offer`,
`mobile_layout`) accepts the marker as a file or a folder. A library whose provider
lacks create, rename, delete or replace keeps **This session** playlists in memory
until its access ends. Damaged files are skipped and kept. Remove/repair stops an
active entry. Locked continuation uses bounded prepared passages, a generic title and
zero provider reads. Unlock and press Play to resume after exhaustion.
`test_notes_playlists.py` covers the folder, the marker, moving, `.obsidian`,
read-only libraries and the legacy cleanup; `test_local_crypt_storage.py` checks that
a LocalCrypt playlist is encrypted; `test_playlist_speech.py` checks locked seeking.

Earlier versions kept playlists in app storage (`NotesPlaylists`); none were in use,
so `LocationCache.migrate` deletes that folder at launch (`retire_app_playlists`)
instead of moving it. Playlists are not cache, so Saved data has no playlist actions;
a playlist is deleted from its library's **Playlist actions** menu.
