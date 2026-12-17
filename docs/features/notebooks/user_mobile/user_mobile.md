# reMarkable notebooks on Android and iOS

From **Home**, choose **New document → Remarkable Document (.rmdoc)** and enter a name. Tap **First page template** to open the picker, preview the pattern at Paper Pro or Paper Pro Move size, and tap **Use template**. Choose a Local or unlocked LocalCrypt folder and tap **Create here**. Open an existing notebook from Files. To annotate a PDF, choose **⋯ → Duplicate as .rmdoc to annotate** in a writable folder. The notebook opens beside the source with its same base name. Existing files are preserved.

**Save** updates the file. **Save As** saves and switches to a new location. **Export .rmdoc** writes a separate copy. Close offers Save, Quit without saving or Cancel when dirty. **Quit without saving** also discards the recovery draft. If discard fails, the editor stays open. Ordinary notebooks recover completed edits when reopened after an unexpected close. If the original changed or vanished, save the recovered draft to a new location. LocalCrypt drafts stay in memory until saved. Save before locking. Saving or exporting to ordinary storage asks before writing a decrypted copy.

In **Documents → Recent**, the notebook row shows its filename and a thumbnail when available. **Unsaved** means opening that row resumes the draft, the same badge other documents use.

The top navigation bar shows the filename and storage location between the document controls. It shows as many of **Pages Overview**, **Page template and layers**, **View and input** and **Export .rmdoc** as fit beside the filename: one on an upright phone, more on wider screens, and all of them on the iPhone Duo's side rail. **Notebook actions** (⋯) lists the rest. The drawing strip sits below, centred. On iPhone Duo with the document controls on the side, open landscape puts the filename to the left of the drawing tools. Closed front portrait puts it above them.

- Tap a brush slot to select it, then tap again for **Writing tools**. Choose brush, color and width. Brushes that respond to pressure offer an **Intensity** slider for fixed-pressure input, including stylus input on iPhone Duo. Pencil starts at 80% and Mechanical Pencil at 95%. Each notebook remembers the intensity per brush. Boox uses the pen’s pressure throughout the stroke. Tap **+** to add a preset, up to three slots. Hold a preset for **Delete preset**.
- Use a stylus or turn on **Notebook actions → View and input → Draw with finger**. On compatible devices, choose **Constant stylus pressure (this open document)** for pens without pressure sensitivity. The choice resets on reopen. **Finishing pen input; try again** means wait and retry Save.
- Double-tapping an Apple Pencil, or squeezing an Apple Pencil Pro (iPad and iPhone Duo), does what **Settings › Apple Pencil** chooses: switch to the eraser and back to the tool you had (pen or lasso), switch to the previous tool, or open **Writing tools**. Nothing changes in the middle of a stroke or in a read-only notebook.
- With finger drawing disabled, swipe horizontally to change pages and use two fingers to pan. Swipe beyond the last page for **+ Page**. The button clears after three seconds or when you write or tap elsewhere. Pinch to zoom 10%–400% and show the controls at the bottom. They fade after three seconds of inactivity. Use **Fit page** to see the whole page or **Fill screen** to cover the drawing area and pan to the rest. **Reset** restores automatic framing. Pen contact takes priority over finger gestures. Physical pressure and palm behavior depend on hardware.
- With a keyboard, use **Command** on iPad or **Ctrl** on Android: **S** saves, **Shift-S** saves a copy, **Z** undoes, **Shift-Z** or **Y** redoes, and **+**, **-** or **0** zoom (0 fits the page). Hold Command or Ctrl and scroll, or pinch on a trackpad, to zoom.
- Tap **Lasso** to pick it, and tap it again for **Select and move** or **Cut out image**. **Select and move** lassoes fully enclosed visible ink and images. Drag the selection, a corner or the rotation handle. You can paste the same copied or cut selection repeatedly. **Images** has its own reusable image clipboard.
- **Notebook actions → Pages Overview** opens thumbnails, **Go to page** and add, duplicate, delete, reorder and copy actions. Open or import the receiving notebook first. After copying, open its draft and save to update its file. In **Layers**, hold a grip and drag to reorder. Tap the red minus and confirm to delete a layer and its contents. **Undo** restores it. Each page keeps at least one layer. **Hide tools** maximizes the canvas. Use **Show tools** to restore them.

**Notebook actions → Delete document…** requests confirmation before removing the source and recovery draft. Reopen an externally changed source before deletion. See [desktop compatibility limits](../user/user.md#current-compatibility-limits) and [brush settings](../user/user.md#paper-pro-and-move-brush-settings). Physical Boox, iPad Pencil and reMarkable behavior remain under validation.

## Retrieve and send tablet notebooks

### Set up your tablets

Open **Settings → Connections → Tablets & passwords**. The tablet address defaults to `10.11.99.1` and the SSH port to `22`, which match a tablet connected by USB. For Wi-Fi, enter the address the tablet shows, then tap **Save address and port**. **↶** appears beside an address or port you saved, even one equal to the USB value, and restores the USB value.

Tap **Add tablet…**, enter a name and the tablet’s root password. The password is on the tablet under **Settings → Help → Copyrights and licenses** (**General → About** on newer tablets). With the tablet connected, tap **Verify & save**. Compare the displayed SHA256 fingerprint with a trusted copy before choosing **Trust**. Logistics checks the password and saves both. **Save without verifying** stores the password for later; verify it while the tablet is connected before Workspaces can use it.

Save one entry for each tablet you use. Each password is tied to the identity of the tablet you verified, so a password is only sent to its own tablet. Open a saved tablet to change its name or password, verify it again or **Remove this tablet**. Leave the password blank to keep the saved one. Changing the password requires verifying again.

Saved settings stay on this device in an encrypted file. Its key is held by the iOS Keychain or the Android Keystore and is not backed up. **Advanced & troubleshooting → Test connection** uses the saved address and port, reaches the tablet and shows its fingerprint and the matching saved tablet without sending a password. **Forget all saved tablets** deletes the address, port and every saved password.

### Browse the tablet

Open **Workspaces → Server → reMarkable**. The tab needs only **Notebooks** turned on under **Settings → Features**; rclone can stay off, in which case **Server** shows only the tablet. Logistics connects automatically with the saved settings: it reads the tablet’s SSH fingerprint and tries the passwords saved for that tablet. No address, port or password is requested there. **Reconnect** refreshes the list. If the tablet cannot be reached, is not verified or rejects its saved password, the message explains why. Tap **Open reMarkable settings** to fix the address, port or passwords. A changed key stops login until you verify the tablet again. **Disconnect** ends the session. Leaving the app also ends the session.

Open folders under **My files**. Tap a notebook or choose **⋯ → Retrieve…**, select a writable device folder or unlocked LocalCrypt folder, then tap **Retrieve here**. Ordinary storage asks for confirmation. **Transfers** reports the result after the saved copy has been read back and checked. If the filename already exists, choose a new name and retry. Notebooks up to 128 MiB (the same limit as desktop sends) can be retrieved. The tablet browser supports individual copies. Folder transfer, Move and Trash are unavailable.

### Send a notebook to the tablet

1. Close any open notebook on the tablet and keep it awake.
2. Choose how to send it.
   - In **Workspaces → Server → reMarkable**, open the destination folder, tap **Send notebook here…** and choose an `.rmdoc` with the system file picker (files on the device and in apps such as iCloud Drive or Google Drive).
   - For an on-device `.rmdoc`, choose **⋯ → Move… → reMarkable**. Browse **My files** and its subfolders, then tap **Move here**. The picker connects using your saved settings. If the tablet can't be reached, a message explains why: tap **Retry** to check again, or **Cancel** to return to the previous location. On Mac, choose **OK** to retry. LocalCrypt notebooks are decrypted in memory and require an unlocked connection.
3. Logistics checks the notebook the same way the desktop does: unsupported page objects, missing templates and encrypted PDFs stop the send before anything reaches the tablet. Notebooks up to 128 MiB can be sent, the same limit as desktop.
4. Confirm the title and folder. If an item in the folder already has that name, the button reads **Keep both** and the copy is added beside it.

The tablet receives a notebook with a new ID. To show it, the tablet’s interface closes and reopens for a few seconds. **Move** removes the local file after Logistics verifies the tablet copy. **Send notebook here…** keeps the local file.

If the tablet’s interface restarted less than two minutes ago, the send is refused; wait, then send again. Any refusal sends nothing. If the connection drops mid-send, the button becomes **Check Send Status**: it checks the original copy without sending again and allows a new send only once that copy is found or confirmed absent. An unresolved send is remembered until the app closes.

Sending changes files on the tablet, unlike retrieval. Try it first with a notebook you also keep elsewhere.

## Page templates

Open **Change Template…** from **Notebook actions → Layers** or **Pages Overview**. On wider screens, choose a template from the list on the left and review it on the right. Narrow screens use a dropdown above the preview. Choose the size and background visibility, then tap **Apply** to change the current page and preserve handwriting. **Cancel** leaves the page as it was. If imported artwork is unavailable, the picker shows its name and preserves the original until you apply a replacement. Added pages inherit the current settings. PDF-backed pages keep their PDF background and can be duplicated within that notebook.

Choose **Paper view** in Layers for framing across the open notebook. Automatic framing fits the saved Pro or Move format for pages sized in the template picker. Other pages adapt to screen size and posture, with Move framing on narrow portrait phones. Reset keeps a manual choice and reopening restores automatic framing. See [page templates and paper sizes](../user/user.md#page-templates-and-paper-sizes).

When a saved preset differs from the current design, tap **Update to latest layout** to update that preset on the indicated pages. This keeps page sizes, visibility and handwriting in place and supports Undo.

**Save / Save As** retains editable template settings and embeds supported custom layouts as vector PDF backgrounds with separate native ink. Reopening in Logistics uses the saved layout even if the template for new notebooks has changed. You can import the saved file directly on reMarkable, where the layout appears as a PDF background. An older Logistics notebook gets the PDF on its next save. **Export .rmdoc** makes a separate file with a fixed background. Unsupported imported artwork or ink is preserved on Save and can prevent a portable export.

A file re-exported by reMarkable may lose the editable template data. Logistics can still open its PDF background and retained handwriting.

## Eraser types and sizes

Tap **Erase** again for settings. Choose **Erase parts of strokes** or **Erase whole strokes**, then Small, Medium or Large. Tap outside or begin erasing to close. Hidden layers are protected. Undo/Redo applies. Eraser type is remembered per notebook.

## Saving from Notes Library

Writable persistent notebooks save when leaving. A failed save keeps the draft open, and session-only storage prompts when dirty. Use **Note actions → Save and Close** or **Save a copy…** for a separate copy.

## Paper Pro preview

Use **Aa → View and input → Notebook colors** or **Settings → Features → Notebooks → Muted Paper Pro colors** for Muted or Vivid. The device preference changes display colors. Exports keep native colors.

Use **Aa → View and input → Paper appearance** to choose Follow system (the default), Light or Dark for every notebook. The setting also applies to thumbnails in Files, Favourites, Recent and Pages Overview, and to notebook cards on boards. Dark inverts the page background, swaps displayed black and white ink, and dims highlighter fills to keep white writing legible. Ink color swatches, the brush button, brush presets and the stroke sample follow the paper, so Black shows as white on dark paper and still writes black. Other colored ink and pasted images retain their own colors. Saves, exports and cutouts use the original colors.

## Image cutouts and protected PDFs

Choose **Lasso → Cut out image** to open the image tools; the lasso remembers this choice until you pick **Select and move**. Lasso visible content, open the receiving notebook and tap where you want the cutout. **Paste** is also available in the image tools, and **Clear clipboard** removes the reusable cutout. Use **New cutout** to start over an image. Tap an image to move, resize, rotate, copy, cut, delete or **Arrange** it. Captures are capped at four megapixels and about 3 MiB.

On a PDF page with selectable text, choose the highlighter and enable **Snap to text** in **Writing tools**. Drag across the text to highlight it. The notebook remembers this setting and your working brush. On Android, Snap to Text requires the system PDF text-selection API.

Tap **Images** (the picture button after **Lasso**) for **From Photos** and **Take photo**; tap outside the popup to close it. **Take photo** appears when a camera is available. Images is not a tool: after a picture is added, **Cut out image** is selected so you can move it. The photo goes on the active layer as a standard-dynamic-range PNG, with a long edge up to 1,600 pixels and a size up to 1.25 MiB. A picture taken here is stored in the notebook when you save.

Use **Unlock PDF** for an encrypted embedded PDF. Retry a wrong password in the same form. Save and Export keep the encrypted PDF and the password stays in session memory.

## Internal page links

Tap an internal PDF link with a finger. Pen input draws. **Undo page jump** is available for three seconds.
