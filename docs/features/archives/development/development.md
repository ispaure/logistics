# Archives development

Archives adds extraction and creation actions to File Browser and opens
archives in a retained inspection workspace. The feature owns the desktop
dialogs, refresh and credential prompts. The archive operations themselves
come from commonUtils.

## Trace an extraction

In File Browser, right-click a disposable ZIP containing `notes.txt` and extract
it into a new folder. `Python/features/archives/declaration.py:declare` declares the
action and callback. The browser test follows that route through extraction and
checks preserved source bytes, successful refreshes, and failure/cancellation.
Run from the checkout root after [desktop setup](../../../development/setup/setup.md):

```sh
python3 dev.py test desktop --exact-file Python/features/archives/tests/desktop/test_archive_browser.py
```

## Routing and lifecycle

Under `Python/features/archives/`, `desktop/browser.py` owns scoped refresh and `desktop/window.py` reuses documents by current admitted path. A failed open preserves that path. Browser closure and feature disablement leave retained documents usable. Comics owns CBZ double-clicks. Passive Archive Contents remains available with Archives disabled. ZIP/CBZ permit verified edits. TAR is read-only in the workspace.

`desktop/session.py` serializes workers and queued credential retries. Close clears retries, requests cancellation and waits for idle. Suppress refresh after close begins. Use scoped fixtures that retire workers even on assertion failure. See [commonUtils archive operations](https://github.com/ispaure/commonUtils/blob/main/docs/development/reference/archives/archives.md) for shared staging and publication.

## Password policy and archive creation

`services.documents.zip_passwords` walks `remoteConfig.ini` to the nearest explicit `[LogisticsZIP]`. Missing or blank `archive_password` there stops inheritance. Defaults and interpolation are disabled. Verified interactive passwords stay in memory, including across replacement identities.

**Create Archive…** opens one source basket (`desktop/create.py`). `archive_password` resolves every source's configured password, refuses conflicts, and asks for a confirmed password only when some source has none; that password must match any configured one. The dialog starts protected when a source has a configured password. Creation runs on the archive page's worker, which waits for cancellation; a published ZIP survives late cancellation.

See [desktop formats and controls](../user/user.md). Reader password input serves
Books and Comics. Test those adapters with their owners.

## Mobile File Browser

`mobile/workspace.py:ArchiveWorkspace` browses archive members and sends
create, extract and add actions to the app's destination picker.
`archive_commands` offers **Open in Archive Manager** and **Create archive…** for
ordinary rows. The workspace reaches the app only through `ArchiveHost`:
status labels, icon buttons, the file menu and row commands, Favourites,
visibility and the retiring worker. `Python/mobile/app/composition/archives.py`
composes that host. It also keeps the single `app._archives` workspace and
reopens saved archives. `mobile/operations.py` checks provider paths, captured
revisions and write capability before invoking the shared archive engine.
New mobile modules go in the feature's `mobile_sources.json`. Creation verifies the ordinary on-device output before
exclusive publication. ZIP member edits use the shared verified rewrite.
Extraction publishes a new folder atomically. Keep ZIP/CBZ reader activation
independent of management and keep remote and encrypted-storage providers
under their existing policies.

The generated archive workflow runs in the mobile host suite and in the
native Android and iOS inventory. The host archive tests cover all desktop
creation formats, cancellation, read-only and private destinations, locked
headers, unsafe paths, collisions and a refused rewrite.
