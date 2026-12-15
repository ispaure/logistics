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
| **Local → Rclone Copies** | Managed offline copies, including readable copies and encrypted LocalCrypt copies. |
| **Cloud → Rclone Remotes** | Online folders from loaded credential packages. |
| **Server → Computer** | [SMB or Mac shares](../../features/rclone/user_mobile/connections.md#smb-and-mac-shared-folders) added through **Add share…** and their offline copies. SMB remotes from credential ZIPs appear in Cloud. |
| **Server → reMarkable** | Browse tablet folders over SSH with the tablets saved in **Settings → Connections → reMarkable**, retrieve an individual notebook or send an `.rmdoc` into the open folder. Available with Notebooks on, even when rclone is off. See [tablet notebooks](../../features/notebooks/user_mobile/user_mobile.md#retrieve-and-send-tablet-notebooks). |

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
offers **Move…** and, where the storage supports it, **Duplicate**.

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

On Android, choose **Settings → Workspaces → File storage…** to change
where collections live. Keep Logistics open if you choose to copy files
and switch. **Use these files** selects existing collection folders after
checking their paths. To verify file contents during a move, use the copy
and switch option. See [file storage](../settings/settings.md#file-storage)
for permissions, deleting an inactive copy and returning to an old location.

## Select several files

Choose **Select items** from the current folder’s **…** menu. Tap the circles
or the rows to select files and folders. The selection bar shows the count and
the available group actions, including **Move…**, **Archive** and **Delete…**.
Deleting asks for confirmation. Tap **×** in the leading corner to clear
selection and stay in the same folder.
