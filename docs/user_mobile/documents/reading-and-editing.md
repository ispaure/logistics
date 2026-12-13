# Reading and editing on mobile

Open a book, comic or PDF from a folder in Workspaces or the document
drawer. This guide covers the controls inside readers and editors.
For finding a file, switching between open documents or checking its
storage location, use [Documents and readers](documents.md).

## Saving

Editors save with a checkmark that appears once you have unsaved changes. On
iOS it is the highlighted checkmark at the end of the top bar, and Android
shows the same checkmark in its top bar. Notebooks opened on their own show it
too. Documents in a Notes Library on your own storage save themselves a couple
of seconds after you stop editing, so they show no checkmark. In session-only
or cloud libraries, every library document shows it. With a hardware keyboard,
Cmd/Ctrl+S saves at once.

## Reading and editing

Turn EPUB pages with horizontal swipes or Previous/Next. Drag the progress
slider to jump between chapters or comic/PDF pages. Open **Actions** for
Appearance and fullscreen. EPUB text size is also available with a pinch
or in Settings. Comics open with controls hidden. Tap the page to reveal
them or use **Show reading controls** when available. On supported wide
layouts, use **Open beside another document** for a second pane. Swipe
toolbar actions sideways on narrow Android screens to reach hidden
buttons. See [comic gestures](../../features/comics/user_mobile/gestures.md)
for page navigation and magnification.

If opening another document fails because the workspace is full, close
a file in **Documents → Recent** and retry. You can keep up to 32 documents
open. Local, LocalCrypt and remote documents that use provider readers
share four slots and a 32 MiB file content budget. If one document alone
exceeds that budget, the reader cannot open it.

Folder-backed readers retain supported positions during the app session.
Imported books store reading progress. If a private reader locks,
unlock its source and reopen the file. See [reader history and
credentials](../../user/reader-history.md) for when private references and
positions can be restored.

## Mark a document read or a video watched

Open the file's action menu in Documents or File Browser. Marking a file
read or watched keeps your saved position. Marking it unread or unwatched
resets the position. When you reopen the file, its displayed percentage
follows the position in the reader or player.

## Work with a Markdown draft

Use **Command-C/X/V** on iPhone or iPad, or **Ctrl-C/X/V** on Android, to
copy, cut or paste in the focused editor. The session-only clipboard
setting also applies to these shortcuts.
Command-S or Ctrl-S saves the formatted draft, and Command-Z or Ctrl-Z undoes.

Tap **Edit Markdown** to enter the editor. Choose **Format** for headings,
lists, links, code and tables. Editing a formatted block can normalize its
Markdown, so use **Source** for reference links or wiki aliases. A leading
YAML block appears as a **Properties** panel: tap a value to change it, or use
a property's menu to rename, retype or remove it. Complex YAML stays as text;
edit it in **Source**. **View document** previews the current draft. On
iOS, look for this action under **•••** while Save is visible. Use
**Actions → Rename document…** for a managed document. For saving and
editing limits, see [Text and Markdown](documents.md#text-and-markdown).

## Markdown read-aloud

Open **Read aloud** from the speaker button or the iOS **•••** menu.
Choose a speed and tap **Play**. Select text first to read only that selection.
Use **Settings → Read aloud → Read-aloud voice → Load installed voices** to
choose an offline system voice. If Android lists none, install voice data in
system text-to-speech settings and reopen Read aloud. Tap the 15-second controls
to skip, **Stop** to end playback, or **Close** to hide the panel. Leaving the
viewer or locking private content stops playback unless protected background
speech is enabled for the current session.
See [Samsung's voice setup guide](https://www.samsung.com/us/support/answer/ANS10003701/).

## PDF documents

Open PDFs read-only from Local, LocalCrypt, or a remote. Enter a page number
and tap **Go**, or swipe up or down. If an inline tool is open, tap Back to
dismiss it and keep reading.
See the [mobile PDF guide](../../features/pdf/user_mobile/user_mobile.md).

## Images beneath iOS side controls

With an iOS side toolbar, standalone images can extend beneath the controls.
Pinch to zoom and drag to pan. Partial folds and Reduce Transparency keep
images inside the safe viewing area. Fitted PDF and comic pages also stay
clear of the controls.
