# PDF Reader

Open a PDF from a local, remote or unlocked LocalCrypt browser. Scroll with the mouse wheel, use the previous and next page icons, or type a page number in the box between them ("3 of 12") and press Enter or click elsewhere. Hold Ctrl or Command while scrolling to zoom. The bar at the bottom right zooms out and in, shows the zoom level, and offers **Fit page**, **Fit width** and **Reset**. In Notes Library, the page icons and **Find in PDF** sit in a row under the breadcrumbs. **F11** toggles fullscreen.

To annotate, choose **⋯ → Duplicate as .rmdoc to annotate**. This requires a writable folder and creates a sibling notebook for PDFs up to 1,000 pages within archive limits. Existing files are preserved. Open the copy in [Notebooks](../../notebooks/user/user.md).

PDFs are read-only and limited to 32 MiB. Decrypted bytes stay in memory until close or credential revocation. Encrypted PDFs require decryption elsewhere before opening.

## Paper appearance

**View → Paper Appearance** chooses **Follow System** (the default), **Light** or **Dark** paper for every PDF, in the PDF window and in Notes Library. Follow System matches the app's light or dark appearance. Dark inverts the page on screen, as notebooks show a PDF behind their ink: white paper turns black and black text turns white. Colors and pictures are inverted too. The file is unchanged. PDF cards on boards use the same choice; see [Notes Library](../../notes_library/user/user.md).

## Search

Use **Find in PDF** or **Ctrl+F** (**⌘F** on macOS). Search matches literal text without case and requires a text layer. **Next match** and **Previous match** wrap. The limits are 256 characters per query, 1,000 results and 8 MiB of extracted text.

## Page-turn motion

Page turns slide within the reading area.

## Reading position and platform differences

Provider-backed locations can restore page and scroll position. Credential-backed positions are encrypted and passwordless private positions stay in memory. See [reader state and history clearing](../../../development/architecture/reader-state.md) and the [mobile guide](../user_mobile/user_mobile.md).

## Internal page links

Follow an internal link, then use **Undo page jump** within three seconds to return.
