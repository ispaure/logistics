# Files and documents in Logistics

Use **File Browser** to work with files on disk. Click **Open documents** in the
rail to return to the document you last used in that workspace. Right-click the
same icon to see the document types and open documents, including detached
windows. Try both views in the [first note walkthrough](user.md#make-a-note-and-reopen-it).

| I want to… | Go to |
| --- | --- |
| Move, copy, rename or inspect files | [Browse and organize a folder](#browse-and-organize-a-folder) |
| Find a file missing from results | [Search and inspect storage](#search-and-inspect-storage) |
| Split or detach open documents | [Work in several panes](#work-in-several-panes) |
| Open a configured folder or server | [Workspaces](#find-a-configured-integration), [SMB setup](#browse-an-smb-server) |
| Find a guide in the app | [Documentation browsing](#documentation-browsing) |

## Browse and organize a folder

Select a file to preview it, double-click to open it, or right-click to see
the available actions. For example, with the corresponding features enabled,
an EPUB opens in Books, a CBZ opens in Comics, and a ZIP or TAR opens in
Archives.

The right-click menu is grouped the same way in File Browser and in the
Workspaces **Files** pane: ways to open the item, then **Cut**, **Copy**,
**Paste** and **Copy Path**, then **Rename**, **Bulk Rename…**, **Make Link** and
**Move to Trash…**. Feature tools follow under their feature's name, such as
**Reading**, **Archives**, **Images** and **File Tools**, and **Reveal in
Finder** (Explorer on Windows) comes last. Right-click empty space to paste,
refresh or reveal the folder you are viewing.

Select one or more files or folders and drag them onto a folder, another tab,
or a detached File Browser window. Hover over a folder or tab during the drag
to open it. Move away to stop the timer or press **Escape** to cancel the drag.
Dropping items back into the folder they already belong to does nothing.
Dropping onto a subfolder moves them into it, as usual.

Use **Cut** and **Paste** from the context or Edit menu, or press **Ctrl/⌘+X**
and **Ctrl/⌘+V**. A move leaves both items in place when the destination already
has that name. A batch can finish some items before a conflict or cancellation.
Unlocked LocalCrypt folders accept moves. Moving out to ordinary storage asks
before creating decrypted files. Drops on an rclone remote tab upload a copy;
see [uploading by dropping](../features/rclone/user/user.md#upload-by-dropping).

Use the context menu to copy, rename or remove items. Use [Bulk
Rename](../features/bulk_rename/user/user.md) to preview a rename across many
files. Trash or Recycle Bin requires confirmation. If the location cannot
use Trash, the originals stay in place. Permanent deletion has no Undo.

An ordinary local SQLite database also has an **Inspect SQLite** action.
The inspector opens read-only. Supported primary-key tables allow staged
edits through **Enable editing → Save changes**. A failed save keeps the
database and pending edits. Managed databases stay read-only. See the
[SQLite guide](../../Python/commonUtils/docs/user/sqlite_browser/sqlite_browser.md?checkout).

### Exchange files with your file manager

Drag existing local files and folders between File Browser and Finder,
Explorer, or Dolphin. You can drag one item or a whole selection. Inside
Logistics, drop them on a folder, a File Browser tab, or the folder you are
viewing. For drops into Logistics, hold **Option** to copy or
**Command** to move on macOS. On Windows and Linux, hold **Ctrl** to copy or
**Shift** to move. Without a modifier, ordinary drops on macOS and Windows
move items on the same volume and copy across volumes. On Linux the desktop
proposes the action. Drops into unlocked LocalCrypt default to copying.

Open **Workspace actions** to see transfer progress and errors or to cancel.
An incoming drop preserves any destination with the same name. A batch can
leave some items transferred after cancellation or a conflict. For a drop
into a file manager, check that file manager for progress, conflict prompts,
and the final result.

To export from a remote or LocalCrypt tab, select items and choose
**File → Save Selected Items To…**, or right-click one item and choose **Save a
Copy To…**. Choose a local folder and approve creating readable copies there.
When the copies are saved, **Reveal in Finder** in the transfer window shows
them. They stay in your chosen folder after you lock the source. Remote tabs also accept dropped local files and
folders as uploads.

## Clipboard in protected sessions

Enable **Logistics Settings → Privacy & Security → Restrict clipboard in
protected sessions** to block supported Cut, Copy and Paste commands in
editors, selectable readers and chat. The setting is off by default. When
enabled, protection applies across every window in the current Logistics
process as soon as session-only credentials are active. Locking or removing the
last credentials restores these commands when the last retained protected view
has released its content.

Existing clipboard contents stay available to other apps. Clipboard history
and device sync are controlled by the operating system. On Linux desktops
with a primary selection, selecting text can still publish it there. File Browser
copy and move commands remain available and can use the file-manager clipboard.

## Search and inspect storage

Search and size charts use saved folder metadata. If you can see a file in
its folder and search omits it, choose **Refresh index** and let the
scan finish. That checks the whole subtree and takes priority over automatic
indexing once the current work can yield. **Queued for indexing** appears while
the refresh is waiting its turn. Open **Index details** to
find scan errors, and use **Measure** in the size chart to switch between
allocated disk space and file contents. **Settings → File indexing** controls
automatic scan depth and refreshes.

## Indexing across application instances

Open Logistics instances share indexing jobs. When you close a browser, its
live updates stop. The job can continue in another instance or resume on
the next launch. If **Index details** reports an unreadable folder, restore
access and refresh to try again.

## Work in several panes

On Home, choose **New / Open Document** beside **Features**. You can also go
straight to **Read & edit** below the feature cards and choose **Open…** or,
for formats you can create, **New**. Use **Logistics → New / Open Document…**, or
**+** in a document workspace, to open the same chooser without going home.
Cancelling the file picker returns to the chooser. Use **Logistics → Go to
Tool** to switch tools while leaving your documents open. **F11** toggles
fullscreen.

Side columns, such as the Workspaces sources, the Notes Library panel, the
Bulk Rename folders, the IDE file tree, LM Chat conversations and Git
navigation, open just wide enough for their own tabs or fields and stay that
width as the window grows. Drag the divider to choose another width: Logistics
keeps exactly that width, also in later sessions, however you resize the
window. Double-click the divider to return to the automatic width.

Drag a tab to a pane edge to split the view, onto another pane to combine
them, or out of the workspace to open a separate window. Double-click the
detached tab header or choose **Documents → Bring back** to return the tab.
Closing a detached window asks its editors about unsaved changes before removing
tabs. Cancel keeps the tabs and their selection in that window. A save you
already confirmed stays on disk. A tab finishing background work may disappear
while its window waits for the work to stop.

### Tab headers and detached creation

Use **+** to open a tab in the current window. The main workspace shows its
header with one tab. A detached window with one tab may use its title bar and
put **+** and **Dock to Main Window** beside the workspace controls. Scroll
arrows appear when the tab names need more room. IDE files and Notes Library
documents use a more compact inner strip. A dot beside a close icon marks
unsaved changes. A **New / Open Document** chooser follows its tab
when you move it. A background private open finishes in the chooser’s current
window. Closing the chooser before it finishes discards that request.
Right-click a tab for actions on that tab and its group. **Close Others**
keeps the clicked tab. **Move to Group** joins another column when the tab
can move there. **Split Left** and **Split Right** open another column within
the workspace. Primary tabs can also detach or dock back to the main window.
Path actions are available for eligible local items.

Use Command+T on macOS or Ctrl+T on Windows and Linux to open the primary
launcher in the current window. Command+W or Ctrl+W closes the innermost
tab. Add Shift to close the containing project, library or detached workspace
where supported. Physical Control+Tab and Control+Shift+Tab cycle within the
focused tab group. Press Escape to cancel a drag. On macOS, Command+[ and
Command+] navigate a Notes tab's history and Option+Arrow remains available for
text navigation.

When a File Browser window becomes too narrow for its split panes, the open
folders share one tab strip. Switch tabs as usual. Widen the window to restore
the split. Tabs opened in the meantime rejoin the group you opened them from.
The **Change file browser view** toolbar icon offers List, Tiles, Columns,
Treemap and Radial views, including in a single tab. When space is tight,
**Browser view options** holds the icon size setting. The selection preview
returns when there is room beside the file list. When you open a folder in
Tiles, file icons appear first while uncached thumbnails load afterwards.

On Windows and Linux, each File Browser and document tab displays its menus
inside its pane, below the tab strip. In the IDE the menu bar follows the
active project and its current editor.

The main File Browser keeps one attached tab. Closing the final tab in a
detached browser also closes that window.

## Saving in editors

An editor opened in its own window (Markdown, text, notebooks, canvases and
boards) has a save icon at the right end of its top row, besides **File →
Save** and Ctrl+S (⌘S). Documents in a [Notes Library](#notes-library) on your
own storage save themselves, so they show no Save button, and the IDE saves
by its own autosave setting.

Every reader and editor window has **File**, **Edit** and **View** menus with
the usual keys: Ctrl+W (⌘W) closes, Ctrl+F (⌘F) finds where there is text to
search, and Ctrl +, Ctrl − and Ctrl+0 (⌘ on macOS) zoom in, zoom out and reset
or fit, in PDFs, images, notebooks, boards, Markdown, the text editor and the
IDE. The video player lists its playback keys (Space, arrows, M, G, N, P, F) in
its **View** menu. In a Notes Library the same commands apply to the document
in front.

## Read and edit Markdown

Open Markdown from File Browser to read it. Hold **Alt/Option** while
opening, or use the **Markdown Editor** launcher, when you want to edit. Use
**Source** when you need to preserve syntax that Formatted mode may
normalize. Callouts such as `> [!note] Title` stay editable in Formatted mode.
When a callout contains a nested callout, list, table, heading, rule or code,
Formatted is unavailable for that document: the lines involved are tinted red in
Source, and Formatted returns once they no longer need exact editing. Drop a
file on the note, or paste a picture, to link it by a relative path; a pasted
picture asks where to save it first (see [Markdown files outside a
library](../features/notes_library/user/user.md#markdown-files-outside-a-library)).
Save when you are ready to write the file. If the file changed
outside Logistics, use **Save As** to keep both versions. See [Text
Editor](../features/text_editor/user/user.md) for plain-text editing or
[the compatibility page](../features/notes_library/obsidian_compat.md) for vaults kept by other apps.

## Find a configured integration

Use **Workspaces** to browse folders you use with an integration. **Local**
offers **Dropbox**, **Rclone Copies** and **On This Computer**. A managed
rclone copy is a separate folder on your computer. Its contents can differ
from the online folder until you sync them. **Cloud → Rclone Remotes** lists
online folders from loaded credentials. **Server** lets you add an SMB
server and open its shared folders in **Files**. It also lists remotes from
packages named **Network shares** or **Session network shares**. When
Notebooks is enabled, **Server → reMarkable** connects to a tablet over USB
to browse and retrieve notebooks, as on mobile.

Use **Credential** to narrow the list of copies or remotes. If the one you
want is missing, use **+ rclone** to open credential settings or unlock the
matching package. **Refresh folders** reloads the source. **Settings →
Workspaces → Show Legacy (session only)** reveals hidden legacy names until
the next launch. The same choice applies to every list of locations: credential
packages, Cache & history and the storages offered by Open, Save As and Choose folder.
With **All** credentials chosen, workspaces that come only from a hidden legacy
credential stay hidden too.

When no copies appear, choose **On This Computer** to browse other local
workspace folders. The details pane appears when you select a workspace.
Select a workspace to fill **Files**, then open any subfolders you need.
**Info** shows the workspace locations and their availability. **Actions**
contains commands for the selected workspace. Push and Pull use the
workspace named in **Actions**, even if **Files** is showing a subfolder.
**Info** and **Actions** fit the column's width; long paths scroll inside their
field instead of widening it. The status bar across the bottom of the window
shows the file index for the workspace in **Files**, as in File Browser, and
reports progress while folders are being found.
Right-click a local folder to reveal it in your system file manager.

### Browse an SMB server

1. Open **Workspaces → Server → Add server…**. Enter a connection name and
   the server hostname or IP address. Use your SMB account or choose **Connect
   as guest** if the server allows it. Change the domain or port if your server
   uses different settings.
2. Choose **Connect & browse** and open a share in **Files**. Open supported
   documents read-only. To keep a local copy, right-click a file or folder and
   choose **Download locally…**. You can also prepare readable copies for
   dragging to another window from the browser's **File** menu.
3. Choose **Server actions → Disconnect** to lock the connection in every
   browser window. Select the server and choose **Reconnect…** to sign in
   again. **Forget connection…** removes the connection and any saved
   credentials from this device.

Session-only connections remember their name and ask you to enter the server
address and sign-in again after disconnecting or quitting. To keep the
connection details and account credentials, select **Save credentials on this
device** and choose a credential passphrase. Logistics encrypts those details
and asks for the passphrase when reconnecting.

If the server is unreachable, check its address, port and network connection.
If it declines sign-in, check the account, domain and guest setting. If a
share is missing, return to the server root and refresh the listing.

On desktop, hover a document or browser tab to see its path and storage status,
such as **Cloud · Unlocked · Books · 🕵️ Session-Only**. Protected and remote
resources show their path within the provider. A browser outside a tab, such as
on the Workspaces page, shows a small storage icon at the start of its path bar
instead, with 🕵️ for session-only access; hover it for the full status. Tab
titles still end with the source in brackets, such as `cover.cbz [Local: Comics]`.

**Locked** and **Unlocked** tell you whether the protected source is
accessible. A **Session-Only** view needs an unlock again after the session
ends. An ordinary offline copy stays readable after locking. An encrypted
**LocalCrypt** copy requires the matching credentials. Enter its password
in the Files pane to browse. See [where your changes go](working-safely.md)
before moving or syncing either kind of copy.

## Remote tabs

Use **File → Open Remote…** or open a loaded remote in Workspaces. Remote
tabs search the current folder, open supported previews read-only and
accept dropped local items as uploads. To download a file or work offline, see [browsing remote
files](../features/rclone/user/user.md#browse-remote-files-directly).

## Notes Library

Choose **Notes Library → Open Folder…**, **New Library…**, a recent library, or use **Open as Notes Library** on
a marked workspace. See the [Notes Library
guide](../features/notes_library/user/user.md) for supported locations and
editing controls.

## Favourite files

Add a favourite from the open document: choose **File → Add to Favourites**
in its viewer or editor. The favourite remembers where you opened it, so
it reopens in the same place. A note favourited from Notes Library reopens in
that library; the same file favourited from the Markdown editor reopens there.
Adding the file again from another viewer replaces the saved place. When the
document is already a favourite, the command reads **Remove from Favourites**.
Videos use the heart button in the player header instead.

Home and the document chooser start with up to five files in each list.
Choose **Show more** for ten more entries or **Show all** for a short list.
Focus moves to the first new file. **Show fewer** returns to five entries.
When names match, check the folder or connection beside the
name. Hover over a shortened name for its full label.

Click a Recent or Favourites file name to reopen it, or
right-click the name for **Open** and, for favourites, **Remove from
Favourites**. Recent rows, File Browser and the Favourites list do not add
favourites. Use **×** to remove a favourite. Session-only favourites
appear after you unlock their credentials. See [reader history](reader-history.md)
for clearing Recent.

To hand a local file or folder to another app, drag it straight from File
Browser onto that app or a Finder window. In a remote or LocalCrypt browser,
right-click an item and choose **Save a Copy To…** to save a readable copy in a
folder you choose, then use **Reveal in Finder** in the transfer window.

## Central settings

Open **Logistics Settings** from the rail or floating Settings button. Use
**Features** if a tool is missing. See [Configuration](configuration.md)
for appearance, personal settings and updates.

## Documentation browsing

Open **Logistics → Help / Guides → Logistics Guide** for this guide, or
**File Browser → Help → File Browser Guide** for file workflows. Feature
**User Guide** buttons in Settings also open read-only Help. Expand folders or search
by filename, title or page text. Relative Markdown links stay in Help.
Web links open your browser, and local code links open Text Editor. Hold
**Alt/Option** when you intend to edit a guide.
