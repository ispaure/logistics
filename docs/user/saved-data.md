# Cache and history

Logistics keeps two kinds of data for each location. Its **cache** makes things
open faster: a Neural view layout for each Notes Library, a file index for search
and folder sizes, folder listings and, on a phone or tablet, the libraries found
on the Documents page. Your **reading history** lets readers resume where you
left off: reading positions, bookmarks, recent files and favourites.

Deleting a cache entry only means Logistics looks again the next time. It never
deletes or changes your files or your libraries.

## Locations

Cache and history are sorted by location:

- **On this device**: **This device** holds reading history and listings for
  ordinary files on this computer, subfolders included. Each Notes Library folder
  has its own cached Neural view. On a phone or tablet this entry is called **On
  My Phone** (or **On My Tablet**) and covers the files under that Workspaces tab.
  Each rclone copy kept on the device is its own entry, with its neural views.
- **LocalCrypt**: one entry per LocalCrypt connection.
- **Other locations**: remotes and other connections. A phone or tablet lists
  network shares on your computer under **Server** and other remotes under
  **Rclone Remotes**.

The cache and reading history of LocalCrypt and other credential locations are
encrypted with the same credential ZIP password that protects their file index.
They are kept only while that password is available. A session without a saved
password keeps nothing on disk.

You never need a password to delete a location's entries, even while it is
locked.

## Review and delete

On desktop, open **Settings → Reset → Cache & history**:

- The list on the left shows each location: **This computer**, each synced
  share, and each connection. A file in a synced share belongs to that share
  whether you opened it from the share or from the file browser.
- Choose a location to see what it keeps:
  - its **Neural view cache**, named by library folder;
  - reading positions, bookmarks, recent files and favourites;
  - its folders in the file index (**Entire disk**, **Home folder** or the
    folder's path from there);
  - for LocalCrypt, its encrypted folder listing cache.
- Tick the data you want to remove and check the location named on the
  **Delete from…** button before confirming. You can select a whole kind or
  individual neural views and folders. Nothing starts ticked.
- If the list updates while you are choosing, deletion pauses during the
  recount. Checks for the same indexed folder stay selected. If a check clears,
  review the updated location and tick the entries you still want to remove.
- Deleting one folder from the file index keeps the index of the folders around
  it. **Entire disk** and **Home folder** take hours to index again, so they are
  listed under **Kept file index** and only **Delete entire file index…** removes
  them.
- Folders that no longer exist are removed from the file index each time
  Logistics starts. A folder on a drive that is not connected, or reached through
  a link to one, is kept.
- Expand **All locations** for actions that affect every location.
  - **Delete neural view cache…** removes every cached Neural view.
  - **Delete entire file index…** removes the whole index. It empties the index at
    once and gives its disk space back in seconds, showing a progress window if
    it takes a moment. Indexing in progress stops while it clears and starts
    again on the empty index afterwards.
- A session-only connection's recent files and favourites are encrypted with its
  session password, and counted under that connection like any other location's.
  Deleting them needs no password. They are kept in one encrypted list per
  credential file, so deleting them for one connection also deletes them for the
  other connections from the same credential file.
- **From earlier versions** appears, with **Show Legacy** on in
  **Workspaces & menus** on desktop or **Workspaces** on mobile, while encrypted reading history, lists or LocalCrypt folder listings saved
  by an earlier version are not sorted yet. Logistics sorts ordinary reading
  history into This device when it starts. Encrypted data is sorted when you next
  open those documents or browse that connection. Select the row to delete what
  is left.
- Under **All locations**, you can also clear all saved positions, all recent
  files or all favourites separately. Use **Protected history** to migrate
  reading history after a password change. See [reader history and saved positions](reader-history.md).
- **Delete all cache and history…** removes the whole cache (neural views and the
  file index), saved positions and recent files. Your files, libraries, settings,
  bookmarks, favourites and credentials are kept. Notes Library playlists are
  saved in their libraries, not here.

On mobile, open **Settings → Reset → Cache & history** and tap a location to open
its page of switches and **Delete…**. Besides neural views and reading history, a
location counts:

- its **Folder listing cache**: listings that let its folders open and be searched
  without reading them again. On My Phone and rclone copies keep plain listings.
  A LocalCrypt connection keeps its own, encrypted with its password, so their
  names never reach the plain listings.
- its **Library cache**: the Notes, Books and Comics libraries the Documents page
  found there, so they show at once next time. One switch covers all three kinds.

Unlocking a connection sorts its data from earlier versions to it straight away.
The main page holds the actions for every location:

- clearing saved positions, recent files and favourites;
- **Delete neural view cache…** and **Delete library cache…**;
- data from earlier versions;
- **Delete all cache and history…**.

Session-only connections' encrypted lists are counted and deleted with their own
location.

Open readers of a location you clear stop saving their old position. Reopen them
to start again.

## Where it is kept

Neural views, the library cache and the per-location lists live in a **Location
Data** folder inside Logistics' own application folder. On a Mac that is
`~/Library/Application Support/Logistics/Location Data`. When you update from an
older version, existing neural views move there the first time Logistics starts.

## Faster Neural view

A Notes Library's Neural view opens from its cached copy straight away, then
updates the nodes that changed while it was closed.
