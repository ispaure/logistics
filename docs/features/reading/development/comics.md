# Comic reader and archive development

The comic reader opens image pages from an archive and tracks the reader's
place by member name and page index. The desktop archive tools also compress
pages, edit ComicInfo and convert CBR files. These operations build and
validate a replacement archive before publishing it.

Under `Python/features/reading/`, `archive/` holds the CBZ type, compression, sanitization, verified archive replacement, conversion and encryption; `metadata/` ComicInfo, comic documents, selections, batch edits and library suggestions; `reader/` page access, spreads, reading positions, shortcuts and the desktop and mobile readers; `collection/` portable collection search; and `library_tools/` ComicRack and YACReader support. `desktop/` keeps the browser extension, library controls and workflow dialogs; `mobile/` keeps collection batches and native sources.

Reading requires Images; comics share its switch with EPUB books and PDFs. For
reader controls see the [desktop guide](../user/comics.md) or
[mobile guide](../user_mobile/user_mobile.md).

## Check a compression decision

On desktop, open **Compress Comics…** from File Browser with a disposable
CBZ. The dialog sends its WebP options to the compression workflow in
`Python/features/reading/comics/archive/cbz.py`. By default a WebP candidate must be smaller
than 75% of the source page to replace it. The regression supplies a
100-byte source page and checks that a 74-byte WebP replaces it. With a
75-byte WebP the original stays in the archive. The test also exercises the
always-keep override.
Use the [compression contract](compression.md) for archive verification,
batch handling of `CompressionLog.txt` and rebuilding ComicRack page records.

```sh
python3 dev.py test desktop --exact-file Python/features/reading/tests/desktop/comics/test_comics.py
```

## Find the desktop edit point

- `declaration.py` routes activation to `reader/desktop/opening.py:open_reader` (retained Qt windows), compression to `desktop/dialogs.py:CompressCbzDialog`, and folder collections to `desktop/library.py`. `[LogisticsComics] libraries` orders immediate child tabs. The catalog stays rooted at the collection.
- `metadata/comicinfo.py` and `metadata/desktop/editor.py` patch only explicit fields, preserving unknown XML, image bytes and page records. Numbers may include suffixes. Batch preflight enforces 4 MiB ComicInfo, rejects links and atomically replaces each archive. Retry against refreshed baselines. `metadata/catalog.py` rebuilds invalid suggestion caches and excludes protected metadata. See the [ComicRack compression policy](compression.md#comicrack-compatibility-rebuilding-page-records).
- `archive/conversion.py` uses patool's external RAR extractor. Verify the new CBZ before deleting the source. Folder organization copies before deleting and stops on failure.

## Password-protected CBZs

Readers prompt when needed and cache unlocks in memory. Batch compression uses the configured password. Rewrites require uniform encryption with one valid password and upgrade ZipCrypto to AES-256. Member names remain visible. **Encrypt Unencrypted Comics…** checks ancestor configuration before processing and skips encrypted inputs. See the [Archives password policy](../../archives/development/development.md#password-policy-and-archive-creation).

`config/library_folders.py` reads the ordered library folders a comics folder lists in its `remoteConfig.ini` (`[LogisticsComics] libraries`). File Browser thumbnails reuse the inherited `remoteConfig.ini` result for CBZ files in the same folder on desktop and mobile, in Local and LocalCrypt. The thumbnail loaders open each archive separately. A folder refresh renews the lookup, and LocalCrypt resolves the INI through the unlocked provider. Ordinary mobile files use the local provider for the INI and the native ZIP bridge for protected cover pages.

## Mobile navigation and output

`reader/pages.py` sorts decimal runs naturally. `reader/reading_state.py` restores by member name then clamped index. `reader/mobile/navigation.py:ComicNavigation` prepares page, spread and half before commit. Failed composition or sibling opening preserves the current view. Follow the [publication contract](../../../development/architecture/mobile-runtime.md#reader-publication-boundary).

Wide pages default to split in portrait, with 8% overlap and manga traversal. Older checkpoints start at the first half. The RAM-only spread caps at 16 megapixels and 8192 per side. Preserve the selected page through hinge relayout. Run `python3 dev.py test mobile --exact-file Python/features/reading/tests/mobile/comics/test_comic_split.py`. For sibling traversal and corrupt-target recovery, see `test_comic_file_navigation.py`.

At the first or last page, `reader/mobile/boundary_feedback.py` shows a direction hint and opens the neighbouring volume only on a deliberate repeat swipe within 2.5 seconds. `reader/mobile/boundary_cue.py` draws that hint as a passive native overlay on iOS and Android. It stays outside page and export surfaces, avoids the fold through `app.presentation.fold_division` and stays over the page canvas through `app.presentation.comic_canvas`. The feedback registers relayout through `app.presentation.register_layout`. Check `test_comic_feedback.py` and the native `comic_guidance_probe.py`. `reader/mobile/password_archive.py` reads password-protected ordinary local CBZ/ZIP files through the host's native descriptor decoder. The caller supplies that decoder as `archive_client`.

`mobile/collection/workflows.py:ComicBatchController` runs folder and selection batches on ordinary local folders and unlocked LocalCrypt folders; it reads browser state through the app's workflow host and registers its privacy gate with `app.protection`. Workspaces offers **Edit comic metadata…** for the open folder (`mobile/files/manager/item_actions.py:can_edit_comic_metadata`) and **Metadata…** in selection mode, which passes the selected roots as `scan_comics(..., only=paths)`. `metadata/mobile/private_batch.py` keeps bounded private edit baselines in memory and wipes them on revocation. See [managed-copy publication](../../../development/architecture/document-storage.md#imported-metadata-publication). Add new mobile imports to `mobile_sources.json`.

## Mobile metadata editor

`metadata/mobile/editor.py:metadata_editor` is the one mobile editor for a single comic (`mobile/reading/library_reader_controls.py`, `mobile/documents/providers/provider_ui/metadata.py`), imported selections (`mobile/collection/imported.py`) and folder batches (`ComicBatchController`). It takes snapshots from `form_values.values`, a `save(changes)` coroutine that writes and returns a status, and optional `reload`, `cancel` and `destination`. Its state is `MetadataEditState` (`metadata/edit_state.py`), the same model the desktop form uses, so mixed values, per-field revert and change sets match desktop. `metadata/field_groups.py` names the categories, labels and editing kinds (list, choice, language, value, text, multiline); fields it does not name go under **Other**.

The layout follows `MultiPaneGeometry.measure`. Wide windows keep the category list beside the open category. Narrow windows show one page at a time. The editor follows window changes through `app.follow_layout`, the app service that registers a layout participant. Review shows the edited categories as tabs in wide windows when there is more than one, and groups them in one list in narrow windows. `save_changes` writes the full `changes()` set, keeps every edit when `save` raises, and reloads the snapshots and resets the baseline after success. `view.dispose_metadata` clears fields and suggestions. Private hosts call it on close, backgrounding and lock. Check `test_metadata_editor.py`, `test_collection_parity.py` and `test_reader_parity.py`.

### Where metadata suggestions are kept

Suggestions are the values offered for list and value fields (names, tags, series, publisher…). Every editor merges the library's suggestions with the values of the comics being edited (`field_groups.merged_suggestions`, using `collection.suggestions`), as the desktop value popup does.

| Where | Kept in | Lifetime |
| --- | --- | --- |
| Desktop comics library | `<library folder>/LogisticsComicsData/metadata.json` (`metadata/catalog.py:LibraryCatalog`, version 4, plain JSON) | Refreshed by the Comics library window; rebuilt when its version or file revisions change |
| Mobile imported library | `.metadata.sqlite3` in the import store (`features/reading/library/mobile/catalog.py`, `CollectionIndex`) | Disposable index, rebuilt on refresh |
| Mobile local folder or selection batch | Memory, from the batch's own comics | Until the editor closes |
| Mobile LocalCrypt comic or batch | Memory, from the comics being edited | Cleared on close, backgrounding or lock |

Neither catalog reads password-protected or encrypted archives, and private providers never feed the imported-library index, so no suggestion reveals a protected comic. The comic archive password (`remoteConfig.ini`, `[LogisticsZIP] archive_password`) is used only to open and save protected comics, never to build suggestions.

`Python/mobile/system/external_display.py` blanks on privacy gates and temporarily chooses paired whole pages. Disconnect restores saved layout. iOS 27 registers the current host's `UISceneAccessory`. Android uses Presentation. Check `test_external_display.py` and `test_comic_sharing.py`. Wireless receiver page-turn synchronization remains open.

`reader/mobile/presentation.py` builds comic pages and spreads with the injected native zoom canvas. `ReaderChrome` owns controls and immersive presentation. Fit-size gates page gestures; fullscreen enables the hold magnifier for imported/provider comics and spreads. Android fullscreen releases hidden rail width. Auto spread uses measured landscape geometry, manga direction and standalone landscape/DoublePage metadata. Use `comic_viewport_probe.py` and `comic_spread_probe.py` for focused QA, and verify native touch and fullscreen restoration.

Provider-backed Appearance keeps the current spread and its gesture handlers
while the form is open. Back discards unapplied changes. Applying a layout
refreshes the selected page. If memory pressure releases the page, returning to
the reader reloads it once the session is available and unlocked.
Run the focused Manager probe with disposable files and a disposable device.
Use a fresh output directory and repeat with `android` for the shared route.

```sh
python -m mobile_build.validation.document_storage_tools ios --probe reader-appearance \
  --output tmp/evidence/RUN_ID/ios
```

The probe covers changed settings, unchanged Apply, Back, page input, and
reopen for ordinary local and LocalCrypt comics. It also checks the session-only
lock during Appearance, EPUB Settings return, and PDF return from its document
actions.
