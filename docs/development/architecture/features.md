# Feature organization and lifecycle

## Where new code belongs

Use `Python/features/<id>/` for lightweight registration, named domain modules,
`config/`, `desktop/` and optional `mobile/` with its own manifest. Keep the
stable ID. Put audience guides in `docs/features/<owner>/`; package README and
`user_docs/index.md` are compatibility links. [Documentation hierarchy](../documentation/documentation-hierarchy.md)

## Feature folder layout

Every feature folder has the same shape, so where a file runs shows in its path:

| Path | Holds |
| --- | --- |
| `__init__.py`, `declaration.py` | Registration (below) |
| top level | Portable domain modules that desktop and mobile share; `desktop_*.py` modules are desktop-only services without widgets |
| `desktop/` | Qt pages, windows, dialogs and widgets |
| `mobile/` | Toga screens and their adapters, shipped through the feature's `mobile_sources.json` |
| `assets/` | Packaged web assets |
| `config/` | The feature's packaged defaults (`config.ini`, Blender's `config-<version>.ini`) and its configuration logic: `settings.py` (or precisely named modules) for settings keys, defaults, validation and reading or writing them, and any configuration files the feature keeps in folders or documents it opens (Notes Library's `config/library_folder.py` owns `.noteslibrary`, Comics' `config/library_folders.py` reads a folder's `remoteConfig.ini`, rclone's `config/rclone_conf.py` owns rclone's `.conf` files). Settings screens stay in `desktop/` and `mobile/`. Personal overrides keep the name without `config/` (`configuration/features/<id>/config.ini`) |
| `<area>/` | A large feature's sub-area with the same split, such as rclone's `transfers/` and `localcrypt/` |

Larger features group by topic first and platform last. Each topic (a screen,
a panel set, document opening, file commands) is a folder at the feature level
that holds its portable logic at its root, its Qt UI in `<topic>/desktop/` and
its Toga UI in `<topic>/mobile/`, as Notes Library's `canvas/`, `playlists/`,
`neural_view/`, `browser/`, `panels/` and `document/` do. When both platforms
have a version of the same surface, both go under that one topic folder. The
feature's own `desktop/` and `mobile/` keep only platform glue no topic owns:
the page or window shell, host registration and settings screens. A topic that
exists on one platform only may stay under that platform's folder
(`mobile/<topic>/`) until the other platform gets it. Three or more files that
share a name prefix mean a folder is missing: move them into a folder named for
what they are and drop the prefix. Do not repeat the feature's name in a
folder inside it.

`python3 dev.py architecture` treats any `desktop` or `ui` folder of a feature
or of services as presentation, so a reviewed portable module cannot import
it. Blender's `addons/ui/` is Blender add-on code, not Logistics desktop code.

## Unified feature declarations

Every feature uses the same two-file layout. `<id>/__init__.py` holds only
`FEATURE_DESCRIPTION` (plus `FEATURE_GROUP` when grouped) and a `register()`
that imports `<id>/declaration.py` and returns its `declare()`, so importing
any domain module of the feature stays cheap (rclone also keeps its lazy
`desktop_session()` host helper there). `declaration.py` builds the
`feature_registry.contributions.Feature` and holds the small callbacks it binds; keep
heavier UI imports inside those callbacks. Declare hard `requires` and optional
dependencies, deferred file types, browser bindings, pages, workflows and the
`initialize` hook there.
Name the screen factories the same way in every feature, so the declaration
points straight at its screens: `create_page` builds a `PageContribution`,
`create_settings` a `SettingsContribution` widget (`create_<name>_settings`
when a feature has several), and `launch` and
`new_document` open a `DocumentLauncherContribution`. The
[screen index](screens.md) lists what each factory builds.
The registry registers owned types before any startup hook. It validates hooks
and runs hard dependencies first. Initialization runs once per session.
`register()` is the only declaration entry point: a package without one, such
as a failed import, keeps its package name and contributes nothing.
Legacy browser installers still work, with one binding style per feature.
[Extension points](extension-points.md) · [Browser declarations](file-browser.md)

Keep feature defaults in its own `config/config.ini`. Shared app settings belong with the
host. A consumer uses its dependency's published behavior.

## Remote folder source context

`desktop/pages/workspaces/source_categories.py` projects Local, Cloud and Home Server.
`FolderEntry` carries opaque provider context. rclone uses `.conf`, `.session`
or `CopyContext`; FUSE derives separate mount identity from the config path.
Saved credential associations keep locked copies discoverable. Match physical
local paths before adding unresolved credential placeholders.

The selected tree entry owns action scope independent of browser navigation.
Filter/source changes clear selection; refresh can restore an explicit match.
Require credential admission before detail detection, discard stale unlocks and
keep replaced browser owners until idle. Private sources require declared
backend-aware tools. Fixed Workspaces panes are resizable; use
`WorkspacesPage(panes_locked=False)` for detachable-layout experiments.

Desktop Local projects the Dropbox, Rclone Copies and On This Computer tabs,
defaulting to Rclone Copies. Remote credential filters start at All. Reset the
filter on source change. Loaded credentials take precedence over saved
placeholder records. Unlocking refreshes the selected account while retaining
its matching selection. Initial embedded previews are off; refresh keeps the
view's later toggle. The Files slot uses rclone's `WorkspaceUnlockView` for locked
locations. It validates passwords off-thread and publishes only while current.

## Persistent feature controls

Enable hard dependencies first. Refuse disabling a dependency with enabled
dependents. Import errors and missing requirements stay visible but unavailable.
`FEATURE_GROUP` groups toggles while keeping IDs, per-engine configuration and
type ownership. Books & Comics groups separate engines; Comics requires Images,
FUSE and Plex require rclone, and YouTube can use rclone optionally.

Disabling hides retained pages and removes future type resolution, bindings and
workflow offers. Existing jobs finish with their owners. Re-enabling restores
the bindings and type precedence. Failed enable rolls back activation state;
initializer side effects remain feature-owned. Save explicit choices as sparse
overrides. [Preferences](configuration-and-data.md)

Features that live outside this repository import `features.contributions`, a
stable alias of `feature_registry.contributions`, and may use
`services.personal_paths`. Keep both import paths when moving the registry or
services.

For a registry change, run `python3 dev.py test desktop test_feature_registry.py`
and check dependency order, disabled contributions and restored type ownership.
[Runtime ownership](feature-infrastructure.md#registry-runtime-ownership)
