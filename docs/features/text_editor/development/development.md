# Text Editor

Text Editor manages the open buffer, presentation and save lifecycle for
plain text and source files. Editing commands act on the buffer. Saving uses
the revision captured when the file was opened or last saved, so an external
edit can prompt comparison or merge before another write.

## Follow a buffer edit

Open a temporary file on desktop, select `{"a":1}` between other lines and
choose **Tools → Format JSON**. The surrounding lines stay as they were and
one Undo restores the original text. In
`Python/features/text_editor/editing/desktop/editor_controls.py:EditingCommands.structured_text`,
the same command path chooses the selection or whole document, calls the
shared formatter or validator, and groups a successful formatting change
into a single undo step. The extensions suite checks formatting, Undo and
preservation of the buffer on invalid input.

```sh
python3 dev.py test desktop --exact-file Python/features/text_editor/tests/desktop/test_text_editor_extensions.py
```

## Find the owner

| Change | Owner under `Python/features/text_editor/` |
| --- | --- |
| Launcher, browser actions and settings | `declaration.py` |
| Pane reuse and close | `documents/desktop/service.py`, `desktop/window.py` |
| Encoding, revisions and worker saves | `documents/desktop/document.py`, `documents/desktop/file_operations.py` |
| Checkpoints and shortcuts | `documents/desktop/session.py`, `editing/desktop/commands.py`, `editing/keymaps.ini` |
| Provider-backed text sessions | `documents/text_sessions.py` |
| Syntax choices | `editing/desktop/syntax_settings.py` |
| Menus | `desktop/window.py:action` keeps each keyed `QAction` (and its configurable shortcut) and adopts it into the shared `CommandMenus`; pass a menu name, or `"View/Code Folding"` for a submenu |
| Mobile managed widgets | `editing/mobile/editor_view.py` |
| Editor defaults and preferences | `config/config.ini` (packaged defaults; personal overrides keep `configuration/features/text_editor/config.ini`) and `config/settings.py:Preferences` (reading, saving and the one-time move of older preferences) |

Explicit Open in Text Editor preserves ordinary specialized-reader activation. Disable withdraws entry points while open panes remain. [Notes Library provider documents](../../notes_library/development/development.md#notes-document-ownership)

## Save and recover

`commonUtils.persistence.text` preserves BOM, encoding, mixed line endings and no-op bytes. Use explicit conversion for legacy encodings. Writes recheck the disk revision and atomically stage siblings. Missing original requires Save As; creation refuses clobber. Merge Disk Changes validates both buffer and disk, updates the baseline and inserts one undoable edit. Save remains explicit.

LocalCrypt Save As publishes and reopens before handing over the draft. Failure keeps the original. Exclude private text and paths from ordinary recovery. Shutdown waits for the serialized checkpoint. Synchronous capture failure falls back to Save/Discard/Cancel; asynchronous failure keeps the draft for retry. Older checkpoints with only `language` restore it as a manual choice. Shortcut publication failure restores live bindings and saved bytes. See `test_text_editor.py` and `test_text_editor_recovery.py`.

Desktop opens up to 16 MiB with reduced presentation above 1 MiB. JSON/XML operations cap at 1 MiB; XML rejects DTDs/entities and formatting-unsafe structures. Highlighting uses Pygments 2.19.2 (BSD-2-Clause, `PYGMENTS_LICENSE.txt`), with reduced multiline coverage for fallback lexers.

## Mobile editor

`editing/mobile/editor_view.py:TextEditorView` owns managed documents. The host owns picker choices, workspace lifetime and provider sessions. For shared mobile editing, see [Mobile Markdown editing and layout](mobile-markdown-rework.md).
