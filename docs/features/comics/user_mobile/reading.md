# Comics mobile workflows

**Settings → Features → Books & Comics → Comic cover on outer display** uses the first comic page on iPhone Duo. See [outer display requirements and battery impact](../../books/user_mobile/reading.md#book-cover-on-iphone-duo).

On Android, choose **Appearance → Volume buttons turn pages → Apply and return**. Volume down advances and volume up goes back. This off-by-default setting is separate from EPUB.

## Supported formats and page limits

iOS and Android read CBZ/ZIP with PNG, JPEG or static WebP pages. Each page is limited to 8 MiB, 8192 pixels per axis and 16 megapixels.

## Native mobile library

Browse configured Local or unlocked LocalCrypt libraries under **Documents → Libraries → Comics**. Local comics open from their source. The reader asks for the archive password when it needs one. See [opening individual files and password retries](../../books/user_mobile/library.md#browse-comics-and-import-individual-files).

In Workspaces, CBZ thumbnails in Local and unlocked LocalCrypt use `archive_password` from the nearest `remoteConfig.ini` with a `[LogisticsZIP]` section. The lookup starts in the comic's folder and goes up to the storage root. An empty or missing password in that section stops inheritance.

In Books and Comics library folders, tap **⋯** beside a list entry or touch and hold a tile to open the same file or folder menu as in Workspaces.

Tap the page for controls. Use **Comic pages…** or the footer slider to jump to a page. Use the separate buttons above the image for neighboring comics. Manga reverses reading order. **Close comic** keeps the file. **Show in folder** reveals its location when available, and **… → Info…** shows the current path.

Use **Appearance → Comic page layout** for Single, Automatic or Two pages. Automatic uses a spread in wide panes. Landscape and ComicInfo DoublePage pages display alone. **Split wide pages in portrait** shows wide art as two overlapping halves, in reading order, with source-page numbers and a **1/2** or **2/2** badge. Use **Fit comic page** to resume swipes after panning. See [comic gestures](gestures.md) for the magnifier and boundary swipes.

For a LocalCrypt comic, an unlocked password-protected credential ZIP allows
Logistics to save the current page and bookmarks across restarts. Reading
progress follows the unchanged comic if its LocalCrypt file is replaced with
another copy of the same content.

To inspect retained imports, open **Settings → Reset → Cached documents**. **Clear redundant copies…** removes verified duplicate copies and their reading records after confirmation. Changed copies, drafts and originals are kept.

### Edit comic metadata

Use **Edit metadata…** in an ordinary imported reader. Successful saves preserve page images and the external import source. Standalone encrypted imports support reading and have no metadata writer.

In an unlocked LocalCrypt comic, use **Edit metadata… → Save encrypted metadata**. See [encrypted archive saves](../../rclone/user_mobile/localcrypt.md#edit-encrypted-archive-metadata).

Unlocked LocalCrypt needs the configured inner password for protected archives. Saves update ciphertext locally. Push separately to update the remote. Closing, backgrounding or locking clears draft fields and suggestions. Already published edits remain saved.

### iOS edge-to-edge reading

Tap the fullscreen page to restore controls. An active Duo fold keeps the divider clear between paired pages or places the picture above a horizontal fold. **Reduce Transparency** disables the artwork behind side controls.

### Android fullscreen reading

Tap the page to restore controls. Swipe from an edge to reveal the system
bars temporarily.

## Reading on a TV

Use AirPlay Screen Mirroring on iOS or Android system casting. A dedicated output shows only the picture when the system supplies a presentation display. While sharing, comic readers temporarily use paired portrait pages and complete wide pages. Disconnect to restore the saved layout. Active session-only credentials or retained protected views blank output even for an ordinary comic. Close protected views and clear session-only credentials to release the gate.

## Returning after sleep

When Android releases memory, the visible comic reloads at its current page. A private session requires unlocking first. If loading fails, controls return so you can navigate or close.
