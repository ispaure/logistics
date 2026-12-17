# Comics mobile workflows

**Settings → Features → Reading → Comic cover on outer display** uses the first comic page on iPhone Duo. See [outer display requirements and battery impact](books.md#book-cover-on-iphone-duo).

On Android, choose **Appearance → Volume buttons turn pages → Apply and return**. Volume down advances and volume up goes back. This off-by-default setting is separate from EPUB.

## Supported formats and page limits

iOS and Android read CBZ/ZIP with PNG, JPEG or static WebP pages. Each page is limited to 8 MiB, 8192 pixels per axis and 16 megapixels.

## Native mobile library

Browse configured Local or unlocked LocalCrypt libraries under **Documents → Libraries → Comics**. Local comics open from their source. The reader asks for the archive password when it needs one. See [opening individual files and password retries](library.md#browse-comics-and-import-individual-files).

In Workspaces, CBZ thumbnails in Local and unlocked LocalCrypt use `archive_password` from the nearest `remoteConfig.ini` with a `[LogisticsZIP]` section. The lookup starts in the comic's folder and goes up to the storage root. An empty or missing password in that section stops inheritance.

In Books and Comics library folders, tap **⋯** beside a list entry or touch and hold a tile to open the same file or folder menu as in Workspaces.

Tap the page for controls. Use **Comic pages** or the footer slider to jump to a page. Use the separate buttons above the image for neighboring comics. Manga reverses reading order. **Close comic** keeps the file. **Show in folder** reveals its location when available, and **… → Info** shows the current path.

Use **Appearance → Comic page layout** for Single, Automatic or Two pages. Automatic uses a spread in wide panes. Landscape and ComicInfo DoublePage pages display alone. **Split wide pages in portrait** shows wide art as two overlapping halves, in reading order, with source-page numbers and a **1/2** or **2/2** badge. Use **Fit comic page** to resume swipes after panning. See [comic gestures](gestures.md) for the magnifier and boundary swipes.

For a LocalCrypt comic, an unlocked password-protected credential ZIP allows
Logistics to save the current page and bookmarks across restarts. Reading
progress follows the unchanged comic if its LocalCrypt file is replaced with
another copy of the same content.

To inspect retained imports, open **Settings → Reset → Cached documents**. **Delete unneeded cached copies…** removes verified duplicate copies and their reading records after confirmation. Changed copies, drafts and originals are kept.

### Edit comic metadata

You can edit one comic or many at once:

- **One comic**: use **Edit metadata…** in the reader. In an ordinary imported
  reader, saves go to the imported copy and leave the original file alone.
  Standalone encrypted imports can be read but have no metadata editor.
- **A folder**: in Workspaces, open a folder in local storage or an unlocked
  LocalCrypt connection and choose **… → Edit comic metadata…**. Comics in its
  subfolders are included, up to 200 comics.
- **Selected comics and folders**: choose **… → Select items**, tick comics or
  folders, then **Metadata…**.

The editor groups fields like Settings: **Title & series**, **Credits**,
**Publication**, **Story**, **Genre & rating** and **Notes**. Each category shows
how many fields you changed. When you edit several comics, **Mixed** marks
different values. Tap a category to open its fields and **Back** to return to
the list. On a wide window, the list stays beside the fields. Back from the
category list returns to the reader or collection and asks before discarding edits.

- A **Mixed** field keeps each comic's own value until you change it. Tap **×**
  on a mixed field or empty a value you entered to clear it in every comic.
- An asterisk marks a changed field. Tap **↶** to restore its original values.
- Names, tags, characters and similar fields are lists. Type a value and tap
  **Add**, or tap a suggestion. Suggestions come from your comics library and
  from the comics you are editing. Adding to a mixed list replaces it in every
  comic.
- **Language**, **Manga**, **Black and white** and **Age rating** are menus.
  **Not set** leaves the field empty. **Format** suggests the usual formats as you
  type.

Tap **Review changes** to see the before and after values and where they will
be written. On a wide screen, use the sidebar to switch between categories with
edits. If you edited one category, it fills the review. On a narrow screen,
the edited categories appear in a single list.

For a batch, the title shows how many comics you are editing. The review shows
each edited field once and marks fields that started with different values.
You can undo individual changes or use Back to keep editing. The checkmark
saves the edits across all categories and applies them to the selected comics.
Saving keeps page images, other files in the archive and any inner archive
password. If a save fails, your edits stay in the editor.

For a LocalCrypt comic or folder, enter the configured inner password for
protected archives when asked. Saves update the encrypted files on the device;
push separately to update the remote. Closing, backgrounding or locking clears
the edits and suggestions of a LocalCrypt editor. Comics already saved stay
saved. See [encrypted archive saves](../../rclone/user_mobile/localcrypt.md#edit-encrypted-archive-metadata).

### iOS edge-to-edge reading

Tap the fullscreen page to restore controls. An active Duo fold keeps the divider clear between paired pages or places the picture above a horizontal fold. **Reduce Transparency** disables the artwork behind side controls.

### Android fullscreen reading

Tap the page to restore controls. Swipe from an edge to reveal the system
bars temporarily.

## Reading on a TV

Use AirPlay Screen Mirroring on iOS or Android system casting. A dedicated output shows only the picture when the system supplies a presentation display. While sharing, comic readers temporarily use paired portrait pages and complete wide pages. Disconnect to restore the saved layout. Active session-only credentials or retained protected views blank output even for an ordinary comic. Close protected views and clear session-only credentials to release the gate.

## Returning after sleep

When Android releases memory, the visible comic reloads at its current page. A private session requires unlocking first. If loading fails, controls return so you can navigate or close.
