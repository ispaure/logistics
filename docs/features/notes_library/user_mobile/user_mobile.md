# Notes Library on mobile

[Notes Library guides](../notes_library.md)

Enable **Settings → Features → Notes Library**, then open **Documents → Libraries**. Text Editor and Notebooks have separate toggles. Use **New Notes Library…**, choose storage and a parent folder, enter a name and tap **Create library here**. The app creates a folder with a `.noteslibrary` marker. Local folders store plaintext. Use unlocked LocalCrypt for encrypted copies.

## Notes Library and Documentation Library

Discovery checks the storage root and two levels down for `.noteslibrary` or `.obsidian`. Open deeper libraries through File Browser. Download or sync cloud folders locally first. Documentation Library is the built-in guide viewer and its sidebar supports browsing and search.

### Open, edit and organize

- Use **New Document** for Markdown, Canvas, Base, Kanban or Remarkable Document. Pick a name and folder inside the library. Tap the pencil to edit a note. **Contents…** jumps to headings, **Find / replace…** opens Source search, and **Properties…** or **Edit YAML…** edits draft frontmatter. See the [mobile editor](../../text_editor/user_mobile/user_mobile.md).
- On iOS, use **Note actions → Add image or video…** in an ordinary local note. The attachment is copied beside the note. Save the note to keep its relative link. See [Markdown media limits](../../text_editor/user_mobile/user_mobile.md#media-in-folder-backed-markdown).
- Save, discard or cancel before leaving an edited note. A failed save keeps the draft. Markdown is limited to 16 MiB. Above 1 MiB, use Source editing. For notebooks, **Note actions → Save a copy…** exports a separate editable copy.
- In **Files**, tap a folder name to open `Folder/Folder.md` or tap its arrow to expand. The breadcrumb ends with the current filename. Tap a folder in the breadcrumb to open its landing note or reveal the folder. Swipe along the breadcrumb to reach earlier folders.
- Hold an entry or tap **…** for **Rename…**, **Move…**, **Copy…** and **Delete…**. Existing destinations are protected. Renaming a folder also renames its matching landing note. File links keep their original paths. Confirmed deletion permanently removes the selected entry and its contents.
- Open supported source files and use **••• → Save** or **Find / replace…**. PDFs scroll and videos open the native player. Markdown video embeds offer inline and fullscreen playback. In a protected session, either control opens the native player. See [source types and limits](../user/user.md#embedded-source-files-in-notes-library) and [data views](../user/user.md#json-data-views-in-notes-library).

### Note properties

A note's YAML properties appear in a **Properties** panel above the note. Tap the pencil to edit them: tap a value to change it, or use a property's menu to rename it, change its type or remove it. **Add property** adds one. A note without properties shows only a small **+ Add property** while editing, and nothing while reading. A type choice applies to the whole library and is saved in `.obsidian/types.json` when the library has that file. [Property types and limits](../user/user.md#note-properties)

### Canvas on a phone or tablet

Open a `.canvas` file from **Files** or use **New Document → Canvas**. Drag the board to pan and pinch to zoom. Tap **Fit** for an overview or **Jump** to find a card. The toolbar moves to the bottom on narrow screens. The library's Files and Links buttons remain available while the canvas owns the pan gesture.

Tap a card before dragging it. Its lower-right handle resizes it. Hold another card to extend the selection. **Edit → Position and size** provides numeric controls. **Add** offers text, vault files, web links and groups. Select a card, tap **Connect**, then tap another card or use **Choose target**. Tap a line to edit the label and endpoints or follow it in either direction. **Note actions → Save** writes the board. A save conflict keeps the draft open. [Card types and keyboard shortcuts](../user/user.md#canvas-documents)

### Find notes and links

To work with a `.base` file, open it in **Files**. Swipe the table horizontally and tap a column header to sort. The view picker and **View settings** stay above the table. [Tables and properties in a base](../user/bases.md)

Kanban notes open as boards. Swipe to move between lists; while a board is open, swipes stay on the board instead of opening the side panels, so use the toolbar buttons for Files and Links. To move a card, press and hold it until it lifts, then drag it into another list or position. Tap a card to edit, move or archive it. Tap its checkbox to mark it done. **New Document → Kanban** creates a board. [Kanban boards](../user/kanban.md)

Open the graph icon at the bottom of **Files** to explore the library. Drag or pinch the plot, or use **Nodes** to search the accessible list. **Open file** follows the selected item. [Library graph controls and search](../user/graph.md)

Open **Files** or swipe right across a note. Open **Links** or swipe left. Opening **Files** from a note, or going Back from it, expands the folders leading to the note and scrolls it near the middle of the list without selecting it, even when the note came from Recent. Tap outside a floating panel to dismiss it. Wide layouts show Files beside the document.

- **Search** offers **File names** and **In documents**, including unopened folders. Use **Show more notes** for additional results. Unlocked LocalCrypt filenames use the [protected search cache](../../rclone/user_mobile/localcrypt.md).
- Local filename results can appear with **Cached results · Checking…** while the library updates them. Tapping a cached result checks it immediately; a missing or changed item shows a message instead of opening stale information.
- **Calendar** finds `YYYY-MM-DD.md` across the library. Tap a day and choose a path if needed. A missing day offers to create one in a writable library. Refresh after outside changes.
- **Links → Out / Back** lists outgoing links and backlinks. Scans stay in memory and stop at 5,000 notes, 10,000 entries or 64 MiB. `[[Tech]]` checks the note folder and root, then tries a unique match. Use `[[Topics/Tech]]` for duplicates.

Recent reopens a document in its library. Session-only visits disappear when the library closes or locks. Close returns to the screen that opened the library.

### Playlists

In **Playlist**, tap the **New playlist** icon and name the queue. Choose **Add to playlist** in a Markdown note's **…** menu. A folder note's menu adds only `Folder/Folder.md`. Entries show filenames. Tap one to open it in the regular document reader, beside the playlist on wide layouts. Hold and drag an entry to the line between notes to reorder it. Each entry's trailing **…** menu offers **Move up/down**, **Repair reference** and **Remove entry**. The top **Playlist actions (…)** menu renames the queue. Removing an entry keeps the note.

The speaker icon at the top resumes the whole playlist from its saved place. Playback opens each note and highlights its spoken words. While playing or paused, the document's **Playlist read aloud…** option opens the same controls; stop the playlist to read a single document on its own. The playlist pane has no transcript or playback-status field. Time skips can cross entries. **This session** queues stay in memory. See [mobile Settings](../../../user_mobile/settings/settings.md) for lock-screen speech and playlist data clearing.
