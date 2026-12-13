# Reader history and saved positions

Open **Settings → Saved data & caches** on desktop, or **Settings → Reset → Saved data & caches**
on mobile. To clear one location only, see [saved data and caches](saved-data.md).
Three separate actions apply across readers and sources, including credentials that
are currently locked or unloaded:

- **Clear all saved positions** resets saved reading/video locations. Documents,
  bookmarks and Recent are kept. Reopen an already-open reader before it saves new
  positions; closing it cannot put its erased old position back.
- **Clear all recent files** removes recent-file lists. Saved positions and files
  are kept. Old encrypted caches also contain private reopen references, so unloaded
  reopen references are removed as part of clearing those caches. Open documents
  and favourites stay available.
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
Enter the previous password. Matching saved
positions, bookmarks and Recent can then be encrypted under the updated password.
Reopen readers afterward to restore them. Wrong passwords or unmatched accounts
leave the old encrypted files intact; they are not silently replaced with empty
history. Without the previous password, use the separate clear actions to discard
unavailable history.

Older LocalCrypt video positions are migrated or retired when that source is next
unlocked. Clearing positions while it is locked prevents those old positions from
returning; cleanup of the old encrypted sidecar happens on next access. These
controls clear application history, not filesystem backups or external snapshots.

## Notes Library playlists

The same Settings pages include **Notes Library playlists**. **Delete a playlist…**
removes a chosen playlist and its saved playback position after confirmation.
Unlock protected storage to see its playlists. **Clear locked playlists…** removes
encrypted playlist records whose credentials are locked or unreadable, while
keeping currently readable playlists. Both actions keep source notes.
