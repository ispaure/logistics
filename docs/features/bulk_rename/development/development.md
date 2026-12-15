# Bulk rename integration

Bulk Rename separates rule evaluation and preview from applying filesystem
changes. It is the `system_tools.bulk_rename` sub-feature of
[System Tools](../../system_tools/development/development.md), in
`Python/features/system_tools/subfeatures/bulk_rename/`, on by default and
listed under System Tools' sub-features; shared rename mechanics remain in
commonUtils.

## Follow a rule into the preview

Select a disposable `page2.txt` in **Bulk Rename** and enter `New_` under
**Add → Prefix**. Preview should show `New_page2.txt` while the file stays
unchanged. `preview.py:change_formats` marks changed spans using UTF-16 offsets.
The UI fixtures check those spans, including emoji, and the surrounding controls:

```sh
python3 dev.py test desktop --exact-file Python/features/system_tools/subfeatures/bulk_rename/tests/desktop/test_bulk_rename_ui.py
```

## Feature layout and entry points

| Path | Holds |
| --- | --- |
| `declaration.py` | The sub-feature declaration and its **Debug → Bulk Rename…** action, which asks for a folder |
| `desktop/window.py` | `BulkRenameWindow` and `open_bulk_rename`, the one entry point every host uses |
| `desktop/browser_actions.py` | `bulk_rename_actions`, the **Bulk Rename…** selection action the File Browser and the comic library offer |
| `desktop/widget.py`, `rules.py`, `preview.py`, `menus.py` | The page widget, its rule controls, preview highlighting and menus |
| `desktop/widget_layout.py`, `folder_tree.py`, `rename_work.py` | The widget's control layout, its folder tree and folder reveal, and its scan/preview/batch work state |
| `__main__.py` | The standalone launcher |

The main window hosts the page itself: `desktop/shell/main_window.py:_show_bulk_rename`
creates it on first use and registers itself with `register_bulk_rename_host`,
so the rail, the Home card, **Logistics → Bulk Rename…**, the Debug action and
File Browser selections all open the same retained page. While the sub-feature
(or System Tools) is off, the launch catalog drops the Home card and rail button, the
Logistics menu hides its item, the selection action is not offered and the
Debug action disappears with the sub-feature's other contributions. New requests
keep rules and filters. Apply or undo retires before loading a replacement
selection. Check `test_bulk_rename_host.py`.

```sh
PYTHONPATH=Python python -m features.system_tools.subfeatures.bulk_rename /path/to/folder
PYTHONPATH=Python python -m features.system_tools.subfeatures.bulk_rename --paths /path/to/a.jpg /path/to/b.jpg
```

On Windows, set `PYTHONPATH` with your shell. Embedders can instantiate `BulkRenameWidget(path, parent=...)` and refresh on `renamed`. Call `can_close()` and retry on `idle` so workers can finish rollback.

`widget.py` handles scan, preview and disk batch results separately. A successful
scan fills the table and schedules a preview. A preview can publish only if its
generation is current. Apply and undo share batch result handling and use the
[commonUtils engine](../../../development/architecture/commonutils-integration.md)
to validate sources and destinations. A successful apply retains the undo receipt
for that batch in the current session; a successful undo clears it. A completed
rollback leaves the existing receipt available. If rollback is incomplete, the
widget clears the receipt and reports the staged and original paths. See
[recovery](../user/user.md#applying-cancelling-and-undo) and
[mobile availability](../user_mobile/user_mobile.md).

After handling the result, the widget starts a queued input replacement without
emitting `idle` between jobs. Otherwise it schedules any pending preview, updates
the actions and emits `idle` before retrying a waiting close.
