# Configuration, state and compatibility

| Data | Owner |
| --- | --- |
| Application and feature defaults | `configFile.ini` and feature `config.ini`, registered by `feature_registry.settings` |
| Personal overrides | Logistics AppData `configuration/<Python-relative INI path>`, including `commonUtils/settings.ini` and `launch_config.ini`. Feature defaults in a feature's `config/` folder keep the personal name without that folder (`features/rclone/config/config.ini` → `configuration/features/rclone/config.ini`); defaults that moved into another feature keep their earlier personal name (Reading's `features/reading/config/config.ini` → `configuration/features/books/config.ini`); `feature_registry.settings.personal_name` maps them and `test_feature_settings_paths.py` pins every name |
| Feature enablement | `[FeatureDefaults] disabled_list-str`, sparse personal `[FeatureOverrides] <feature_id>_bool` |
| Git identities/actions/bookmarks | `git.json`; scalar options use INI |
| Editor drafts and reader state | Owner cache/recovery directories. [Reader state](reader-state.md) |
| Per-location caches (neural views) | `Location Data/Local`, `LocalCrypt/<connection>` and `Other/<connection>`; see [per-location data](#per-location-data) |
| Blender installations and presets | Per-user `software/blender/<version>` and `preferences/blender/<version>/<preset>` |
| LocalCrypt, copy associations and FUSE | `LocalCrypt/.connections`, `Connections/Local` and config-path/remote mount identity |

Preserve public keys, feature/workflow IDs, precedence and legacy reads.
Use shared typed editors and atomic writes. Preserve BOM/newlines, invalid input
and intervening external edits. Renaming an owner key or changing an INI layer
requires a migration and legacy fixtures.

## Preference owners

| Shell or layer | Definitions and storage | Applying changes |
| --- | --- | --- |
| Desktop | `feature_registry.settings`: registered INI layers (`configFile.ini`, feature `config.ini`, personal `configuration/`), validation and the whole-personal reset | `feature_registry.preferences`: feature selection precedence, migrations and the legacy `preferences.ini` list |
| Mobile | `mobile/app/preference_schema.py`: defaults and validation | `mobile/app/preferences.py` stores them; `mobile/app/preference_changes.py` applies Settings edits |
| Shared | `services.personal_preferences.preferences_path()`: the personal `preferences.ini` and the folder every desktop personal file sits in | — |

A feature with its own options keeps them in `features/<id>/preferences.py`.

## Mobile preference ownership

`mobile/app/preference_schema.py` owns defaults and validation. `mobile/app/preferences.py`
owns private `preferences.ini`, `[Mobile]`: it reads and writes through commonUtils
`INIPreferenceFile` (bounded reads, symbolic-link refusal, the changed-on-disk
check, atomic publication) and layers the mobile rules on top: legacy restart
and shared-size keys, retired keys kept in the file, the Notes Library and
session-only connection migrations, and validation of all values together.
`is_set`, `reset`, `default` and `observe` serve the Settings reset control.
Keep `mobile.app.preferences.DEFAULTS` and `Preferences.validate()` compatible,
and keep existing files byte-for-byte as they are written today
(`test_mobile_hub.py` holds an older user's file). Invalid or oversized input
blocks saving until repaired. Widgets use the API.

## Central software/personal configuration

A toggle writes an explicit override even when equal to default. The reset
arrow removes that key. `PreferenceState` runs legacy migrations in order.
Preserve saved choices and leave failed imports pending for retry, including
failures of the completion marker. Test `test_feature_preferences.py`.

Whole-personal reset replaces only `configuration/`, using identity-checked
rollback and retaining the backup until feature defaults activate.
The migration ledger in `state/settings-migrations.ini` prevents old values
from returning. Failed restoration reports retained paths. Keep dirty scope
checks and application edits. `test_personal_settings_reset.py` covers failure.
Effective folder exclusions and software overlays use registered sparse values.
Shared styling and host views subscribe to preference changes.

Keep Blender's per-version catalog and preset add-on data with its owner.
Installations and private presets sit outside configuration reset.
[Blender contracts](../../features/blender/development/development.md)

`feature_registry.settings` maps each registered INI to its own personal path. Sparse
`[Folders]` lists replace the matching default list. The software resolver
overlays present `*_str` values and still applies path and download validation.
`test_folder_policy.py` and `test_software.py` exercise those consumers.

On reset failure, report configuration and ledger restoration separately.
If another writer replaced the new configuration directory, preserve it and
report the backup path. Layered editors keep their pending application changes
when reloading personal state. Shared Styling updates font roles without changing
document text or modified flags.

Migrate only legacy values that still belong to each owner. Editor options move
from cache into persistent INIs. Git scalar values move from JSON into feature
INI; identity and actions stay in JSON. Blender copies legacy combined-release
fields into version-specific INIs without replacing newer choices.

## Typed INI settings

The suffix selects the editor and validation type. An unsuffixed key stays
text. A mode can use a companion list for its available values.

| Key suffix | Value |
| --- | --- |
| _str, _mode | Text or one named choice |
| _int, _float, _bool | Whole number, decimal or true/false |
| _list-str, _list-int, _list-float, _list-bool | JSON list of that type |

```ini
[Display]
preview_bool = true
scale_float = 1.25
view_mode = tiles
view_choices_list-str = ["tiles", "list", "columns"]
```

## Per-location data

`services/location_data.py` owns `Location Data`: on macOS
`~/Library/Application Support/Logistics/Location Data`, on Windows
`%LOCALAPPDATA%\Logistics\Location Data`, on Linux
`$XDG_DATA_HOME/logistics/Location Data`, on mobile the app's private folder, and
`$COMMONUTILS_STORAGE_ROOT/Location Data` when that override is set.
`locate(provider, library_root, root=, app=)` classifies a library with
`progress_source`:

- Ordinary local libraries use `Local/<identity hash>/`, with plain files and a
  `location.json` holding the display path for Settings.
- Protected libraries use `LocalCrypt/<connection>/<identity hash>/` or
  `Other/<connection>/<identity hash>/`. `Location.write` splits data into 120 KiB
  parts sealed by `DesktopCredentialCipher` or `MobileCredentialCipher`, the key that
  seals the LocalCrypt directory index and reader history. A sealed header records
  the generation, part count and SHA-256, and `read` verifies them.
  `connection.json` holds only the connection name.
- A protected source without an available key, or one with a session-bound
  authority, gets no location, and nothing is written.

Reading positions and bookmarks stay in their owners' folders (`ReaderPositions`,
`ReaderBookmarks`) so generations, fences and legacy reads keep working.
`open_progress` gives each store a `history_tracker`. After a successful read or
write, the tracker records the file's relative path in the location folder's plain
`history.json`. Ordinary files, in any subfolder, use `Local/<key_of(['device'])>`
(**This device**, shown on mobile as On My Phone/Tablet). On mobile, documents
under an rclone copy (`RcloneCopies://<folder>/…`) instead use
`copy_location(root, folder)`, a `role: copy` folder labelled by the copy's
folder name. A file belongs to one manifest: recording it removes earlier
attributions. Mobile `summary` lists neural views under their copy (the
`copy` key `locate` writes into `location.json`) or This device
(`Saved.graph_folders`); desktop lists each library on its own. One alpha build
kept per-folder device locations (`role: location`); `merge_device_folders`
folds them into This device at launch, never copies. Mobile startup then runs
`sort_copy_history` once (marker `copies-sorted.json`): it hashes each file
under the copies collection as a progress identity and moves matching This
device history files to their copy. Older sealed history (`Reader*/<hmac>.zip`)
names no connection; `claim_history` tries each unsorted file once per run with
the keys of connections unlocked now (`saved_data.unlocked_owners`, mobile
`MobileCredentialCipher.transform(..., True)`), and a file that opens joins
`key_of([kind, record['authority'], label])`, the folder its documents save
into. Mobile Cache & history runs it in the background on open and redraws the list
when files moved; routes call the revealed page's `_on_revealed` on Back.
Protected ones use the connection folder, the same one that holds their sealed
Neural view caches. The names are hashes, so the list reveals no document. Recording happens
only when the history root is the platform's own (desktop `cache_directory()`,
mobile `app.private_root`), and it never raises into a reader.

Deletion needs no key. `delete_history` fences open readers of that location with
`progress.fence_where` and unlinks the listed files. It leaves the shared position
generation alone, because rotating it would discard every location's positions.
Files that no list claims are "older" (`older_history`). At launch
`run_migration` calls `sort_older_history`, which gives older plain files
(`*/Local/*`) to This device. Encrypted files name no location without their
key; they stay unsorted until reading records them. `unsorted` returns those and
LocalCrypt index parts no `index.json` claims (`older_index`); settings show
them as **From earlier versions** only with Show Legacy on and while any remain
(legacy-named locations follow the same toggle), and `delete_unsorted`
removes both. `DirectoryIndex` also tracks record files it reads, so indexes
written by earlier versions are claimed when their connection is browsed.
Recent files and favourites are matched by their plain `source` (`row_location`:
`local` is This device or, on mobile, the rclone copy its path lies in, `crypt`
is LocalCrypt by remote name, `remote` and `download` are Other; the mobile page
lists Other connections in `app.network_share_remotes()` as **Server** and the
rest as **Rclone Remotes**). `delete_lists` rewrites the plain lists. Session-only
encrypted lists (`DocumentCatalog/*.zip`, desktop `DocumentRecent/*.zip`, mobile
`CredentialDocumentLists/*/*.zip`) are listed together and deleted as files.
LocalCrypt's folder listings are the encrypted counterpart of the plain
`device-filenames.sqlite3` listings: one database per connection
(`LocalCryptNames/copies/<key>.sqlite3`, sealed batches under opaque folder keys),
written the same way on desktop and mobile. They are attributed like the lists:
`DirectoryIndex._track` calls `index_tracker`, which lists the database in the
connection folder's `index.json`. `delete_index_files` removes it, with SQLite
`-wal`/`-shm` siblings, and needs no key. Settings shows them as **Folder listing cache
(encrypted)** and counts them in folders (`index_stats`: the database's `folders`
rows, whose scopes are hashes, so no name is read); their size joins the
location's size. Earlier versions also wrote one sealed ZIP per folder
(`records/*/*.zip`) and older slot files; the `indexes` store's migration
(`retire_legacy_index_files`) deletes them at launch, drops them from manifests,
and those folders are listed again when next browsed. `summary` merges Neural view caches, history, lists and index parts into one row per
location for the settings pages, and `delete_saved` deletes the chosen kinds.

A protected connection's root folder has no document key of its own
(`progress_source` refuses an empty path). `locate` and `index_tracker` use
`_folder_identity`, which falls back to the stand-in key `ROOT_FOLDER_KEY`, so a
Notes Library or name index at a connection's root gets that connection's location.
`note()` reports why data is not kept to the app log; mobile also keeps the last
200 lines in `Location Data/not-kept.log` (connection names and reasons only).
Reasons name an error by its type, never its message. A process that has held
session-only content writes no lines to that file, and its app-log notes are scrubbed
([log privacy](access-privacy.md#logs-and-diagnostics)).

### Location cache manager

`services/location_cache/` is the one owner of everything kept per location.
`LocationCache(root, history_root, mobile=, app=, **options)`, made with
`for_mobile(app)` or `for_desktop()`, offers `summary()`, `describe(item)`,
`choices(items)`, `delete(item, keys)`, `delete_all(keys)`, `unsorted()`,
`delete_unsorted()`, `claim(owners)` and `migrate()`. Both Cache & history pages, desktop
launch and the mobile startup storage job use it rather than calling
`location_data` directly.

Each kind of data is a `Store` (`store.py`) with a `key`, a `title`, counted words,
`kept_by_default`, `platforms`, and `counts(cache)` → `{(kind, label): (count,
bytes)}`, `delete`, `delete_all`, `claim` and `migrate`. Built-in stores (Neural view caches under the `graphs` key,
positions, bookmarks, recent, favourites, the LocalCrypt name index) are counted
by `location_data.summary` in one pass. Plugged stores add `(key, count, bytes)` to
`Saved.extra`; `Saved.count(key)` and `Saved.size` read both. A store whose
counting fails is skipped with a note. `register(store)` plugs a store in, a key
once, so a new cache appears on both pages with no page changes:

- `mobile/location_stores.FolderListings` (`listings`) splits
  `Cache/device-filenames.sqlite3` by the folder each listing names: an rclone copy
  by its first folder under the collection, or under the reserved `Rclone Copies`
  folder in `Documents`; everything else is On My Phone. It reads only the paths
  (not the listings) and gives each location its share of the database's size by
  listing count. It deletes only that location's rows. Encrypted storage never
  has listings (`supports_device_name_cache`).
- `services/location_cache/known_libraries.KnownLibraries` (`libraries`, mobile) is
  the **Library cache**: the Notes, Books and Comics libraries the Documents page
  found in each location, one file per location under `Location Data/Libraries`.
  `sealing.keeping` chooses the form: `<key>.json` when the location's data is kept
  plain (On My Phone, rclone copies, a LocalCrypt connection with a saved
  credential); `<key>.zip` sealed with the connection key plus a plain
  `<key>.counts.json` (location name and count only) for a session-only
  connection; nothing while a connection is locked. `mobile/libraries/library_cache.py`
  maps Documents-page places to locations (`place`), reads remembered entries
  before discovery (`read`) and records each completed discovery (`record`), so
  the hub draws known libraries at once and discovery only updates them. Entries
  hold folder paths and names only; deleting them never touches a library. One
  store covers all three kinds, so Cache & history offers it per location and as
  **Delete library cache…** for all.
- `services/location_cache/file_index.FileIndex` (`file_index`, desktop) counts the
  file index's roots per location: a root inside a synced share
  (`config.LogisticsConfig().path_remote_local/<share>`) belongs to that share, every
  other root to This device (shown as **This computer**). Deleting uses
  `DirectoryCache.forget(roots)`, which removes exactly those roots and keeps scans
  another root shares. Never use `DirectoryCache.clear(root)` for one folder: it also
  drops every root above and below it, such as the whole-disk index. The launch
  migration forgets roots whose folder is gone; a missing folder on a disconnected
  drive (directly under `/Volumes`, `/media`, `/mnt`, `/run/media`, an absent drive
  letter, or below an empty mount folder) is kept. Pages hide gone roots until then.

The desktop page groups `summary()` rows into places (`saved_data.places`): This
computer, each synced share and each connection. A desktop Neural view is saved by
its folder path and joins the place that folder belongs to, named by `name_of`; a Neural view
from an earlier version without a `location.json` is shown as **Library from an
earlier version** until its library opens again. Choosing a place shows a checkable
tree of what it keeps; nothing starts ticked.

Counting reads every store, so neither page does it on the UI thread. Mobile
`saved_data.show` draws the page at once with the last counts and recounts quietly.
A first visit has none: it waits up to `FIRST_COUNT_WAIT` (0.35 s) for them, then
opens with a progress row if counting takes longer, and opens nothing if Settings
was left meanwhile. Counting runs on a worker thread from a Folders hub snapshot
taken on the UI thread; a recount redraws the shown page only when its rows read
differently. Checking connection keys for `claim` also runs there. Desktop `SavedDataPanel.refresh` counts on a `ResultWorker`
(`wait_for_counts` blocks until shown, for tests and closing). `location_data.summary`
reads the history folders and the plain lists once per summary (`all_list_counts`),
not once per location.

`claim(owners)` runs each store's claim with the connections unlocked now.
`claim_history` sorts older sealed reader files; `claim_index` sorts older
LocalCrypt folder listings (the first sealed batch of a copies database) into the existing LocalCrypt location whose key opens them. Mobile runs it
when Cache & history opens and whenever credentials change (`saved_data.watch_unlocks`
observes `CloudClient.credential_state`). Nothing is kept inside synced folders, so a
push never carries it.

### Sealing owner

`services/location_cache/sealing.py` is the one owner of how per-location data is
kept. `keeping(protected, app=, client=)` returns `Keeping(PLAIN)` for ordinary local
files, `Keeping(SEALED, cipher)` for a protected connection whose credential ZIP key is
available, and `Keeping(MEMORY)` without a key, so a session-only connection's data is
never written unsealed. It also decides which sources are session-only:
`session_only(provider, source=, app=)` (desktop providers say so; on mobile a remote
without its matching saved connection), and `keeping_for(provider, source=, app=,
required=)` combines both; `required=True` raises PermissionError instead of answering
memory-only. `unlocked(app=None, contexts=)` lists one sealed keeping per unlocked session-only
credential. Recent, favourites, download records and password migration ask these.
`cipher_for(source, app=, client=)` hands a connection's key only to stores that seal
everything they hold (encrypted reading state, LocalCrypt names, Cache & history's sealed-list
reader). `logistics_build/dev/architecture.py` (`cipher_errors`) refuses
`DesktopCredentialCipher(...)` or `MobileCredentialCipher(...)` anywhere else in
`Python/`, and `cipher_for(...)` outside those listed stores, tests excepted;
`test_architecture_contracts.py` checks the rule and the tree.
`location_data.locate` keeps a protected library's Neural view cache only when `keeping` seals it.

Sealed Recent/Favourites/open lists stay where their stores read them
(`DocumentCatalog/<identity>.zip`, desktop `DocumentRecent/<identity>.zip`, mobile
`CredentialDocumentLists/<credential>/<scene>.zip`), one per credential. Beside each,
`record_lists` writes `<name>.counts.json`: the locations the rows belong to
(`row_location`: kind and connection name) with recent, favourite and open counts,
never titles or paths. `DocumentCatalog.save` and the mobile `CredentialDocumentLists`
write it with every sealed save, and write it on the first read after unlock when it is
missing, which sorts lists from earlier versions to their location.
`location_data.summary` adds the manifests' counts to each location
(`sealed_list_counts`), and deleting a location's recent files or favourites deletes the
sealed lists naming it (`delete_sealed_lists`), with their other rows. Lists without a
manifest are listed with **From earlier versions** (`older_lists`, Show Legacy) until
their connection unlocks. Mobile deletes through `document_lists.forget_cache`
(`location_data.forget_credential_lists`), which also drops each window's memory copy so
nothing is written back. Clearing all favourites or recent files removes manifests with
their lists. There is no separate session-only list row or action.

`entries`, `delete`, `delete_all_graphs` and `summary` remain the built-in stores'
implementation. **Settings → Reset → Cache & history** also holds the former Reader
history controls. `delete` refuses links and paths outside the root. `run_migration`
runs from `LocationCache.migrate` at desktop launch (on a background thread) and in
the mobile startup storage job on iOS and Android.
It calls `migrate` and then `tidy`, which drops list entries whose files are gone
and removes empty location folders. It moves
`Cache/NotesGraph/<hash>.json.z` files, which already use the same location key,
into `Local/<hash>/graph.z`. It keeps the newer copy on conflict, skips links and
unknown files, and removes the emptied folder. The directory index stays in
its owner's database; Settings clears it per folder with `DirectoryCache.clear(root)`.

## Storage and credential owners

- [Mobile file storage](mobile-file-storage.md) owns collection locations and migration.
- [Rclone credentials](../../features/rclone/development/credentials.md) owns
  the saved configuration and session lifetimes.

[Shared configuration APIs](../../../Python/commonUtils/docs/development/reference/configuration/configuration.md?checkout)
