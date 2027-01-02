# Develop the notebook editor

The notebook editor opens, creates and saves editable RMDOC archives on
desktop, Android and iOS. The drawing surface collects pen or pointer input.
The Python editor applies the resulting commands to notebook pages, and
storage publishes the archive while preserving supported native ink and
unmodified data. For controls, see the [desktop guide](../user/user.md) and
[mobile guide](../user_mobile/user_mobile.md).

Under `Python/features/notebooks/`, `ink/` holds the canvas (editor commands, native ink and image adapters with the vendored rmscene codec, brushes, templates, the offline web canvas and its `assets/`), `documents/` the RMDOC archive, storage, recovery and thumbnails, `remarkable/` the tablet transfers and browsers, and `creation/` the new-notebook controls. `desktop/` keeps the workspace page and menus; `mobile/` keeps the notebook panel and native Android and iOS sources.

## Follow a stroke from drawing to save

On desktop choose **Logistics → New / Open Document… → Notebook (.rmdoc) →
New**. In **First page template**, choose Blank, then **Create notebook**.
Draw a short Medium Fineliner stroke, save the disposable RMDOC and reopen it
with **Open…** in that chooser.

Start with `ink/assets/drawing.js` when tracing the canvas preview. For the saved
stroke, follow the action through `Editor.apply` to the native width and
thickness calculations in `ink/brushes.py` and the scene writer in `ink/native_ink.py`.
The [brush calibration walkthrough](brush-calibration.md) explains how to
change and compare those values. The portable tests check constant Fineliner
widths and verify that thickness is written once and survives reopening.

```sh
python3 dev.py test desktop --exact-file Python/features/notebooks/tests/desktop/test_brush_calibration.py
```

## Find the owner of a change

| Change | Owner under `Python/features/notebooks/` |
| --- | --- |
| Creation and controls | Desktop `creation/desktop/setup.py`, `desktop/workspace.py` (its WebEngine page in `desktop/canvas_page.py`, Save, Save As and Export in `desktop/document_saving.py`). Mobile `creation/mobile/setup.py`, `mobile/panel.py`, `ink/mobile/native_tools.py`. The panel's canvas WebView parts live in `mobile/canvas/`: `lifecycle.py` mounts and retires it, `command_dispatch.py` runs and acknowledges its queued actions, `presentation_sync.py` sends layout and preference changes and `script_waits.py` bounds JavaScript waits. The one **Images** button (`#capture`, made in `ink/assets/images.js`) follows the lasso on desktop, the phone toolbar and the native iOS strip (`images`); its floating tools hold cutouts, Paste, Add image and, on phones, the photo sources. Phone tool gaps shrink so eight tools (two presets) fit from 375 px; the Duo's narrow screen scrolls its row. |
| Mobile documents and app services | `documents/mobile/workspace.py` opens, presents, retargets, closes and deletes notebook documents in the shared workspace. It reaches the app only through `app.notebook_host` (`documents/mobile/host.py:NotebookHost`), which `Python/mobile/app/composition/notebooks.py` composes: document holds, history imports, location titles, native reader actions and screen protection. `documents/mobile/mutations.py:NotebookMutations` moves open notebooks with a file Move or Rename; the caller supplies its path matcher. `ink/mobile/pencil/input_window.py` creates the app's iOS windows from the compiled `ios/NotebookInputWindow.m` class for native pen input. Notes Library's embedded notebook editor lives in `features/notes_library/editors/mobile/notebook.py`. |
| Archive layout, commands and recovery | `documents/notebook.py`, `ink/commands.py:Editor.apply` (PDF backgrounds and links in `ink/pdf_backgrounds.py`, selection, erase and image order in `ink/selection_edits.py`), `documents/storage.py:NotebookDocument`, `documents/recovery.py:Repository`. Check `test_notebooks.py` and `test_notebook_protocol.py`. |
| Brush pressure, texture and color | `ink/brushes.py` and `ink/assets/drawing.js`. See [calibration](brush-calibration.md) and the [Canvas probe](brush-calibration.md#canvas-probe). Color swatches and brush previews use `displayedInkRgb` (`swatchColor` on desktop, `paletteColor` on mobile), so dark paper shows black ink as white there too; `notebookDarkPaper` and the mobile appearance refresh rebuild them. The `--header-only` mobile probe and the desktop canvas probe check a live switch. |
| Pen delivery and zoom | [Viewport and pen input](viewport-input.md). |
| New stroke points or lasso | [Saved stroke sampling](stroke-sampling.md) and [stroke selection](stroke-selection.md). |
| Tablet retrieval and qualification | [SSH transfers](ssh-transfers.md). |

## Format, templates and export

`documents/notebook.py` validates bounded ZIPs and one document root. It preserves opaque members, legacy page lists and modern `cPages` tombstones. `ink/native_ink.py` retains native v6 frame data and object order, including PDF text highlights. Unsupported scene objects and visible typed text require preservation-only. Standard geometry is 1404 × 1872 with native X centered at zero. Imported widths already encode dynamics.

The vendored **rmscene 0.8.0** codec is MIT-licensed, Copyright (c) 2023 Rick Lupton. Logistics carries a type namespace fix and measured Highlighter IDs 14–16. Its `packaging` dependency supports Briefcase. [Upstream](https://github.com/ricklupton/rmscene) · [Vendored license](../../../../Python/features/notebooks/ink/_vendor/rmscene/LICENSE.py?checkout)

`ink/templates.py` supplies the artwork and base paper geometry for new notebooks and stores custom layouts as document-level vector artwork. The Restaurant review preset includes the Dining Journal v6 PDFs for Pro and Move. Saving merges their original PDF text and vectors. Raster previews stay out of saved notebooks. The editor, page overview, file thumbnails and export read the saved artwork. Stock presets use native ruled references, and older stock pages without a fixed size retain adaptive framing. Paper size is saved separately from ink. Inserted pages inherit paper without ink. Updating a preset replaces its saved Pro and Move artwork under the same preset ID and participates in notebook Undo.

`remarkable/export.py` bakes supported custom artwork and hidden rules into vector PDF pages on Save, keeping scene bytes and storing the template mapping for Logistics. On reopen, Logistics uses the editable template mapping when the page redirects, PDF and template assets agree. Otherwise it opens the fixed PDF. Export Copy writes the same PDF representation as a separate file with fixed backgrounds. Save preserves imported content when conversion is unavailable. A round trip through reMarkable can discard Logistics-specific template assets. Check `test_remarkable_export.py`.

## Editing and recovery

The iOS Photos picker loads the selected image through PhotosUI and samples it with Image I/O. The Camera action uses the system camera. Both render into an opaque SDR image and reduce its dimensions if necessary to fit the PNG byte cap. The canvas checks the originating page and layer before inserting the PNG through the existing image placement and recovery path.

`ink/protocol.py` validates commands. Recovery retains an immutable base, content-addressed pages and a revisioned manifest. Mobile recovery publishes ordinary strokes as individually durable records, then folds them into the page snapshots at 32 strokes or the next full checkpoint. Reopen verifies and replays the current manifest's records in order. Undo remains per stroke. Private drafts stay in memory. Canceling the first Save keeps new drafts open. Discard of a recovered source-backed draft checks revision and resets to exact saved bytes. Failed discard retains the draft. An unverified checkpoint retains the in-memory edit and marks recovery unconfirmed. Save As can rescue an unavailable source. See [document storage](../../../development/architecture/document-storage.md) and `test_recovery_sharing.py`.

Fence pending canvas edits before save, page changes and close. Replacement canvases get fresh bridge identities. On desktop, library autosave and Ctrl+S can start a save outside the page's queue. `NotebookWorkspace.perform` holds the page's single in-flight command until that save finishes. It then runs and answers that command, and refreshes the saved status with `page_appended_script` rather than a full update. A full update here would mark the next queued command as answered. Boox uses vendor preview for eligible Ballpoint and Fineliner input with shared Canvas fallback. The preview can hold a burst of strokes while each stroke enters the ordered save queue at pen-up. After 120 ms idle, the app hands off the rendered page and rearms the SDK after frame submission. PDF-backed pages keep their ink separate from embedded PDF backgrounds. Create annotation copies without overwriting. Capture owns a separate image clipboard. `Editor.page_links` maps PDF targets through redirects and `ink/assets/links.js` routes finger taps and desktop modifier-clicks. See `test_notebook_images.py`, `test_pdf_annotation.py` and mobile `test_notebook_pdf_prewarm.py`.

On iOS, the canvas owner checks a visible first load if WebKit has not reported completion after eight seconds. A ready DOM completes setup. If the canvas has admitted no commands and has no pending input, the owner can replace a stalled WebView once using the current editor and the same storage policy. Closing or replacing the canvas cancels the check.

The iOS canvas sends commands through a WebKit script message handler so image payloads do not depend on WebKit navigation. Only the canvas's own main frame can submit a message. The same ordered bridge validates and acknowledges commands, and canvas retirement unregisters the handler.

## Current implementation and acceptance boundary

- Use host tests for creation, ink, export and recovery. For changes to the
  native save picker, check suffix insertion, Replace and Cancel with a
  synthetic export.
- Use [hardware acceptance](hardware-acceptance.md) for Boox or Apple Pencil
  delivery and reMarkable round trips. The tablet browser remains read-only.
  [Transfer qualification](ssh-transfers.md#evidence-and-exact-device-work-needed)
- Use [corpus validation](corpus-validation.md) for read-only format coverage,
  editor observations and width calibration.

## Configuration

`config/config.ini` holds the paper preview and reMarkable connection defaults. `config/settings.py` reads them (`paper_preview_enabled`, `remarkable_endpoint`) and keeps the USB defaults that the SSH transport and the desktop **reMarkable** settings panel start from. Personal overrides keep the file name `configuration/features/notebooks/config.ini`.
