# Remote transfers on mobile

## Pull and push managed folders

Open **Workspaces** and choose the folder's **•••** menu.

- Use **Pull…** on an online folder to create or refresh its offline copy.
- Use **Push…** on a managed copy to update its online folder.

Both use rclone Sync. The operation can replace files and delete destination
items that are missing from the source. Finish edits and check the direction,
destination and preview before starting. Changes made before a stop or failure
can remain. Review the result before retrying.

Files copied with another tool can appear as replacements when timestamps
differ. A readable Pull to an Android FAT or exFAT card allows a one-second
timestamp difference when sizes match. If a transfer runs out of space,
free space and review another Pull.

Open **Workspaces → Transfers** and tap the active card to see progress,
source and destination. Totals can grow as comparison finds more work.
For a resumable download, **Verified on disk** indicates checked bytes and
a verified folder becomes visible after publication. Use **Stop transfer**
to cancel. **Continue browsing** leaves the transfer running. Online
locations using the same connection may wait until it ends.

Enable **Settings → Workspaces → Background transfer notifications** for
generic system notifications. Android and iOS may suspend or stop the app
during a transfer. Use **Transfers** to check its outcome and resume an
interrupted download when offered. Unlock the connection to see protected
details.

### Choose storage on the first pull

For a new copy from a session-only crypt remote, the **Use an encrypted copy
(recommended)?** prompt offers **Use encrypted copy** to keep encrypted names
and contents in LocalCrypt or **Use decrypted copy** to choose a readable Local
copy. Either choice opens transfer review. **Cancel** or dismiss the prompt to
return without starting a review.

Both kinds of copy persist on disk after the transfer. New copies from saved
credentials or non-crypt remotes use Local. Later pulls keep the existing
copy's location and storage type.
If several mappings match, choose the intended copy before reviewing the
transfer. See [unlock and use a LocalCrypt copy](localcrypt.md).

### Review file changes

Check the totals for additions, replacements, deletions and empty folders.
Filter by change type, search or page through the paths. Choose **Start push**
or **Start pull** and confirm. A changed comparison needs another
confirmation. **Skip preview and start** begins sync without waiting for the
comparison to finish. Storage access and filesystem link checks still apply.
The transfer can replace or delete more files than the preview lists. Back
cancels review before sync starts.

## Upload from a connected drive

Unlock a connection and open [External storage](../../../user_mobile/folder_hub/folder_hub.md#use-a-connected-drive).
Choose **Upload to…** on a file or folder, or select several items and tap
the copy button, then **Upload to…**. Choose the remote and browse to a
folder. **Upload here** asks for confirmation. The app reads directly from
the drive and copies only the selection. An existing destination name stops
the upload. Keep the drive connected until Transfers reports completion.
If interrupted, check for files already uploaded before trying again.

## Download a file or folder

Use **••• → Download locally…** on a remote file or folder. Choose **On My
Phone / On My Tablet**, a writable [external location](../../../user_mobile/folder_hub/folder_hub.md#use-a-connected-drive),
an available local copy or an unlocked LocalCrypt location. Use the drive
with a plus sign beside the storage selector to connect a folder during
selection. Choose the destination folder and an unused name, then **Download
here**. Confirm when choosing a decrypted destination. The action downloads
only that selection and creates no recurring mapping. LocalCrypt writes
encrypted names and bytes. Use transfer details to follow or cancel the
download. The destination listing updates after the item is saved. You can
keep browsing the folder without reopening it.

### Play a video during a transfer

Open **Transfer progress** during a readable workspace Pull or selected download.
Tap **Play** on an eligible fast-start MP4 under **Copying now**. Under **Finished
copying**, search by filename or relative folder to find an earlier episode,
including matches beyond the visible page. A finished episode in a selected
folder can open before the rest of that folder has finished copying.

A seek beyond the downloaded bytes uses the original connection when it can
verify the same source version. Otherwise the player shows **Waiting for
download**. A later seek can return to an available part of the video. Closing
the player leaves the transfer running. Once the file is published, the open
player can seek offline with its current tracks and playback state.

A supported resumable single-file download into LocalCrypt can play while its
credential session is unlocked. Staging and final storage stay encrypted.
Encrypted workspace mirrors and full-copy encrypted destinations use their
usual LocalCrypt browser after the transfer.

## Transfer history and interrupted downloads

Open **Workspaces → Transfers**. The panel shows the current transfer,
up to 60 recent completed transfers recorded by the app, and interrupted
downloads with a verified checkpoint. A stopped download can appear here after you relaunch.
Choose **Resume** to check the saved bytes and fetch any remainder, or
**Discard** to remove that job and its verified partial data. If the app
can no longer verify the destination folder, you can remove the saved entry
from Transfers and leave the partial data in place. The destination listing
refreshes when the verified item is published.

Unlock the original connection to see its interrupted downloads. Completed
transfers from a password-protected session-only connection also stay hidden
while it is locked. **Clear history…** clears the visible completed history
without deleting completed files or interrupted downloads.

Single-file recovery applies to files of at least 8 MiB when the source can
provide verifiable byte ranges. Files of 100 GB or larger use the same range
mechanism and require room for the remaining bytes. A changed source or partial
needs inspection before recovery.

A selected folder can also resume to ordinary on-device storage when all its
files support verified ranges. Up to ten files can copy in parallel. If a
download stops, Logistics keeps the verified progress of each file in staging.
To copy one file at a time and keep resume available, turn off **Parallel folder
downloads** in **Settings → Connections → rclone**. The setting applies when you start or
resume a download. The complete folder becomes visible after verification. A leftover
`.download-…` staging folder from a one-shot download has no resume checkpoint.

A crypt source can resume into ordinary storage or into its own LocalCrypt
destination. A destination that needs a fresh encryption stream, or a server
without a usable content version, offers **Download from byte zero?** before
starting the full copy.

## Restore access to a managed copy

Forgetting a package preserves its downloaded files. A replacement ZIP can
have a different name or password. Reopening LocalCrypt requires matching
crypt settings. Push and Pull also require the original destination account.
See [credential packages](connections.md#locked-credentials-and-workspaces).
