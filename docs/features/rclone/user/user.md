# Connect and transfer remote folders

Use **Workspaces → Cloud → Rclone Remotes** to browse online folders. Use
**Local → Rclone Copies** to open downloaded folders. Copies can be readable
Local files or encrypted LocalCrypt files. **Locked** and **Unlocked** describe
whether the matching credentials are available.

To connect directly to a Mac, PC or NAS, use **Workspaces → Server →
Add server…**. See [Browse an SMB server](../../../user/files-and-documents.md#browse-an-smb-server)
for sign-in, reconnecting and local copies.

## Set up credentials

1. Open **Settings → Accounts & connections → Cloud credentials** or choose **+ rclone** in
   Workspaces. Choose **Import credential ZIP…** and select your package.
   Import keeps the original. If a different package already uses the same
   name, rename the incoming ZIP.
2. Enter its password and choose **Unlock…**. Choose an access mode.
3. Return to **Workspaces → Cloud** or **Server**, and choose the credential
   and remote. Unlocking only loads credentials. Opening the remote is the
   first network check.

**Session-Only** unlocks the package in memory. The ZIP location and remote
names can be remembered for the next unlock. **Persistent credential storage**
writes a reusable rclone configuration, such as ~/.config/rclone/Personal.conf.
That file contains credentials outside the ZIP's password protection.
Detached [FUSE mounts](../../fuse/user/user.md) require saved configurations.

Credential ZIPs can be up to 1 MiB. Each TXT entry must be encrypted with the
package password and start with the remote's rclone section header. A crypt
remote also needs its backing remote. **Refresh list** finds packages added
outside the app. Make a cloud-hosted ZIP available offline before importing it
without a network connection.

## Replace a ZIP in place

Unlock the original ZIP once so Logistics can associate existing saved history
with its remote names. Then replace the file at the registered path and unlock
it again. Added remotes appear in Workspaces. Keep the same names for existing
remotes, and keep the original ZIP until you verify the update. If you changed
the ZIP password, unlock with the new password and enter the previous one when
Logistics offers to restore protected history.

## Remove a loaded config

Open **Manage credentials…** for the selected package. **Forget Credentials**
removes its saved and session access and remembered remotes while keeping the
ZIP and local files. **Lock All Session Credentials** retires session access.
**Clear All Saved Configs** also affects saved configurations outside Logistics
in the configured rclone directory. Use it only to clear that whole directory's
rclone configs.

## Change a loaded credential ZIP password

In **Settings → Accounts & connections → Cloud credentials**, select the loaded package and choose
**Change ZIP password…**. Resolve unsaved private edits, enter the new password
twice and supply the current password when requested. Logistics verifies the
new ZIP before replacing the old one and migrates matching protected history.
If history cannot migrate, its original encrypted records are kept and the
status tells you it still needs the previous password.

## Browse remote files directly

Choose **File Browser → File → Open Remote…**, or select the remote in
Workspaces. Search filters the current folder. Previews are read-only and stay
in memory. Text, Markdown and INI have a 1 MiB limit. PNG, JPEG and WebP have a
16 MiB limit. EPUB and CBZ/ZIP use bounded reads. Use an offline copy for an
unsupported format or a file above the limit.

A comic's ZIP password is separate from the remote password. Logistics checks
the nearest remoteConfig.ini with a LogisticsZIP section up to the remote root.
An empty section stops inheritance. Enter the archive password when prompted.

For an ordinary local copy, right-click a file or folder and choose **Download
locally…**. Select the destination folder and a new item name. An encrypted
remote asks you to confirm that the new copy will be readable after locking.

### Upload by dropping

Drag local files or folders from another File Browser tab, Finder, Explorer or
Dolphin onto a remote tab, its tab label or one of its folders. Uploads copy:
the dropped originals stay where they are. An encrypted remote stores the
upload encrypted. LocalCrypt items cannot be dropped on a remote; use **Push**.

If an item with the same name already exists, Logistics asks once for the
whole drop:

- **Replace** makes the remote item match the dropped one. A file is
  overwritten only once its upload completes. A folder is synced, not merged:
  anything only in the old folder is removed, but only after every file
  uploaded successfully. If an upload fails, the old files are kept. A file
  and a folder with the same name cannot replace each other.
- **Skip Existing** uploads only the items without a clash.
- **Cancel** changes nothing.
Use **Pull** for a managed copy. Opening a preview alone saves no local copy.

For a selected file of 8 MiB or more, Logistics keeps verified progress when
the source supports it. After a stop or relaunch, unlock the same account, open
its remote browser, then choose **File → Interrupted downloads → Resume** for
the original destination. The byte count includes the saved prefix. **Discard…**
removes the partial copy and its queue entry. If the source or partial changed,
inspect the destination before discarding. When the provider cannot verify
ranges, **Download from byte zero** starts a full copy only when you choose it.

If authorization fails, renew the underlying account, replace the ZIP and
reopen the remote. Include the backing remote for a crypt connection.

SMB downloads use the staged full-copy transfer. If the download stops, start
it again from the file or folder in the server browser.

## Transfer files

From a selected workspace, choose **Pull** to download or **Push…** to upload.
Check the source, destination and listed changes. For a new session-only crypt
pull, **Encrypted Copy** keeps encrypted filenames and bytes on disk.
**Regular Local copy** produces readable files that remain accessible after
credentials lock. An existing copy keeps its saved location and storage type.

Follow progress and the final outcome in **Workspace actions**. A transfer can
retry after a recoverable error. **Cancel** stops further work and leaves changes
already written. Closing Logistics cancels integrated transfers and waits for
them to stop.

In an integrated Pull or selected download, open the transfer details. **Play**
appears under **Copying now** for a fast-start MP4 once Logistics can read its
opening metadata from verified bytes. **Finished copying** lists files as each
copy completes. Search by filename or relative folder, including entries on
later pages. An episode can be ready while its containing folder is still being
prepared. Closing the player leaves the copy running.

Seeking ahead uses the original source when Logistics can verify its revision.
Otherwise the player shows **Waiting for download** until the bytes arrive.
After publication the same player reads the local file and keeps its position,
tracks and play or pause state. Return to the transfer window to open another
episode. Encrypted workspace mirrors keep their existing LocalCrypt open flow.

When a transfer runs for at least 30 seconds and you are away from its progress
view, Logistics announces completion or a problem. In the app, **Details** opens
the transfer. When Logistics is in the background, the system tray can show a
generic message. If system notifications are unavailable or disabled, check
the unread marker on **Workspace actions**. Short jobs, previews and cancelled jobs
use the existing progress display. System notifications omit filenames, paths,
connection names and error output.

Readable copies default to `~/Server/Local/<folder>`. See
[LocalCrypt on desktop](localcrypt.md) for encrypted copies and
[mounted remote folders](../../fuse/user/user.md) for live FUSE access.

## Choose the sync scope

**Sync makes the destination match the selected source.** It can replace
existing files and delete destination files missing from the source.
Check the folder and direction in the review. A changed review requires fresh
confirmation. Use **Proceed without full review…** only when you accept the
risk of unseen replacements and deletions.

Manage exclusions and bandwidth before reviewing. A Push exclusion keeps
matching destination files. Start another review if you change the scope or
options. Empty source folders are retained where the destination supports
directories. The sync does not create a backup.

## Choose a rclone download version

Use the platform configuration in **Settings → Features → rclone** to choose the required
version. Before a command that needs a missing or mismatched executable,
Logistics offers a verified download for the configured platform. Cancelling
that download stops the command. See [rclone download versions](download-versions.md)
for the platform settings.

## More help

See [Using Logistics](../../../user/user.md) for navigation,
[Configuration](../../../user/configuration.md) for storage locations,
or [Rclone on mobile](../user_mobile/user_mobile.md) for Android and iOS.
