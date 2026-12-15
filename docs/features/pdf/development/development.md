# PDF reader development

The PDF feature adapts bounded document access and rendering to desktop and
mobile readers. Navigation, search and annotation-copy creation sit above that
read-only document boundary.

See the [desktop guide](../user/user.md) and [mobile guide](../user_mobile/user_mobile.md) for reader controls.

## Follow an internal page link

Click an internal link in a disposable PDF.
`Python/features/reading/pdf/reader/desktop/window.py:PDFWindow.offer_link_return` offers a short
return to the previous page; an explicit navigation clears it. The linked-PDF
fixtures exercise the real click path and return behavior:

```sh
python3 dev.py test desktop --exact-file Python/features/reading/tests/desktop/pdf/test_pdf_links.py
```

## Open or render a PDF

The PDF engine is shared document infrastructure in `services/documents/pdf/` (Notebooks, Notes Library and previews use it too). `services/documents/pdf/document.py:PDFDocument` bounds input to 32 MiB and 10,000 pages. Native backends use QtPdf, PDFKit or Android PdfRenderer with a 2048-pixel raster edge cap. Locked and unsupported PDFs fail during open. Android closes either the transferred renderer or the untransferred descriptor on failure. Private reader sessions clear pixels on suspension and release bytes on close or revocation. Update `mobile_sources.json` for new portable/mobile imports.

## One reader, several hosts

Desktop `reader/desktop/reader_view.py:PDFReaderView` is the reader: page field, Find, link undo, drag to scroll and the zoom bar. `PDFWindow` wraps it with full screen, annotation and the saved position; the Notes Library preview embeds it unchanged, so its controls row (page field and Find) is the row under the library's breadcrumbs ([editor control placement](../../../development/architecture/editor-controls.md)). On mobile, `reader/mobile/page_bar.py:PDFPageBar` is the page bar of both the standalone reader (beside **Pages & search**, no arrows: the page rail has them) and the library preview (with arrows). Desktop images likewise share `features/images/viewer/desktop/image_view.py:ImageView` between the image window and the library (fit to the page width there), and the mobile library shows still images on the image viewer's `ImageCanvas`.

## Continuous pages

Desktop `reader/desktop/continuous.py:ContinuousPDFView` and mobile `reader/mobile/continuous.py:PDFScroll` rasterize around the viewport. Mobile rejects stale work and evicts distant pixels. Observed scroll updates controls without seeking. Checkpoints support within-page offsets and older page-only records. Paged mobile layout is in `reader/mobile/canvas.py`. See [reader state](../../../development/architecture/reader-state.md).

```sh
python3 dev.py test desktop --exact-file Python/features/reading/tests/desktop/pdf/test_pdf_reader.py
python3 dev.py test mobile --exact-file Python/features/reading/tests/mobile/pdf/test_pdf_scroll.py
```

Use the managed `pdf_probe.py` for native raster and viewport acceptance.

## Paper appearance

`services/documents/paper_appearance.py` holds the System, Light or Dark choice shared by notebooks and PDFs: `dark_paper()`, the mobile preferences (`notebook_paper_appearance`, `pdf_paper_appearance`) and `watch()`/`notify()`, which send `paper_changed(kind, value)` to every open view. Desktop keeps each choice in a JSON file beside the preferences (`ui_toolkit/qt/documents/paper_appearance.py`).

Dark PDF paper is the notebook editor's PDF-background inversion (`invertPaper`, a white `difference` pass). `ContinuousPDFView.paintEvent` paints that pass over what QPdfView drew and pre-inverts the gutter colour so it looks unchanged; `PDFReaderView.paper_commands()` adds **View → Paper Appearance**. On mobile, `reader/mobile/scroll_script.py` inverts `.sheet` and the magnifier with a CSS filter; `PDFScroll` seeds the choice into the page and sends changes with `window.pdf.paper()`. `reader/mobile/paper.py` asks for the choice from **⋯ → Appearance…** (Notes Library reaches it through `NotesHost.choose_pdf_paper`). Mobile thumbnails draw dark pages with `reader/thumbnail.py:pdf_thumbnail`: pypdf copies the page between white paper and a white `Difference` fill, which the native renderer draws, as notebook thumbnails do; `mobile/files/browser_preview.py:dark_paper_thumbnails` resolves both choices for Files, Favourites and Recent. Board cards: see the [Notes Library guide](../../notes_library/development/development.md).

```sh
python3 dev.py test desktop --exact-file Python/tests/ui_toolkit/test_paper_appearance_choices.py
```

## Links, search and annotation

- `services/documents/pdf/links.py` normalizes crop and rotation for up to 2,000 links per page. `reader/contents.py` resolves bounded outline destinations to zero-based indices.
- `search/text_search.py` matches literal case-insensitive text after whitespace normalization. Image-only pages need an OCR layer. Limits are 256 query characters, 1,000 matches, 10,000 pages and 8 MiB extracted text. `search/controller.py` retains worker ownership through cancellation and rejects stale results. Check `test_pdf_search_controller.py`.
- `annotation/notebook_copies.py:duplicate_pdf()` revision-checks the source, embeds its bytes in a sibling RMDOC and publishes create-only with provider privacy intact. Check `test_pdf_annotation.py` for collisions and round trips. Use the managed `pdf-annotation` probe for native menu, ink and reopen.
