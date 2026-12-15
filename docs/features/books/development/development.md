# EPUB reader and metadata development

The EPUB reader turns a publication's spine into a sequence of readable
chapters and uses its navigation entries to find passages within them.
Desktop, Android and iOS share the EPUB parser. Their reader views lay out
the text and keep a reading location across page turns and changes in layout.
The Books & Comics switch also enables the
[comic reader](../../comics/development/development.md), which navigates image
pages. See the [desktop guide](../user/user.md) and
[mobile guide](../user_mobile/user_mobile.md) for reader controls.

## Follow a chapter turn

Open a sample EPUB with **Open in EPUB Reader** from the desktop File Browser and
pick a chapter in Contents. That selection and a turn across the end of a
chapter both reach `BooksPage._show_chapter()` in
`Python/features/reading/epub/reader/desktop/reader.py`. The method restores the previous
chapter index on a read error so that the visible text and saved location
still refer to the same chapter. The reader test injects a failed
chapter read through Contents and other navigation controls, then verifies
that a retry reaches the intended chapter.

```sh
python3 dev.py test desktop --exact-file Python/features/reading/tests/desktop/epub/test_books_reader.py
```

## Format, rendering and navigation

Under `Python/features/reading/`, `epub/` holds the format (package, locations, XHTML, metadata updates and rewrites), `reader/` the reading positions, themes, shortcuts and the desktop and mobile readers, `speech/` read-aloud, `metadata/` the desktop metadata editor and `library/` the shared Books and Comics index. `desktop/` keeps the window controller; `mobile/` keeps the library panel and native Android sources.

| Change | Owner and contract |
| --- | --- |
| Archive loading | `epub/package.py:EPUBBook` validates paths, manifest, spine, EPUB 2 NCX and EPUB 3 navigation. Limits are 512 MiB expanded, 20,000 entries and 32 MiB per resource. Requires supported XHTML chapters. |
| Chapter content | `epub/xhtml.py`, desktop `reader/desktop/content.py` and `reader/mobile/content.py` resolve entities offline and render inert XHTML with bounded local resources. Keep scripts and external access disabled. |
| Progress | Desktop `reader/desktop/text_view.py` and mobile `reader/mobile/pagination.py` preserve UTF-16 anchors through reflow. Desktop falls back to legacy proportions. Invalidate screen-page counts on reflow. See [reader state](../../../development/architecture/reader-state.md). |
| Mobile view | `reader/mobile/presentation.py:ChapterBridge` accepts its native blank bootstrap and rejects stale callbacks and external navigation. Boundary turns wait for position writes. Columns preserve the passage through delayed loads and geometry changes. Paired pages honor physical folds. Follow the [publication boundary](../../../development/architecture/mobile-runtime.md#reader-publication-boundary) and update `mobile_sources.json` for new imports. |
| Speech | `speech/desktop/read_aloud.py` and `speech/mobile/view.py` adapt commonUtils. `speech/mobile/markdown.py:MarkdownSpeech` reuses the same read-aloud panel for rendered Markdown in notes, help and managed text documents; it takes its button from `app.speech_presentation` and the shell stops it on navigation and privacy changes. Natural completion can advance with a fresh provider grant. Stop, failure and stale callbacks cannot advance. See [audio playback](../../../development/architecture/audio-playback.md). |

For format changes, run `python3 dev.py test desktop --exact-file Python/features/reading/tests/desktop/epub/test_books_epub.py` for EPUB 2/3 fixtures, resource limits and rewrite failures. Mobile load-policy checks use `Python/features/reading/tests/mobile/epub/test_epub_load_policy.py`. Native layout, folds and speech require platform checks.

Mobile EPUB reserves one top gutter inside the page. On iOS the page can use
the clear strip above the progress track. The controls keep their placement and
full native hit area, including where it extends over the text. The progress
caption uses one line when the full label fits at its existing size.
Short iOS landscape pages use narrower gaps between consecutive paragraphs
so another line can fit before the page break.

## Metadata publication

`metadata/desktop/actions.py` dispatches mixed EPUB and CBZ selections. `epub/mutations.py` validates the rewritten EPUB and preserves unknown fields and retained IDs. `epub/metadata.py` stages beside the resolved source and replaces atomically after validating its revision and the backup's digest and identity. On conflict reopen the current book. Failed cleanup preserves a replacement with a different identity. Signed books may need signing again.

## Find the mobile Books and Comics panel

**Documents → Libraries → Books** uses `mobile/libraries/book_discovery.py:discover_book_libraries`
to check ordinary local roots and their first two levels for `metadata.db`.
The scan runs off the UI thread and stops descending once a folder matches.
Rows open the shared file browser in the Documents destination. `test_document_search.py`
checks the depth limit, marker type and folder navigation.

`Python/mobile/reading/reader_sessions.py` and `mobile/reading/library_reader_controls.py` retain the separate
`features/reading/library/mobile/catalog_panel.py` for older library flows.
`library/index.py` indexes ordinary imports and excludes protected metadata.
`test_library_catalog.py` checks discovery and activation.

See [imported metadata publication](../../../development/architecture/document-storage.md#imported-metadata-publication)
for mobile EPUB and CBZ copies.

## Reader settings and reading positions

`config/config.ini` holds the reader defaults (theme, line spacing, reading
width, remembering positions). `config/settings.py` reads them with the shared
reading font (`defaults`) and returns the store each appearance control saves
to (`appearance_store`). Personal overrides keep the file name
`configuration/features/books/config.ini`. `reader/reading_state.py:ReadingState`
keeps each book's position and bookmarks in the user cache, one file per book.
