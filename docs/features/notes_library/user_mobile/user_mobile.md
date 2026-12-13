# Notes Library on mobile

[Notes Library guides](../notes_library.md)

Enable **Settings → Features → Notes Library**, then open **Documents → Libraries**. Text Editor and Notebooks have separate toggles. Use **New Notes Library…**, choose storage and a parent folder, enter a name and tap **Create library here**. The app creates a folder with a `.noteslibrary` marker. Local folders store plaintext. Use unlocked LocalCrypt for encrypted copies.

## Notes Library and Documentation Library

Discovery checks the storage root and two levels down for `.noteslibrary` or `.obsidian`. Open deeper libraries through File Browser. Download or sync cloud folders locally first. Documentation Library is the built-in guide viewer and its sidebar supports browsing and search.

### Open, edit and organize

- Use **New Document** for Markdown, Canvas, Base, Kanban or Remarkable Document. Pick a name and folder inside the library. Tap the pencil to edit a note. **Contents…** jumps to headings, **Find / replace…** opens Source search, and **Properties…** or **Edit YAML…** edits draft frontmatter. See the [mobile editor](../../text_editor/user_mobile/user_mobile.md).
- On iOS, use **Note actions → Add image or video…** in an ordinary local note. The attachment is copied beside the note. Save the note to keep its relative link. See [Markdown media limits](../../text_editor/user_mobile/user_mobile.md#media-in-folder-backed-markdown).
- In a library on your own storage, notes, text files, notebooks, boards, bases and Kanban boards save themselves a couple of seconds after you stop editing, and when you leave them; **Note actions → Save** (or Cmd/Ctrl+S) saves at once. In LocalCrypt session-only or cloud libraries, save, discard or cancel before leaving an edited note. A failed save keeps the draft and is tried again after your next edit. Markdown is limited to 16 MiB. Above 1 MiB, use Source editing. For notebooks, **Note actions → Save a copy…** exports a separate editable copy.
- In **Files**, tap a folder name to open `Folder/Folder.md` or tap its arrow to expand. The toggle above the tree collapses every folder, then switches to **Expand all folders**. The breadcrumb ends with the current filename. Tap a folder in the breadcrumb to open its landing note or reveal the folder. Swipe along the breadcrumb to reach earlier folders.
- To link a file, hold it in **Files** and drag it onto the open document (on a wide screen, where **Files** stays beside the document). A note gets a link where you drop it, such as `[[report.pdf]]`, using a longer path only when another file has the same name. A note you are reading opens for editing first; in Source editing the link goes on a new line at the end. A canvas or board gets a file card where you drop it. A notebook page takes pictures, converted like **Add image**. If the document can't use the file, a message says it was not added. See [drop files into documents](../user/user.md#drop-files-into-documents).
- **Library settings…** in the document menu chooses where pasted pictures and files added from outside the library are saved: next to the note, or in one folder of the library (**Choose folder…**). **Add image or video** uses the same place, and so does a picture pasted while **Formatted** editing (it is embedded where the cursor is). Markdown files opened outside a library save pasted pictures next to the note. The choice is saved with the library, so desktop and your other devices use it too. See [library settings](../user/user.md#library-settings-where-attachments-go).
- Hold an entry or tap **…** for **Rename…**, **Move…**, **Copy…** and **Delete…**. Existing destinations are protected. Renaming a folder also renames its matching landing note. File links keep their original paths. Confirmed deletion permanently removes the selected entry and its contents.
- Open supported source files and use **••• → Save** or **Find / replace…**. PDFs scroll and videos open the native player. Markdown video embeds offer inline and fullscreen playback. In a protected session, either control opens the native player. See [source types and limits](../user/user.md#embedded-source-files-in-notes-library) and [data views](../user/user.md#json-data-views-in-notes-library).

### Note properties

A note's YAML properties appear in a **Properties** panel above the note. Tap the pencil to edit them: tap a value to change it, or use a property's menu to rename it, change its type or remove it. **Add property** adds one. A note without properties shows only a small **+ Add property** while editing, and nothing while reading. A type choice applies to the whole library and is saved in `.obsidian/types.json` when the library has that file. [Property types and limits](../user/user.md#note-properties)

### Canvas on a phone or tablet

Open a `.canvas` or `.bettercanvas` file from **Files**, or use **New Document → Canvas** or **Better Canvas**. Both also open on their own from any file browser. Drag the board to pan and pinch to zoom. The view controls (**Jump**, **Fit** and zoom) float at the bottom centre of the board. The library's Files and Links buttons remain available while the canvas owns the pan gesture.

The toolbar row above the board shows icons for the most-used card types, **+** for every card type, **Draw**, then undo and redo, plus **Save** where the library does not save the board itself. A selected card's actions and the pen's brush, colors and width appear in a small bar above the view controls. Dragging over ink pans the board; to move ink, choose **Lasso** in the pen bar, tap a stroke or draw a loop around strokes, then drag them. The pen bar also has the two eraser kinds and sizes, and up to three saved pens: **+** saves the current pen, and holding a saved pen removes it. Drag a card to move it, or drag its lower-right grip to resize it. Hold another card to extend the selection. To connect cards, drag from the dot in the middle of a card's side to a dot on another card, or select a card, tap **Connect**, then tap another card. Tap a line to choose its ends (plain or arrow) and style (solid, dashed or dotted), edit its label, or follow it in either direction. Notebook and PDF cards have page buttons, sharpen as you zoom in and reopen on the page you left them on. Page turns save without asking, even in LocalCrypt and session-only libraries. To keep large boards smooth, shadows and very fine detail are simplified on phones and tablets.

With a keyboard, use **Command** on iPhone and iPad or **Ctrl** on Android: **S** saves, **Z** undoes, **Shift-Z** or **Y** redoes, **A** selects every card and **+**, **-** or **0** zoom. **Delete** removes the selection. With a mouse or trackpad, hold Command or Ctrl and scroll to zoom, or pinch on the trackpad. The graph zooms the same way.

**Note actions** repeats the board's main commands: **Save**, **Add card…**, **Draw**, **Import files into board…**, **Move selected to library…**, **Fit canvas** and **Jump to card…**. A save conflict keeps the draft open. Notes stored in a board are edited on the board. **Edit notebook** opens a notebook stored in the board in place of the board; its breadcrumb shows the board, **Save** stores it back in the board, and Back returns to the board. In **Files**, the arrow beside a board lists the notes and files stored inside: a notebook opens as itself, and anything else opens the board with that card selected. [Card types, menus and shortcuts](../user/user.md#canvas-documents) · [Better Canvas boards](../user/user.md#better-canvas-boards)

### Find notes and links

To work with a `.base` file, open it in **Files**. Swipe the table horizontally and tap a column header to sort. The view picker and **View settings** stay above the table. [Tables and properties in a base](../user/bases.md)

Kanban notes open as boards. Swipe to move between lists; while a board is open, swipes stay on the board instead of opening the side panels, so use the toolbar buttons for Files and Links. To move a card, press and hold it until it lifts, then drag it into another list or position. Tap a card to edit, move or archive it. Tap its checkbox to mark it done. **New Document → Kanban** creates a board. [Kanban boards](../user/kanban.md)

Tap the graph icon to the right of the folder toggle at the top of **Files** to explore the library. The graph opens as a page in your note history: Back returns to the note you were reading, and Forward returns to the graph. Drag or pinch the plot, hold a node still for half a second, then drag it to move its cluster, or use **Nodes** to search the accessible list. **Open file** follows the selected item. [Library graph controls and search](../user/graph.md)

Open **Files** or swipe right across a note. Open **Links** or swipe left. Opening **Files** from a note, or going Back from it, expands the folders leading to the note and scrolls it near the middle of the list without selecting it, even when the note came from Recent. Tap outside a floating panel to dismiss it. Wide layouts show Files beside the document.

- **Search** offers **File names** and **In documents**, including unopened folders. Use **Show more notes** for additional results. Unlocked LocalCrypt filenames use the [protected search cache](../../rclone/user_mobile/localcrypt.md).
- Local filename results can appear with **Cached results · Checking…** while the library updates them. Tapping a cached result checks it immediately; a missing or changed item shows a message instead of opening stale information.
- **Calendar** finds `YYYY-MM-DD.md` across the library. Tap a day and choose a path if needed. A missing day offers to create one in a writable library. Refresh after outside changes.
- **Links → Out / Back** lists outgoing links and backlinks. Scans stay in memory and stop at 5,000 notes, 10,000 entries or 64 MiB. `[[Tech]]` checks the note folder and root, then tries a unique match. Use `[[Topics/Tech]]` for duplicates.

Recent reopens a document in its library. Session-only visits disappear when the library closes or locks. Close returns to the screen that opened the library.

### Playlists

In **Playlist**, tap the **New playlist** icon and name the queue. Choose **Add to playlist** in a Markdown note's **…** menu. A folder note's menu adds only `Folder/Folder.md`. Entries show filenames. Tap one to open it in the regular document reader, beside the playlist on wide layouts. Hold and drag an entry to the line between notes to reorder it. Each entry's trailing **…** menu offers **Move up/down**, **Repair reference** and **Remove entry**. The top **Playlist actions (…)** menu renames the queue. Removing an entry keeps the note.

The speaker icon at the top resumes the whole playlist from its saved place. Playback opens each note and highlights its spoken words. While playing or paused, the document's **Playlist read aloud…** option opens the same controls; stop the playlist to read a single document on its own. The playlist pane has no transcript or playback-status field. Time skips can cross entries. **This session** queues stay in memory. Other playlists are saved inside the library, in its hidden `.noteslibrary/playlists` folder, so they follow it when it is moved, synced or copied; a LocalCrypt library encrypts them. See [mobile Settings](../../../user_mobile/settings/settings.md) for lock-screen speech.
