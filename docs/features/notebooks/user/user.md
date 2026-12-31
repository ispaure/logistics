# reMarkable notebooks on desktop

Choose **Notebook (.rmdoc)** in **New / Open Document**. Use **New** to name a draft and choose the first template and paper size. The preview shows the selected pattern at Paper Pro or Paper Pro Move proportions. Use **Open** or activate an existing `.rmdoc` in File Browser. First Save asks for a location. Closing a modified draft offers Save, Discard or Cancel.

### Retrieve a notebook from a reMarkable tablet

1. Close the notebook on the tablet and let edits and sync finish. Connect USB and keep the tablet awake.
2. Open **Workspaces → Server → reMarkable** (or **Debug → Notebooks → Retrieve RMDOC from reMarkable Tablet…**). The address and port start from **Settings → Connections → reMarkable** (by default `10.11.99.1` and `22`, for a tablet connected by USB); the username is `root`. Enter a host or IP without a URL scheme, then click **Connect**.
3. Browse to the notebook, click **Retrieve…** and choose a `.rmdoc` filename. The destination is replaced only after successful verification and confirmation. An interrupted transfer preserves an existing destination.

OpenSSH and working SSH access are required. macOS can prompt for the password and host verification. Other desktops can use keys or a configured password prompt. Paper Pro needs Developer Mode already enabled. Enabling it factory-resets the tablet. [reMarkable Developer Mode](https://developer.remarkable.com/documentation/developer-mode)

Retrieval reads native ink, images and embedded PDF from the tablet without editing the device. A retrieved archive can exceed editor limits.

### Download folders and notebooks together

1. In the connected desktop tablet browser, select a folder or select multiple folders and notebooks with Shift or the platform selection modifier. Expand folders in the list to select across levels. Selecting a folder includes its whole subtree, including empty folders. A notebook selected inside an included folder is downloaded once.
2. Click **Download selected…** and choose a local folder. Review the notebook count and relative paths. Each notebook gets a separate `.rmdoc` file. The preview marks names adjusted for filename safety, duplicate names or local conflicts. **Keep both** creates a numbered sibling when a file or folder already exists. **Skip conflicting files and folders** skips each conflicting item and any notebooks beneath it. A download can include up to 1,024 entries and 64 path components per entry.
3. Click **Download**. The browser shows overall progress and the current notebook. After cancellation or a connection drop, open **Download results** to see completed and unfinished paths. Keep the browser open, reconnect if needed, and choose **Retry unfinished** to continue using the original paths. Verified files and existing local contents are preserved.

### Copy or move notebooks to the tablet

1. Save and close open notebooks on the tablet. In your file browser, select one or more local `.rmdoc` files. Use **Copy** to keep them or **Cut** to move them if your file browser supports it.
2. In **Workspaces → Server → reMarkable**, connect and open **My files** or a destination folder. Choose **Paste** or press the usual paste shortcut with the tablet list focused.
3. Review each repeated title. The dialog identifies the source file and the matching tablet item or other selected file. **Keep both** adds a separate notebook with a new ID. **Skip** leaves that file in place. **Cancel** stops the whole transfer before anything is sent. Confirm the remaining selection and folder. A move removes originals only after Logistics has checked all the copies on the tablet.

Select up to 1,024 notebooks, each at most 128 MiB. A folder, unrelated file or unsupported notebook stops the whole selection. The tablet interface restarts once per group. Allow three minutes after any interface restart before pasting again. If interrupted, use **Check Send Status** in the same app session to find the copies without resending. Check both locations before retrying.

### Preview a folder upload

In the connected browser, open the tablet destination, choose **Upload folder…** and select a local folder. The preview shows the selected folder, its empty and nested folders, and the tablet title read from each supported `.rmdoc`. It lists unrelated files, links and invalid notebooks with the reason each will be skipped. The preview accepts up to 1,024 local entries, 64 path components per entry and 256 MiB of notebook archives within the single-file size limit.

When names collide, select a choice to see the resulting tree and counts.

- **Merge folders** reuses an existing folder when its name identifies one folder in that parent. A colliding notebook is skipped. An ambiguous or conflicting folder is skipped with its descendants.
- **Keep both** gives the incoming item an available numbered name. The preview shows that name beside the local file or folder.
- **Skip** omits colliding items, including a colliding folder’s subtree.

The **Upload** confirmation stays disabled pending physical qualification of folder creation and batch transfers. You can inspect the preview and close it without changing the local tree or the tablet.

### Editing and storage

- Choose a brush with **1–9** or the toolbar. **B** draws, **E** opens eraser settings and **V** selects. Choose the active layer or use the adjacent menu to add or hide layers.
- **Select and Move** lassos fully enclosed strokes and pictures on visible layers. Drag inside the box to move, drag a corner to scale or use the round rotation handle. Use **Copy**, **Cut** or **Delete**. You can paste the same selection repeatedly at its original page position.
- **Pages Overview** shows thumbnails and loads more on demand. **Add Page** inserts after the current page and inherits its template. **Page** also duplicates, deletes, reorders and copies pages. When copying to a file-backed notebook, open the receiving draft and save it to update the file. Keep at least one page.
- **Fit page** is the default. Choose **Fit width**, pinch, or use **Ctrl/⌘ +**, **Ctrl/⌘ −** and **Ctrl/⌘ 0**. Ctrl/Command while scrolling zooms around the pointer. Manual zoom spans 10%–400%. **View** controls Grayscale Preview, Draw with Finger and toolbar visibility.
- **File → Save** (**Ctrl/⌘+S**) or **Save As…** (**Ctrl/⌘+Shift+S**) uses Local or unlocked LocalCrypt. **Export Copy…** writes a separate copy. Undo/Redo keeps up to 50 edits in the current session.

Use **Open .rmdoc…** or select its entry in Notebooks to resume retained edits. **Import copy…** creates a separate editable draft. If the source changed or is unavailable, use **Save As** to save the recovered draft to a new location. Private drafts stay in memory until saved. LocalCrypt verifies ciphertext before publication and asks before writing a decrypted export. Cloud notebook editing is unavailable.

## Paper Pro and Move brush settings

Pens, pencils and paintbrush offer nine opaque colors. Highlighter uses tints and one **Fixed** width. Shader uses pressure and builds translucent color with overlapping strokes. Other brushes use **Thin**, **Medium** or **Thick**. Tilt a supported stylus with Pencil for broader shading. Fineliner and Mechanical Pencil keep an even width. Other writing tools respond to pressure, and Calligraphy responds to direction. Per-brush colors follow saved notebook positions.

For a mouse or other fixed-pressure input, use **Intensity** to adjust each pressure-sensitive brush. Pencil starts at 80%, Mechanical Pencil at 95%, and other adjustable brushes at 50%. The notebook remembers each brush’s value. Supported pen tablets use the pressure reported by the stylus.

Editor rendering approximates tablet brushes. **Grayscale Preview** affects display. Exports keep native geometry and colors.

On a PDF page with selectable text, turn on **Snap to text** beside the highlighter colors and drag across the text. The notebook remembers this setting and your working brush. **View → Paper Appearance** chooses **Follow System** (the default), **Light** or **Dark** paper for every notebook, and open notebook windows and board cards follow at once. Dark paper adjusts the paper and ink colors on screen only; the saved notebook is unchanged. The color swatches show ink as dark paper draws it, so Black shows as white and still writes black. PDFs have their own choice in the [PDF Reader](../../reading/user/pdf.md#paper-appearance).

## Current compatibility limits

Supported ordinary v6 ink is editable in legacy and modern `cPages` notebooks. Unsupported objects or invalid scenes are preserved and the affected page may disable ink editing and cross-notebook copying. EPUB-backed archives are unsupported.

Use **⋯ → Duplicate as .rmdoc to annotate** in a PDF Reader to create an editable sibling with the PDF as its background. A writable folder is required and an existing notebook is preserved. PDF-backed pages can be duplicated or reordered within their notebook.

The compressed and expanded RMDOC limits are 2 GiB each in the desktop File Editor and Notes Library, and 512 MiB each on iOS and Android. All allow up to 65,536 entries. Storage providers can impose additional limits. See the [development guide](../development/development.md).

iOS and Android can stream local, unencrypted PDF-backed RMDOC files over 256 MiB, up to 512 MiB compressed and expanded when other archive members total at most 64 MiB expanded. The app removes the cached PDF when you close the notebook. Use **Save** to update the open file. Streamed notebooks keep unsaved edits in the open session.

## Page templates and paper sizes

Use **Page → Page Template…** or **Layers & template → Change Template…** to preview a background at either paper size. **Show template** controls background visibility. Click **Apply** to update the current page and preserve handwriting, or **Cancel** to keep the current settings. If imported artwork is unavailable, the picker shows its name until you apply a replacement. Template changes support Undo and inserted pages inherit the settings. PDF backgrounds are fixed.

**Paper view** selects display framing for all pages in the open notebook. Move centers the smaller writing area and expands for existing outlying ink. Pro shows the margins. Reopen to restore automatic framing, which fits the saved Pro or Move format for pages sized in the template picker.

When the saved preset differs from the current design, **Update to latest layout** replaces that preset across the notebook. The picker shows how many pages will change. This keeps page sizes, visibility and handwriting in place and supports Undo.

**Save / Save As** keeps editable template settings and embeds supported custom layouts as vector PDF backgrounds with separate native ink. Reopening in Logistics uses the saved template even if the layout for new notebooks has changed. You can import the saved file directly on reMarkable, where the layout appears as a PDF background. An older Logistics notebook gets the PDF on its next save. **Export Copy…** makes a separate file with a fixed background. Unsupported imported artwork or ink is preserved on Save and can prevent a portable export. Existing PDF-backed files keep their PDF.

A file re-exported by reMarkable may lose the editable template data. Logistics can still open its PDF background and retained handwriting.

## Eraser types and sizes

Press **Erase** and choose **Erase parts of strokes** or **Erase whole strokes**. Select Small, Medium or Large. Close settings with **Done** or Escape and keep erasing. Both respect hidden layers and support Undo.

## Saving from Notes Library

Navigating away from a writable persistent notebook saves it. A failed save keeps the draft open. Session-only storage prompts before leaving a dirty notebook.

## Paper Pro preview

**Settings → Features → Notebooks → Notebook preview** sets muted or vivid display colors. Reopen to apply it. Exported colors retain their original values.

## Image cutouts and protected PDFs

Click **Images** (the picture button after **Select and Move**) to open the image tools, and click it again to go back to drawing. Lasso visible ink, images and background, then open the receiving notebook and click where you want the cutout. **Paste** is also available in the image tools, and **Clear clipboard** removes the reusable cutout. **Add image** accepts PNG/JPEG. **New cutout** starts a new lasso over an existing image. Select an image to move, scale, rotate, copy, cut, delete or **Arrange** it within its layer. Captures are capped at four megapixels and about 3 MiB.

Use **Unlock PDF** for an encrypted embedded PDF. Password and decrypted preview stay in memory, and Save/Export keep the embedded PDF encrypted. Reopen and unlock again to view it.

## Internal page links

In PDF-backed notebooks, **Command-click** on macOS or **Ctrl-click** on Windows/Linux follows a link. **Undo page jump** is available for three seconds.
