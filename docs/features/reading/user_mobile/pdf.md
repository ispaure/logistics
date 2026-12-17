# Mobile PDF Reader

Open a PDF from a local, remote or unlocked LocalCrypt folder. Tap the fullscreen page for controls. Scroll, use the page arrows, or type a page in the page box beside **Pages & search** ("3 of 12", with the number keypad); the reader goes there once you stop typing. In Notes Library, the same page box sits in its own row under the breadcrumbs, between previous and next page icons. The zoom pill (−, level, +, **Fit**) floats at the bottom centre and fades after three seconds of inactivity. Tap the page or pinch to bring it back. On iOS, drag and release the side slider to jump. Pinch to zoom.

To add ink, choose **⋯ → Duplicate as .rmdoc to annotate**. This creates a same-named notebook beside the PDF in a writable folder, up to 1,000 pages within notebook limits. Existing files are preserved.

Opening requires a readable, unprotected PDF up to 32 MiB and 10,000 pages. Bytes and page images stay in memory until close or credential revocation. Reopening can restore position and zoom. Credential-backed checkpoints are encrypted, and passwordless private checkpoints stay in memory. See [reader state and history clearing](../../../development/architecture/reader-state.md).

In fullscreen, hold the page for about 400 ms and drag to move the magnifier. While holding, tap **+** or **−** with another finger to change zoom by 25 percentage points. Zoom ranges from 150% to 300%, shared with comics under **Settings → Features → PDF Reader** or **Books & Comics → Comic & PDF magnifier zoom**.

## Paper appearance

Choose **⋯ → Appearance…** (also in Notes Library's **⋯** menu for an open PDF) to pick **Follow system** (the default), **Light** or **Dark** paper for every PDF. It also applies to PDFs in Notes Library, PDF cards on boards and PDF thumbnails in Files, Favourites and Recent. Follow system matches the app's light or dark appearance. Dark inverts the page on screen, as notebooks show a PDF behind their ink, and the magnifier shows the same. Colors and pictures are inverted too. The file is unchanged.

## Document contents

Use **Pages & search → Document contents** for embedded bookmarks. Tap the title to jump or the chevron to expand.

## Search

Use **Pages & search → Find in PDF**. Search requires a text layer and matches literal text without case. **Next match** and **Previous match** wrap. Limits are 256 query characters, 1,000 results and 8 MiB of extracted text.

## Background beside side controls

On iOS, **Reduce Transparency** disables the decorative page background beneath side controls.

## Page-turn motion

**High Contrast / E Ink** or system reduced motion disables the page-turn slide.

## External display

Connect a display or use system screen sharing for picture-only output. Protected-session gates and app inactivity blank the dedicated output.

## Internal page links

Tap a link with a finger. **Undo page jump** is available for three seconds.
