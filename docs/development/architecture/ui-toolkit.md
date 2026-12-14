# Shared UI toolkit

`Python/ui_toolkit/` holds the UI building blocks that several features and a
shell use together: prompts, menus, editor gutters and the document windows'
shared pieces. A feature may not import a shell, so code that both the shell
and features show lives here instead of in `desktop/` or `mobile/`.

The mobile (Toga) building blocks that features share still live in services:
`services/mobile_prompts.py`, `services/mobile_busy.py`,
`services/documents/mobile_views.py` and
`services/documents/authoring/markdown_editor.py`. The mobile payload packages
`services` but not yet `ui_toolkit`, so they move once the mobile build
stages this package as well.

| Folder | What it holds |
| --- | --- |
| `qt/` | Desktop (Qt) building blocks |
| `qt/prompts.py` | One wording and button order for desktop questions and error boxes |
| `qt/web_pages.py` | `match_theme` for web views that open without a white flash |
| `qt/pane_widths.py` | Where the side-pane widths people drag are remembered |
| `qt/workspace_visibility.py` | Which desktop workspace locations show in this session |
| `qt/audio_outputs.py` | The default audio output observed by desktop playback and speech |
| `qt/menus/` | `commands.py` (the `Command` model, `CommandMenus`, context menus) and `reader_menus.py` (File/Edit/View/Navigate for readers) |
| `qt/code_editors/` | Gutter change markers, hunk review and the shared code font size (IDE, Text Editor, Git) |
| `qt/documents/` | Entry artwork, page transitions, paper appearance and file drops for document windows |
| `qt/documents/archive_password.py` | The ZIP password dialogs (`ask_password`, `ask_validated_password`) that archives, books, comics, rclone and the reader opening share |
| `qt/documents/opening/` | Open/Save catalog choice and editor hand-offs (`editors.py`), readers, notebooks and the providers of a workspace entry |
| `qt/documents/markdown/` | Provider-backed Markdown windows (`window.py`) and their drops (`drops.py`) |
| `qt/documents/reading_position/` | Text cursor and reader checkpoints and their notices |
| `qt/documents/protection/` | Private-view retirement and the protected desktop clipboard |

## Import rules

`python3 dev.py architecture` checks the toolkit's place between the layers:

- Shells and features import the toolkit freely, as they import services.
- The toolkit imports services, commonUtils, Qt and feature
  infrastructure (`feature_registry.settings`, `feature_registry.application`). It does not import a shell or a feature. The few
  existing lazy hand-offs, such as opening a PDF reader from the shared picker
  or asking Git for an editor baseline, are listed in `toolkit_adapters` in
  `logistics_build/dev/architecture.json`; a new one needs review.
- Services never import the toolkit.
- The toolkit counts as presentation: a reviewed portable module that refers to
  `ui_toolkit` fails the check, and `test_portable_imports.py` blocks it at
  import time.

Put a building block here only when two or more owners use it. Code one feature
uses stays in that feature; code only a shell uses stays in the shell.
Run `python3 dev.py test-owner ui-toolkit` for the focused tests.
