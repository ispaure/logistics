# Books and comics on mobile

## Browse a Calibre library

Copy the Calibre library folder, including `metadata.db`, to ordinary local
storage. Logistics looks for the database at each storage root and up to two
folder levels below it, including readable Rclone Copies. Open **Documents →
Libraries** and tap a library under **Books**. Browse the author
and title folders and tap an EPUB to open it in the reader. Tap the
**Books** shortcut under **Your libraries** on Home to rescan after adding a library.

## Browse comics and import individual files

Open **Documents → Libraries** and tap a configured Local or unlocked LocalCrypt folder under **Comics**. In its root `remoteConfig.ini`, set `[LogisticsComics]` and `libraries = Comics,Mangas` on separate lines to list those immediate child folders. Existing ComicRack and YACReaderLibrary configurations are also detected. Reopen the list from **Home → Your libraries → Comics** after changing configuration or pulling files.

For an individual EPUB or CBZ/ZIP, open the file from [Workspaces](../../../user_mobile/folder_hub/folder_hub.md). If it is in another app, [share a copy to Logistics](../../../user_mobile/documents/workflows.md#receive-files-from-another-app) and open the copy. Reopen it through **Documents → Recent**. **Show in folder** reveals an available original. **Show cached copy in folder** reveals a retained private copy when the original is unavailable.

For an AES or ZipCrypto comic import, enter the ZIP password and tap **Unlock comic**. A wrong password clears the field for retry. Cancel keeps the encrypted import. Closing clears the active password and decoded pages, so opening asks again. Entry names remain visible. Folder readers can use configured archive passwords.

EPUB imports permit up to 5,000 entries, 256 MiB for archive and expanded total, and 8 MiB per member. Chapters and rendered HTML are limited to 2 MiB. DRM, encrypted EPUBs and fixed-layout SVG books are unsupported. CBZ/ZIP imports have the 5,000-entry cap and separate [comic page limits](../../comics/user_mobile/reading.md#supported-formats-and-page-limits). See [comic gestures](../../comics/user_mobile/gestures.md).

### Reader navigation and imported metadata

Swipe or use arrows to turn pages. Use EPUB's chapter list and **Bookmark** or **Unbookmark** to navigate by passage. Comics offer **Comic pages…**, a slider and separate neighboring-comic buttons when available. Appearance controls follow the format.

**Edit metadata…** writes to ordinary imported copies and leaves their sources intact. See [EPUB reading](reading.md#native-mobile-reading) and [editing comic metadata](../../comics/user_mobile/reading.md#edit-comic-metadata).
