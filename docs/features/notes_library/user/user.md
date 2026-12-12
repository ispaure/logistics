# Using Notes Library

[Notes Library guides](../notes_library.md)

With no library open, the Notes Library start view offers **Open Folder…** (Ctrl+O) for a Local or unlocked LocalCrypt folder; you can also drop a local folder onto it. **New Library…** asks for a location and a folder name, creates the folder with a `.noteslibrary` marker (the marker the mobile app uses to find libraries), and opens it. A tab's **+** menu offers **Open Library…**, **New Library…** and **Recent** libraries, in the same layout as Git and the IDE. **Recent libraries** lists up to five libraries you read recently. Select one to reopen it at its last note. Encrypted libraries appear only while their session is unlocked. Download cloud folders first. Each library has its own workspace tab. Choose **Edit Markdown** on an existing note, then **Formatted** or **Source**. **New Document** creates Markdown notes, canvases, bases, [Kanban boards](kanban.md) or, with Notebooks enabled, an `.rmdoc` drawing. Save, discard or cancel when leaving an edited document. A failed save keeps the draft. Notes are limited to 16 MiB.

## Note properties

A note's leading YAML block appears as a **Properties** panel above the note. While editing in **Formatted** mode, add a property, change its name, type or value, or remove it. Types are Text, List, Number, Checkbox, Date, Date & time, Tags and Aliases. Links in property values open their notes. Clicking a tag searches the library for it. A note without properties shows only a small **+ Add property** while editing, and nothing while reading. Values too complex for a field stay as YAML; edit them with **Edit YAML…** or in **Source**.

A property's type applies to every note in the library. When the library has a `.obsidian/types.json` file, types come from that file, and choosing a type updates it while keeping other entries. Without that file, type choices last for the session and no file is created. Read-only libraries show the types without saving them.

## Canvas documents

Open a `.canvas` file from **Files**, or choose **New Document → Canvas**. **Add** places a text card, a file from the library, a web link or a group at the center of the view. Double-click empty space to add at that position. File cards can show note excerpts, images, PDF previews or a base view. Select a file or web card and choose **Open** for its full destination. **Edit** changes its reference. The heading, block or view field accepts a fragment such as `#Schedule`.

Drag empty space to pan. Space-drag and middle-button drag also pan across cards. Scroll to pan, or hold Ctrl or Command while scrolling to zoom around the pointer. **Fit** shows the whole board. **Jump** searches card and group titles. Select a card, then drag it or its lower-right handle to move or resize it. Shift-click extends the selection. Shift-drag empty space encloses several cards. Moving a group also moves the cards fully inside it.

Use **Connect**, then choose the destination card. **Edit line** changes the label, endpoint sides, arrowheads and color. Select a connection and use **From** or **To** to follow it, or **Reconnect** to change an endpoint. Undo and redo apply to card and connection edits. **Save canvas** checks the file revision. If another editor saved first, the current draft stays open and the other editor's version stays on disk.

| Keyboard action | Shortcut |
| --- | --- |
| Previous or next card | `[` or `]` |
| Find a card | J |
| Add, edit or connect | N, E or C |
| Open selected file or edit selected text | Enter |
| Move selection | Arrow keys, Shift for larger steps |
| Resize selection | Ctrl + arrow keys |
| Fit board or selection | Shift+1 or Shift+2 |
| Undo or redo | Ctrl/Cmd+Z or Ctrl/Cmd+Shift+Z |

## Notes Library and Documentation Library

Workspaces offers **Open as Notes Library** for folders marked with `.noteslibrary` or `.obsidian`. Notes Library uses filenames and supports file organization. Documentation Library uses page titles and its sidebar is for browsing.

- **Files** shows the tree. Click a folder name to open its `Folder/Folder.md` landing note, or expand its arrow. A breadcrumb click opens the landing note or reveals the folder in Files. When you close a tab, Files expands the folders leading to its file and scrolls it near the middle, without selecting it, including for files opened from Recent. **Alt+Left/Right** follows the active tab's history.
- **Search** offers **Search in File Names** or **Search within Documents** for supported text files. Separate keywords must all match. Quote a phrase to match its word order. **Show more notes** loads more results.
- **Calendar** opens `YYYY-MM-DD.md` notes wherever they are stored. A missing day offers to create one at the root. Use **Refresh daily notes** after outside changes.
- **Links** lists outgoing links, backlinks, unresolved links and counts. A link such as `[[Tech]]` checks the current folder and root before looking for a unique match within 10,000 entries. Use explicit paths for duplicates.

In writable libraries, use **New folder**, **F2** to rename, or right-click for **Rename…**, **Move…**, **Copy…** and **Delete…**. Drag an item onto a folder or empty sidebar space to move it. Moving resolves unsaved edits first and preserves history. Existing destinations are refused. Links keep their original paths. Renaming a folder also renames its matching landing note. Permanent deletion includes descendants and requires confirmation.

To favourite the open note on desktop, choose **File → Add to Favourites**. The favourite reopens the note inside this library rather than in the plain Markdown editor.

### Playlists

In **Playlist**, use the **New playlist** icon to name a queue. Choose **Add to playlist** from a Markdown note's actions. For a folder note, this adds only `Folder/Folder.md`. Entries show filenames; click one to open it in the document pane. Drag an entry to the line between notes to reorder it, or use its trailing **…** menu for **Move up/down**, **Repair reference** and **Remove entry**. The top **Playlist actions (…)** menu renames or deletes the queue. Removing entries or deleting the playlist keeps source notes. **This session** queues stay in memory.

The speaker at the top resumes the whole playlist from its saved place. Playback opens each note in the reader and highlights the spoken words; time skips can cross entries. While the playlist is playing or paused, the document's **Playlist read aloud…** option opens the same controls. Stop the playlist to use ordinary document read-aloud again. The playlist pane has no transcript or playback-status field.

For cleanup across libraries, see [Notes Library playlists in Reader history](../../../user/reader-history.md#notes-library-playlists).

For external vault launching, see [Obsidian desktop integration](../../obsidian/user/user.md).

## Embedded source files in Notes Library

Open Markdown, notebook, image, PDF, video and source files in Files. Videos open the full Video Player. In Markdown, `![[clip.mp4]]` plays inline from the start when you press Play. Attachment resolution checks beside the note, the root, then a unique match. Specify a path to resolve ambiguity. On desktop, images use an 8 MiB and 16-megapixel limit; on mobile, opening an image file has no size limit. PDFs use 32 MiB.

Image embeds can use standard attachment folders. Use an explicit relative
path to limit lookup to that path within the library. See
[Markdown image syntax](../../text_editor/user/user.md#markdown-images) for sizing.

Source types include JSON/JSONC, JS/MJS/CJS, CSS, TXT, CSV, YAML/YML, TOML, INI, XML, HTML, PY and TS. Use Save and Find/Replace in the source editor. Saves keep encoding and line endings and refuse externally changed files. LocalCrypt plaintext stays in memory. Read-only locations stay read-only. Source files have a 16 MiB limit. Hidden configuration is excluded.

## JSON data views in Notes Library

For standalone `.base` documents, see [Tables and properties in a base](bases.md). The data views below are embedded in Markdown.

Supported `dataviewjs` blocks run automatically in reading mode and leave the authored block intact. Reopen the note to reload changed data. For `data/items.json` use

```dataviewjs
const rows = JSON.parse(await dv.io.load("data/items.json"));
dv.table(["Name", "Quantity"], rows.map(row => [row.name, row.quantity]));
```

Call reusable scripts with `await dv.view("views/inventory", {path: "data/items.json"})`. Save the script as `views/inventory.js` or `views/inventory/view.js`. It receives `dv`, `dataview` and `input`. Plain load paths try the library root then the note folder. Explicit relative paths use the note folder and must stay inside the library. Extensionless loads may resolve to JSON. Missing text returns `undefined`. Invalid JSON, missing scripts and unsupported APIs show block errors.

Use `dv.table`, `dv.list`, `dv.header`, `dv.paragraph`, `dv.span` and `dv.fileLink` for display. `dv.current().file` describes the note. `dv.pages('"Folder"').array()` lists Markdown paths in a folder tree. `app.vault.getMarkdownFiles()` includes paths and `stat.size`. `dv.container.createEl` supports detached lists, links, paragraphs and spans. Full Dataview, third-party plugins, browser DOM and `view.css` are unsupported.

Runs have no network or host write access. Limits include 64 blocks, 128 file requests, 2 MiB per file, 8 MiB overall and 30 seconds. Closing, locking or switching notes retires the run. LocalCrypt content stays in memory.

## Explore the library graph

Explore incoming and outgoing connections, filter by metadata and inspect a note’s immediate neighborhood in the [Library graph](graph.md).

## Notes Library document groups

Open a file with **Open in new tab** to keep the active document. Drag an inner tab to reorder or split into up to three groups. Tabs retain drafts and back/forward history. Save applies to the focused tab. **Links** visibility is remembered per document tab.
