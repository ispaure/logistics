# Saved data and caches

Logistics keeps some data so that locations open faster and readers resume
where you left off: a Neural view layout for each Notes Library, a file index for search and
folder sizes, reading positions, bookmarks, recent files and favourites. Deleting
any of it never changes your files.

## Locations

Saved data is sorted by location:

- **On this device**: **This device** holds reading history and lists for ordinary
  files on this computer, subfolders included, and each Notes Library folder has
  its own saved Neural view. On a phone or tablet this entry is called **On My Phone**
  (or **On My Tablet**) and covers the files under that Workspaces tab; each
  rclone copy kept on the device is its own entry, with its neural views.
- **LocalCrypt**: one entry per LocalCrypt connection.
- **Other locations**: remotes and other connections. A phone or tablet lists
  network shares on your computer under **Server** and other remotes under
  **Rclone Remotes**.

Neural views for LocalCrypt and other credential locations are encrypted with the same
credential ZIP password that protects their file index and reading history. They
are saved only while that password is available; a session without a saved
password keeps nothing on disk. Reading positions and bookmarks for those
locations are encrypted the same way.

You never need a password to delete a location's saved data, even while it is
locked.

## Review and delete

On desktop, open **Settings → Reset → Saved data & caches**:

- The list on the left shows each location: **This computer**, each synced
  share, and each connection. A file in a synced share belongs to that share
  whether you opened it from the share or from the file browser. Choose one to see what it keeps: saved neural views
  (named by their library folder), reading positions, bookmarks, recent files,
  favourites, its folders in the file index (**Entire disk**, **Home folder** or
  the folder's path from there) and, for LocalCrypt, its encrypted folder listings.
  Tick what to delete, a whole kind or single neural views and folders, and choose
  **Delete…**. Nothing starts ticked. Deleting one folder from the file index keeps
  the index of the folders around it. **Entire disk** and **Home folder** take
  hours to index again, so they are listed under **Kept file index** and only
  **Delete entire file index…** removes them.
- Folders that no longer exist are removed from the file index each time
  Logistics starts. A folder on a drive that is not connected, or reached
  through a link to one, is kept.
- **All locations**: **Delete all neural views…** removes every saved Neural view, and
  **Delete entire file index…** the whole index. It empties the index at once
  and gives its disk space back in seconds, showing a progress window if it
  takes a moment. Indexing in progress stops while it clears and starts again
  on the empty index afterwards.
- A session-only connection's recent files and favourites are encrypted with
  its session password, and counted under that connection like any other
  location's. Deleting them needs no password. They are kept in one encrypted
  list per credential file, so deleting them for one connection also deletes
  them for the other connections from the same credential file.
- **From earlier versions** appears, with **Settings → Workspaces → Show
  Legacy** on, while encrypted reading history, recent and favourites lists or LocalCrypt folder listings
  saved by an earlier version are not sorted yet. Logistics sorts ordinary reading history into This device when it
  starts; encrypted data is sorted when you next open those documents or browse
  that connection. Select the row to delete what is left.
- **Reading history for every location** clears all saved positions, all recent
  files or all favourites at once, migrates protected history after a password change. See [reader history and saved positions](reader-history.md).
- **Delete all saved data…** removes neural views, the file index, saved positions and
  recent files. Settings, bookmarks, favourites and credentials are kept. Notes Library
  playlists are saved in their libraries, not here.

On mobile, open **Settings → Reset → Saved data & caches** and tap a location to
open its page of switches and **Delete…**. Besides neural views, history and lists, a
location counts its **folder listings**: saved listings that let its folders open
and be searched without reading them again. On My Phone and rclone copies keep
plain listings; a LocalCrypt connection keeps its own, encrypted with its
password, so their names never reach the plain listings. Unlocking a connection sorts its data from earlier versions
to it straight away. The main page holds the actions for
every location: clearing saved positions and recent files, **Delete all neural views…**, data from earlier versions and **Delete all saved data…**. Session-only
connections' encrypted lists are counted and deleted with their own location.

Open readers of a location you clear stop saving their old position; reopen them
to start again.

## Where it is kept

Neural views and the per-location lists live in a **Location Data** folder inside
Logistics' own application folder. On a Mac that is
`~/Library/Application Support/Logistics/Location Data`. When you update from an
older version, existing neural views move there the first time Logistics starts.

## Faster Neural view

A Notes Library's Neural view opens from its saved copy straight away, then updates the
nodes that changed while it was closed.
