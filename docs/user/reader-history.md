# Reader history and saved positions

Open **Settings → Reset → Cache & history**. On desktop, expand **All locations**.
To clear one location only, see [cache and history](saved-data.md).
The following actions apply across readers and sources, including locked
or unloaded credentials.

- **Clear all saved positions** resets saved reading/video locations. Documents,
  bookmarks and Recent are kept. Reopen an already-open reader before it saves new
  positions; closing it cannot put its erased old position back.
- **Clear all recent files** removes recent-file lists. Saved positions and files
  are kept. Old encrypted caches also contain private reopen references, so unloaded
  reopen references are removed as part of clearing those caches. Open documents
  and favourites stay available. On desktop, refreshing Workspaces or updating
  a tab title leaves Recent clear. Reopening a file adds it again.
- **Clear all favourites** removes every favourite, including those of locked
  session-only connections. Files, recent files and saved positions are kept.

On mobile, **Clear** beside **Recent** removes recent links, including encrypted
history for unlocked packages. It keeps open documents and saved files.

Session-only remotes, whether crypt or ordinary, and session-only LocalCrypt save
private positions and bookmarks under the owning credential ZIP password. Titles
and paths in session-only Recent use that password too. Passwordless sessions keep
reader state only in memory.

After changing a credential ZIP password, unlock the updated ZIP and choose
**Migrate protected reader history…** (under **Settings → Workspaces** on mobile).
Enter the previous password. Matching saved positions, bookmarks, favourites
and Recent can then be encrypted under the updated password. When two mobile
history lists are combined, the newest 20 distinct recent entries are kept.
Logistics rebuilds
cached folder listings as you browse when the previous ones cannot be opened.
Reopen readers afterward to restore them. Wrong passwords or unmatched accounts
leave the old encrypted files intact; they are not silently replaced with empty
history. Without the previous password, use the separate clear actions to discard
unavailable history.

Older LocalCrypt video positions are migrated or retired when that source is next
unlocked. Clearing positions while it is locked prevents those old positions from
returning; cleanup of the old encrypted sidecar happens on next access. These
controls clear application history, not filesystem backups or external snapshots.

## Notes Library playlists

Playlists are not reading history: each is saved inside its library, in the
library's `.noteslibrary/playlists` folder, so it moves, syncs and is encrypted
with the library. Delete a playlist from **Playlist actions** in its library. See
[Notes Library playlists](../features/notes_library/user/user.md#playlists).
