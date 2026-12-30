# Using Notes Library

[Notes Library guides](../notes_library.md)

With no library open, the Notes Library start view offers **Open Folder…** (Ctrl+O) for a Local or unlocked LocalCrypt folder; you can also drop a local folder onto it. **New Library…** asks for a location and a folder name, creates the folder with a `.noteslibrary` marker (the marker the mobile app uses to find libraries), and opens it. A tab's **+** menu offers **Open Library…**, **New Library…** and **Recent** libraries, in the same layout as Git and the IDE. **Recent libraries** lists up to five libraries you read recently. Select one to reopen it at its last note. Encrypted libraries appear only while their session is unlocked. Download cloud folders first. Each library has its own workspace tab. Choose **Edit Markdown** on an existing note, then **Formatted** or **Source**. **New Document** creates Markdown notes, canvases, bases, [Kanban boards](kanban.md) or, with Notebooks enabled, an `.rmdoc` drawing. In a library on your own storage, every document saves itself: a moment after you stop typing or drawing, and again when you open another document, so there is no Save button. Ctrl+S (⌘S) still saves at once. In LocalCrypt session-only or cloud libraries, documents show **Save** (Markdown while you edit it), and leaving an edited one asks you to save, discard or cancel. A failed save keeps the draft. Notes are limited to 16 MiB.

## Note properties

A note's leading YAML block appears as a **Properties** panel above the note. While editing in **Formatted** mode, add a property, change its name, type or value, or remove it. Types are Text, List, Number, Checkbox, Date, Date & time, Tags and Aliases. Links in property values open their notes. Clicking a tag searches the library for it. A note without properties shows only a small **+ Add property** while editing, and nothing while reading. Values too complex for a field stay as YAML; edit them with **Edit YAML…** or in **Source**.

A property's type applies to every note in the library. When the library already keeps property types from a vault (see [the compatibility page](../obsidian_compat.md)), types come from there, and choosing a type updates them while keeping other entries. Without such a file, type choices last for the session and no file is created. Read-only libraries show the types without saving them.

## Create and move notes

Select a folder in **Files** and click **New Markdown note** above the tree. Enter the name and press Enter to start editing. Selecting a file uses its containing folder. The arrow beside the button opens the full list of document types. You can also right-click a folder for **New Document**.

Drag a library item onto a folder to move it, or onto empty tree space to move it to the top level. Dropping onto a file targets its containing folder. To browse for a destination instead, right-click and choose **Move To…**. An existing destination stops a move.

Drag files from Finder, File Explorer or Dolphin onto **Files** to copy them into the target folder. Logistics leaves the originals in place and gives a copy a free name if needed. This action leaves the open note unchanged.

## Drop files into documents

Drag a file from **Files**, or from your computer's file manager, onto the open document:

- **Markdown note**: a link goes where you drop it. It uses the file's name, `[[report.pdf]]`, or the shortest part of its path that names only that file when another file has the same name, `[[2024/report.pdf]]`. Pictures are shown in place, `![[photo.png]]`, and notes are linked without `.md`, `[[Meeting]]`. Dropping on a note you are reading switches it to editing first. Links and pictures stay intact in **Formatted** editing too.
- **Canvas**: a file card appears where you drop it. Several files are placed in a small stack.
- **Better Canvas board**: files from **Files** become file cards. Files from your computer are stored in the board, as before.
- **Notebook (`.rmdoc`)**: pictures (PNG, JPEG, GIF, BMP or WebP, up to 12 MiB) are converted to notebook pictures and placed where you drop them, the same way **Add image** does.

If the file manager points to an existing file in the open note’s library, the note links to that file in place. A file from elsewhere is copied to the attachment folder configured for the library containing the note. If the name is taken, the copy gets a free name such as `Scan (2).png`. You can find the copy in **Files**.

If a drop stops partway through, check the list of saved files. **Retry** continues where the import stopped. **Insert available links** adds the links that are ready. **Cancel** leaves the note unchanged and keeps any files already saved in **Files**.

If the document can't use a file, such as a folder or a PDF dropped on a notebook page, a message says it was not added. Canvases and boards opened on their own, outside a library window, take files from your computer the same way.

### Paste pictures

Paste a picture copied from a web page, a screenshot tool or an image editor into a note being edited. It is saved in the attachment folder as `Pasted image 20261213-090507.png` and embedded where the cursor is, `![[Pasted image 20261213-090507.png]]`. Copied files paste like dropped files. A picture copied together with text, such as a spreadsheet range, pastes as text. On mobile, paste pictures while **Formatted** editing; Source editing pastes text only.

On a plain canvas, pasted pictures, files dropped from your computer and **Upload file** are also saved in the attachment folder and shown as file cards. A Better Canvas board keeps them inside the board instead.

### Library settings: where attachments go

Choose **File → Library Settings…** (on mobile, **Library settings…** in the document menu). Under **Pasted and dropped files**, choose:

- **Next to the note they are added to**, or
- **In one folder of the library**, such as `attachments`. Type the folder or use **Choose…**. A folder that doesn't exist yet is created when the first file is saved. Clear the name to use the top level of the library.

The choice is saved with the library, in `.noteslibrary/settings.json`, so it travels with the library to your other devices. Until you choose, the vault's own attachment setting applies (see [the compatibility page](../obsidian_compat.md)), and without one, files go next to the note. **Add image or video** on mobile uses the same folder.

### Markdown files outside a library

The Markdown editor also takes dropped and pasted files when a note is not in a library. There is no library to search for `[[name]]`, so links are ordinary relative paths that any Markdown reader understands: `![photo](media/photo.png)`, `[Report.pdf](../Report.pdf)`. A dropped file is linked where it is; nothing is copied.

A pasted picture has no file yet, so a save dialog opens in the note's folder. A file on another drive can't be reached by a relative path, so the same dialog offers to save a copy where the note can reach it. If you choose a place the note still can't reach, a message explains why nothing was added. Save a new note first; until it has a file, dropped files can't be linked. Notes kept in private or online storage can't link files from your computer. On mobile, a pasted picture is saved next to the note without asking, as **Add image or video** does.

## Canvas documents

Open a `.canvas` file from **Files**, or choose **New Document → Canvas**. A canvas also opens on its own, outside a library, from the file browser or **New Document** in any window. The toolbar above the board is one row of icons; hover over one to see its name. It holds undo and redo, the card types, **Draw** and **Save**. When the window is too narrow, the least-used card types move into the **+** menu, which lists every card type. Selecting a card shows its actions just above it. Turning on **Draw** shows a small bar floating over the top of the board, just under the toolbar, without moving the board; it stays until you turn **Draw** off. It is laid out like the notebook editor's: the pen, your saved pens, **+**, then **Eraser** and **Lasso**. The status line at the bottom of the window shows the board's messages, such as **Saved.** or **Unsaved changes**, on the same row as **Jump to Card**, the zoom buttons and **Fit Canvas**. In a library it runs the full width of the window, under the side panel too, like the File Browser's.

**Text**, **Heading**, **To-do**, **Table**, **Group**, **Column** and **Color** appear and are selected as soon as you add them. Use **Edit** above the card to edit its content directly or **Card color** to pick a swatch. Cards with a separate title can be renamed from **Rename and color**. Right-click empty space to add a text card or group there. File cards show note excerpts, images, PDF previews, notebook pages or a base view. Until its picture arrives, a card shows a soft pulse and a turning ring in the board's light or dark colors. A ring also turns while the board itself opens and over a video until it can play. The ring stays still when your system asks for reduced motion. Select a file or web card and choose **Open** for its full destination. **Edit** changes its reference. **Open at heading** accepts a heading, block or base view such as `#Schedule`.

Double-click a card, or select it and press Enter, to edit it on the board. Text cards, notes stored in a Better Canvas board and Markdown notes from the library edit as formatted Markdown, the way **Formatted** editing shows a note: headings, bold, italic, code and code blocks take their style as you type. The Markdown marks of the line or span the cursor is in stay visible, so you can change them: `## ` before a heading, `**` around bold, `*` or `_` around italic, `` ` `` around code, the fences around a code block, and `-` where a bullet shows. Elsewhere the marks are hidden and bullets show as •. Typing `*`, `_` or `` ` `` over selected text wraps it. Ctrl+B (⌘B) makes the selection bold, Ctrl+I (⌘I) italic, and Ctrl+Z (⌘Z) undoes typing. The card keeps exactly the Markdown you typed; copying, pasting and dragging text use plain Markdown. Heading, to-do and table cards edit as plain text. Escape, Ctrl+Enter (⌘Return) or clicking outside the card finishes the edit.

Drag empty space with the left mouse button to draw a selection box: it selects every card fully inside it, so you can move them together. Shift-drag adds to the selection. Middle-button drag and Space-drag pan, also across cards; on a touch screen, dragging empty space pans. Right-click a card or line for its actions, or empty space to add a text card or group there, select all, zoom to fit, or undo. Scroll to pan, or hold Ctrl or Command while scrolling to zoom around the pointer. Scrolling over a selected text or Markdown card scrolls its text instead. **Fit** shows the whole board. **Jump** searches card and group titles. Cards have rounded corners and a solid background; file cards show the file name in a band at the top. Drag a card to move it, or drag any of its corners or sides to resize it; the pointer changes to a resize arrow there. The middle of each side keeps its connection dot. The lower-right grip fades in while the pointer is over the card. On a touch screen, select the card first, then drag a corner or side. Delete or Backspace removes the selected cards or line. Tap a line or its label to select it. Text cards can take a shape from **Shape** above the card: rounded rectangle, pill, diamond, parallelogram, circle, predefined process, document or database. The shape is saved in the card's `styleAttributes`, which some other canvas editors also read; canvas readers without it draw a rectangle. Shift-click extends the selection. Shift-drag empty space encloses several cards. Moving a group also moves the cards fully inside it.

Hover over a card to see a small dot in the middle of each side. Drag from a dot to a dot on another card to connect them; the new line is selected. You can also use **Connect**, then choose the destination card. With a line selected, **Line ends** chooses a plain end or an arrow at either end, and **Line style** chooses solid, dashed or dotted. **Edit line** changes the label, endpoint sides, arrowheads, style and color. Select a connection and use **From** or **To** to follow it, or **Reconnect** to change an endpoint. Undo and redo apply to card and connection edits. **Save** checks the file revision. If another editor saved first, the current draft stays open and the other editor's version stays on disk. In a library on your own storage, boards save themselves like every other document there.

### Menus, shortcuts and right-click

On desktop, the window's **File**, **Edit**, **Insert** and **View** menus combine the library's commands with the commands of the document in front. Switching tabs, or opening a different kind of document, updates the menus. A command that both offer uses the document's version: in a board, Ctrl+Z (Command+Z) undoes the last board edit; in a note it undoes typing. Right-click a board for the commands that apply to the selection.

| Command | Shortcut |
| --- | --- |
| New document, new folder | Ctrl/Cmd+N, Ctrl/Cmd+Shift+N |
| Save | Ctrl/Cmd+S |
| Close tab | Ctrl/Cmd+W |
| Import files into a board | Ctrl/Cmd+Shift+I |
| Undo or redo | Ctrl/Cmd+Z or Ctrl/Cmd+Shift+Z |
| Edit card, delete selection | Enter, Delete or Backspace |
| Draw on a board | P |
| Lasso ink, eraser (while drawing) | V, E |
| Previous or next page of a notebook or PDF card | Page Up or Page Down |
| Fit board or selection | Shift+1 or Shift+2 |
| Zoom in, zoom out, actual size | Ctrl/Cmd+=, Ctrl/Cmd+−, Ctrl/Cmd+0 |
| Find a card | J or Ctrl/Cmd+J |
| Previous or next card | `[` or `]` |
| Move selection | Arrow keys, Shift for larger steps |
| Resize selection | Ctrl + arrow keys |
| Search the library, show Files | Ctrl/Cmd+Shift+F, Ctrl/Cmd+Shift+E |
| Back or forward | Alt+Left or Alt+Right |

Shortcuts that are also typing keys (Delete, Enter, P and the arrows) act on the board only while it has focus. Other keys work anywhere in the window.

In a group's **Rename and color** panel, use **Choose image…** to link a picture from the library or **Import image…** to pick one from your device. Better Canvas stores imported images inside the board. Canvas saves them in the library's attachment folder. Use **Change file…** on a file card to choose or import a replacement. Linked Kanban cards keep their board dimensions while editing. Scroll inside the card to reach more lists or tasks.

### Better Canvas boards

A Better Canvas board (`.bettercanvas`) is a canvas that keeps its own content inside the file. Choose **New Document → Better Canvas** to create one. It opens in the same editor as a `.canvas` file, with more card types:

- **Note** writes a note stored inside the board. Select it and choose **Edit** to change it.
- **Upload** and **File → Import Files into Board…** copy files from your computer into the board. Pasting or dropping files does the same.
- **Move to library…** turns a stored note or file into a library file. The card then points to that file.
- **Board** creates a sub-board: a separate `.bettercanvas` file in a folder named after this board. Its card shows the sub-board's title, card count and a thumbnail. Open it to go inside; the trail at the top left leads back up.
- **Heading**, **To-do**, **Table**, **Color** and **Column** organize the board. Tap a to-do item's box to tick it. Cards dropped on a column stack inside it.
- Videos play on the board. Select a video and choose **Play**.
- A notebook stored in the board opens in a new tab with **Edit notebook**. Its breadcrumb shows the board it is stored in, and **Save** stores the notebook back in the board. A board opened on its own opens the notebook in its own window.
- Notebook and PDF cards show one page at a time, with buttons to turn pages. A page that takes a moment to draw shows the same loading animation. Pages are drawn again at a higher resolution as you zoom in. A card keeps the page you left it on: the board saves it, so the card reopens there. Turning pages never asks you to save: when page turns are the only change, the board saves them itself when you leave, wherever it is stored. On a board you cannot edit, the page is kept until you close it.
- **Open** on a card that points to a library file opens that file in a new tab and keeps the board open.

In **Files**, a board has an arrow like a folder. Expand it to list the notes and files stored inside. Choosing one opens it in the current tab, like any other document: a notebook opens as itself, under its board in the breadcrumb, and anything else opens the board with that card selected. Choose the board in the breadcrumb to go back to it.

Choose a brush to draw with it, then click the selected brush again for its nib, ink color and width. Click **Point and pan** (the arrow just left of the brushes) to return to moving and selecting cards. A narrow desktop toolbar shows **Draw** (P) to open the same tools in a bar below it. Strokes are vector ink using the same brushes as notebooks, with pressure and tilt where the pen reports them. Two pens can be saved next to it, so the bar shows three brushes at most, as in the notebook editor: **+** saves the current brush, color and width (it goes away once two are saved), and right-clicking a saved pen removes it. A `.bettercanvas` board keeps its saved pens in its own file, so they come back whenever it is opened, on any device; a plain `.canvas` file uses the pens saved on this computer. **Eraser** (E) has two kinds: one that cuts away only the part of a stroke you rub, and one that removes whole strokes; click **Eraser** again to choose the kind and its size (Small, Medium or Large). Clicking the board closes these options. Ink never gets in the way: clicking or dragging on it reaches the card or board underneath, so a drag over ink pans. To move ink, turn on **Draw**, choose **Lasso** (V), then tap a stroke or draw a loop around strokes, and drag the selection. The lasso picks up only ink, leaving cards in place. Selecting part of a drawing splits those strokes into their own drawing. On phones and tablets a stylus (Apple Pencil or an Android pen) draws on a board without choosing **Draw** first: it turns **Draw** on, and fingers keep panning and selecting. To draw with a finger, choose a brush. Tap **Point and pan** to stop drawing. When **Settings › Apple Pencil › Only Draw with Apple Pencil** is on (iPad and iPhone Duo), fingers never draw. An Apple Pencil double-tap, or a squeeze on Apple Pencil Pro, does what that settings page chooses: switch to the eraser and back, switch to the previous tool (pen, eraser or lasso), or open the selected brush’s options. The eraser end of a stylus erases, whichever tool is chosen. A stylus that reports no pressure, such as on iPhone Duo, draws at the brush's standard pressure. While the pen touches the screen, and for a moment after it lifts, a resting hand neither pans nor draws. On desktop, pens draw only while **Draw** is on, like the mouse. Ink follows light and dark mode. Notebook and PDF cards use the paper appearance chosen for that type (Follow system, Light or Dark) in the [notebook](../../notebooks/user/user.md) or [PDF](../../reading/user/pdf.md) reader; Follow system matches the board's light or dark mode, and a new choice redraws open boards.

The file is a single package, so copying or moving it moves the whole board. Saving keeps only the stored notes and files that cards still use. Library search and links read the board's cards the same way they read a `.canvas` file.

## Notes Library and Documentation Library

Workspaces offers **Open as Notes Library** for folders marked with `.noteslibrary` and for vaults (see [the compatibility page](../obsidian_compat.md)). Notes Library uses filenames and supports file organization. Documentation Library uses page titles and its sidebar is for browsing.

- **Files** shows the tree. Click a folder name to open its `Folder/Folder.md` landing note, or expand its arrow. A breadcrumb click opens the landing note or reveals the folder in Files. When you close a tab, Files expands the folders leading to its file and scrolls it near the middle, without selecting it, including for files opened from Recent. **Alt+Left/Right** follows the active tab's history. Above the tree, the folder toggle shows **Collapse all folders** while any folder is open. Once everything is collapsed it becomes **Expand all folders**, which opens every folder, loading subfolders as needed.
- **Search** offers **Search in File Names** or **Search within Documents** for supported text files. Separate keywords must all match. Quote a phrase to match its word order. **Show more notes** loads more results.
- **Calendar** opens `YYYY-MM-DD.md` notes wherever they are stored. A missing day offers to create one at the root. Use **Refresh daily notes** after outside changes.
- **Links** lists outgoing links, backlinks, unresolved links and counts. This includes links to library files from Canvas and Better Canvas cards. A link such as `[[Tech]]` checks the current folder and root before looking for a unique match within 10,000 entries. Use explicit paths for duplicates.

On desktop, use **F2** or **Rename…** to change an item's name in its current folder. **Move To…** and **Copy To…** open a folder picker. **Duplicate** makes a copy beside the original. Access these commands by right-clicking an entry or pressing **Shift+F10**. Local libraries also offer **Reveal in Finder**.

Right-click a folder for **New Folder…** or **New Document**. Enter the name to create it inside that folder. Right-click empty space to create at the top of the library. Drag an item onto a folder or empty sidebar space to move it. Moving resolves unsaved edits first and preserves history. Existing destinations are refused. Renaming a folder also renames its matching landing note. Permanent deletion includes descendants and requires confirmation.

Moves and renames within a library update references that resolve to a known file or folder. This includes Markdown and Kanban links and embeds, Canvas and Better Canvas card files and backgrounds, and literal `link()`, `file.hasLink()` and `file.inFolder()` arguments in Bases. Relative links inside moved notes are rebased when needed. Link labels and heading or block targets are preserved. Ambiguous and unresolved links, code examples, and paths computed by scripts are left as written. If a file cannot be read or safely updated, the move finishes and the library reports the skipped file count.

On desktop, the breadcrumb row for an open document ends with **⋯** followed by **Links**. **⋯** lists the document's File commands and the file actions from the Files tree. Below the breadcrumbs are the controls for the open document, including Markdown's **Edit** and **Contents**, a PDF's **Find in PDF**, and a board's editing tools. PDF page navigation and board zoom are in their footers.

To favourite the open note on desktop, choose **File → Add to Favourites**. The favourite reopens the note inside this library rather than in the plain Markdown editor.

### Playlists

In **Playlist**, use the **New playlist** icon to name a queue. Choose **Add to playlist** from a Markdown note's actions. For a folder note, this adds only `Folder/Folder.md`. Entries show filenames; click one to open it in the document pane. Drag an entry to the line between notes to reorder it, or use its trailing **…** menu for **Move up/down**, **Repair reference** and **Remove entry**. Right-click an entry, or press Shift+F10 or the Menu key, to open the same menu. The top **Playlist actions (…)** menu renames or deletes the queue. Removing entries or deleting the playlist keeps source notes. **This session** queues stay in memory.

The speaker at the top resumes the whole playlist from its saved place. Playback opens each note in the reader and highlights the spoken words; time skips can cross entries. While the playlist is playing or paused, the document's **Playlist read aloud** option opens the same controls. Stop the playlist to use ordinary document read-aloud again. The playlist pane has no transcript or playback-status field.

Each playlist is saved inside the library, in its hidden `.noteslibrary/playlists` folder, so it follows the library when you move, sync or copy it. A LocalCrypt library encrypts its playlists like its notes. A library that cannot be changed keeps **This session** playlists only. A vault (see [the compatibility page](../obsidian_compat.md)) gains a `.noteslibrary` folder for this; its existing settings folder is not changed.

For opening a vault in Obsidian, see [Obsidian compatibility](../obsidian_compat.md).

## Embedded source files in Notes Library

Open Markdown, notebook, image, PDF, video and source files in Files. Videos open the full Video Player. In Markdown, `![[clip.mp4]]` plays inline from the start when you press Play. Attachment resolution checks beside the note, the root, then a unique match. Specify a path to resolve ambiguity. Images and PDFs open in the same viewer as when opened by themselves: PDFs keep Find (Ctrl+F) and page links, and images zoom with Ctrl+wheel or a pinch. On desktop, images use an 8 MiB and 16-megapixel limit; on mobile, opening an image file has no size limit. PDFs use 32 MiB.

Image embeds can use standard attachment folders. Use an explicit relative
path to limit lookup to that path within the library. See
[Markdown image syntax](../../text_editor/user/user.md#markdown-images) for sizing.

Source types include JSON/JSONC, JS/MJS/CJS, CSS, TXT, CSV, YAML/YML, TOML, INI, XML, HTML, PY and TS. Use Save and Find/Replace in the source editor. Saves keep encoding and line endings and refuse externally changed files. LocalCrypt plaintext stays in memory. Read-only locations stay read-only. Source files have a 16 MiB limit. Hidden configuration is excluded.

## JSON data views in Notes Library

For standalone `.base` documents, see [Tables and properties in a base](bases.md). The data views below are embedded in Markdown.

Supported `dataview` query blocks and `dataviewjs` script blocks run automatically in reading mode and leave the authored block intact. A query such as `LIST FROM "Projects" WHERE status = "active" SORT file.name` lists matching notes as links; `TABLE` shows columns. Reopen the note to reload changed data. For `data/items.json` use

```dataviewjs
const rows = JSON.parse(await dv.io.load("data/items.json"));
dv.table(["Name", "Quantity"], rows.map(row => [row.name, row.quantity]));
```

Call reusable scripts with `await dv.view("views/inventory", {path: "data/items.json"})`. Save the script as `views/inventory.js` or `views/inventory/view.js`. It receives `dv`, `dataview` and `input`. Plain load paths try the library root then the note folder. Explicit relative paths use the note folder and must stay inside the library. Extensionless loads may resolve to JSON. Missing text returns `undefined`. Invalid JSON, missing scripts and unsupported APIs show block errors.

Use `dv.table`, `dv.list`, `dv.header`, `dv.paragraph`, `dv.span`, `dv.el` and `dv.fileLink` for display; links open the note. `dv.current()` and `dv.page(path)` return a page: its `file` fields (name, path, folder, link, tags, links and dates) plus its properties. `dv.pages()` returns every note as a data array that you can filter, sort, group and map, for example `dv.pages('"Folder"').where(p => p.rating > 3).sort(p => p.file.name)`; sources may be folders, tags and links. `app.vault.getMarkdownFiles()` includes paths and `stat.size`. `dv.container.createEl` supports detached lists, links, paragraphs, spans, headings and emphasis. See [the supported API and its gaps](../obsidian_compat.md#data-views). Third-party plugins, browser DOM and `view.css` are unsupported.

Runs have no network or host write access. Limits include 64 blocks, 128 file requests, 2 MiB per file, 8 MiB overall and 30 seconds. Closing, locking or switching notes retires the run. LocalCrypt content stays in memory.

## Open the Neural view

Explore incoming and outgoing connections, filter by metadata and inspect a note’s immediate neighborhood in the [Neural view](neural_view.md).

## Notes Library document groups

Open a document with **Open in New Tab**, or drag it from Files into the tab bar. The tabs slide apart to show where it will open. Dropping a document that is already open moves its existing tab, preserving any draft. Drag an inner tab to reorder or split into up to three groups. Tabs retain back/forward history. Markdown's document actions sit below its breadcrumbs. Save applies to the focused tab. **Links** visibility is remembered per document tab.
