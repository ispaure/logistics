# Workspaces on mobile

Use **Workspaces** when you want to browse files where they are stored.
For instance, open **Local → On My Phone** or **On My Tablet** to find a
note you made in Logistics or a file another app shared with it. Tap a
folder to enter it and a file to open it. You can return to the folder
with Back or resume the file later from **Documents → Recent**.

## Choose the folder to browse

| Source | What you will find |
| --- | --- |
| **Local → On My Phone / On My Tablet** | Ordinary files and files shared with Logistics. |
| **Local → External** (iPhone and iPad) or **External storage…** (Android) | Connected drives, SD cards and available folders. |
| **Local → Rclone Copies** | Managed offline copies, including readable copies and encrypted LocalCrypt copies. |
| **Cloud → Rclone Remotes** | Online folders from loaded credential packages. |
| **Server → Computer** | [SMB or Mac shares](../../features/rclone/user_mobile/connections.md#smb-and-mac-shared-folders) added through **Add share…** and their offline copies. SMB remotes from credential ZIPs appear in Cloud. |
| **Server → reMarkable** | Browse tablet folders over SSH with the tablets saved in **Settings → Connections → reMarkable**, or retrieve an individual notebook. To send notebooks, select one or more `.rmdoc` files in Files, choose **Copy** or **Move** and pick **reMarkable** as the destination. Available with Notebooks on, even when rclone is off. See [tablet notebooks](../../features/notebooks/user_mobile/user_mobile.md#retrieve-and-send-tablet-notebooks). |

Read [remote and offline files](../documents/remote.md) to see where you can
edit and when an encrypted folder needs a password. Use **Credential** to
narrow the Rclone Copies or Cloud list. If your folder is missing, load or
unlock the matching package in [Remote
connections](../../features/rclone/user_mobile/connections.md). If the list
failed to load, tap **Try again**.

Wide windows show the workspace list beside the browser. Narrow windows
open the browser on its own screen. Rotating or folding keeps your current
folder. Use the folder-view button in the Workspaces header, next to Transfers,
to switch Rclone Copies, Cloud and Server → Computer between a hierarchy and a flat list.

## Use a connected drive

Connect the drive, then open **Workspaces → Local**.
Browsing a drive leaves your [managed storage setting](../settings/settings.md#file-storage)
and existing sync mappings alone.

- **Android 11 and later** lists mounted removable drives under **External storage…**. If prompted,
  enable **All files access** in Android Settings and tap **External storage…**
  again. The Android system folder and Logistics collection folder stay
  separate. Earlier supported Android versions expose only the app's own
  storage area on a removable card.
- **iPhone and iPad** have an **External** tab beside **On My Phone** or
  **On My Tablet**. The list refreshes while you browse it. If the drive
  appears, tap **Allow access…**. Otherwise tap **Choose folder in Files…**.
  In Files, select the drive or the folder you want Logistics to browse.
  When the drive reconnects, tap the saved folder to reopen it. Some providers
  may require you to grant access again. **Disconnect folder…** closes the
  current session. To remove saved access, open **Settings → Connections →
  External Storage** and tap **Forget**. Files stay on the drive.

For a file or folder, tap **… → Copy to…** to keep the original or **Move…**
to remove it after transfer. Choose the destination, open the folder and
tap **Copy here** or **Move here**. The destination form shows the selected
filename. For several items, **Review items** lists the names before you
confirm. To transfer several items, use **Select
items** and the copy or move button. A drive marked **read-only** can be
a source. It won't appear as a writable destination.

Connect a drive in Workspaces first. Open, Save As, Copy, Move and
Download list available locations directly. On iPhone and iPad, choosing
an available remembered folder reopens its saved access. If it is missing,
check the connection in **Workspaces → Local → External**.

On a local name conflict,
choose **Keep both**, **Skip**, or **Review later**. **Replace file** is
available for a different regular file. The app checks the original version
again before replacing it. Apply a choice to remaining conflicts in a batch
when appropriate. Folders are never overwritten. An encrypted destination
still requires an unused name.

### Drive actions

- Open the folder menu and tap **Drive details…** to check available space,
  write access and the format when the system reports it. The app checks
  free space before local transfers and flags incompatible FAT names and
  files of 4 GiB or larger on known FAT volumes. If the system cannot mount
  a drive, check its format, cable and power supply in Files or Android Storage.
- On Android, **Remember this folder** saves the relative path and drive
  identifier. On iPhone or iPad, **Save folder shortcut** saves a subfolder
  path under **External → Folder shortcuts…**. These shortcuts may ask you to
  select the original folder again. **Forget a folder…** removes a shortcut.
- Drag onto a folder to move an item within a location. Drop on **Copy to…**
  at the bottom to choose a drive or device folder. With a connection
  unlocked, **Upload to…** sends a selection directly from a drive.
- Choose **Compare or back up…** on a folder. Select a parent folder and
  tap **Compare here**. The app compares the folder of the same name and
  lists new and changed items. Copy only new items or include changed files.
  Extra destination files stay in place. Compare again after a cancellation.
- Use the existing archive commands to create and extract archives on a
  writable drive. To open an existing Notes Library, browse to its marked
  folder and choose **Open as Notes Library**. Its attachment setting applies.
- Keep the picker open during a file transfer. Cancel stops remaining work.
  **Transfers → File transfers…** lists recent ordinary operations for this
  window and lets you revisit unfinished items. Private transfers stay in
  their own workflow.
- Use **Eject in Android Storage…** and follow Android’s instructions.
  On iPhone and iPad, **Disconnect folder…** releases this app’s access.
  Wait for writes in all apps to finish before unplugging.

Reopen a file from the connected folder. For a permanent favourite, copy it
to the device first. Finish transfers and save edits before ejecting a drive. If the drive
disconnects, reconnect it, reopen the location and inspect both folders
before retrying. An interrupted transfer may leave temporary data on the drive.

## Search and act on a file

Tap the magnifying glass and type a filename or part of it. Local and
LocalCrypt search covers subfolders. Cloud and computer-share search filters
the folder you are viewing. Separate words may appear in any order. Put
a phrase in quotes to match it in order. Tap **×** to clear the filter.

To search before opening a folder, use Search in the **On My Phone**,
**On My Tablet** or **Rclone Copies** list. **Checking…** marks results
the app is still verifying. Tapping one checks that file immediately.
Private names stay out of the saved local index.

When you close a file, the folder scrolls so that file is near the middle of
the list or tiles, as far as the folder allows. It is not left selected.

Use **List** or **Tiles** to change the view. Tap a tile to open it, or
tap it in **Select items** mode to change the selection. Previews from
unlocked LocalCrypt are released when the browser is hidden or storage locks.

In List, tap **…** beside an item. In Tiles, press and hold the tile to
show eligible actions such as **Details**,
**Rename** or **Move**. **Details** opens a panel over the current folder.
Keep the app open during a long move. Switching
apps or locking the device interrupts the operation, so inspect the
destination before retrying. See [moving a file you are
using](../documents/workflows.md#move-or-rename-a-file-you-are-using) if
the file is open in an editor.

Use the open folder’s **…** button beside its view controls to create a
**New folder…** or enter **Select items**. An individual item's menu
offers **Copy to…**, **Move…** and **Duplicate** where supported.

To drag a file or folder, press and hold, then move your finger before
the item menu opens. Drop it on a folder in the same writable location.
Hover over a folder to open it during the drag. If a destination already
has an item with that name, both items stay in place.

Tap the **Transfers** icon next to **Server** in Workspaces to see live
progress, completed transfers and interrupted downloads.

## Notes Library

Folders marked as a Notes Library, and vaults (see
[the compatibility page](../../features/notes_library/obsidian_compat.md)), are
listed under **Documents → Libraries**; open one there. Search filenames and note text in local
or unlocked encrypted libraries. Use **Names only** to skip text search.
See [Notes Library on mobile](../../features/notes_library/user_mobile/user_mobile.md)
for supported files, editing and size limits.

## Keeping your place during delayed opens

If you switch to another document while a private file opens, the newly
opened file appears under **Documents** and your current view stays in place.

## Workspaces and Local / LocalCrypt sync

Tap **…** for workspace actions. **Pull…** updates an offline copy from
the online folder. **Push…** updates the online folder from the managed
copy. Either direction can replace files and remove destination files
that are missing from the source. Finish edits and review the proposed
changes in [remote transfers](../../features/rclone/user_mobile/workflows.md)
before starting the sync.

**Remove mapping (keep files)** detaches the association. **Delete local
folder…** permanently deletes the local folder after confirmation and keeps
the online copy.

## Local / LocalCrypt location

On Android, choose **Settings → Workspaces → File storage** to change
where collections live. Keep Logistics open if you choose to copy files
and switch. **Use these files** selects existing collection folders after
checking their paths. To verify file contents during a move, use the copy
and switch option. See [file storage](../settings/settings.md#file-storage)
for permissions, deleting an inactive copy and returning to an old location.

## Select several files

Choose **Select items** from the current folder’s **…** menu. Tap the circles
or the rows to select files and folders. The selection bar shows the count and
the available group actions, including **Copy to…**, **Move…**, **Archive** and **Delete…**.
Deleting asks for confirmation. Tap **×** in the leading corner to clear
selection and stay in the same folder.
