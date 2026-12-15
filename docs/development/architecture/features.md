# Feature organization and lifecycle

## Where new code belongs

Use `Python/features/<id>/` for lightweight registration, topic folders,
`config/`, `desktop/` and optional `mobile/` with its own manifest. Keep the
stable ID. Put audience guides in `docs/features/<owner>/`; package README and
`user_docs/index.md` are compatibility links. [Documentation hierarchy](../documentation/documentation-hierarchy.md)

## Feature folder layout

Every feature root looks the same and holds only these standard entries, so a
coder knows what each root file is at a glance. Everything specific to the
feature lives in a topic folder named for what it is:

| Root entry | Holds |
| --- | --- |
| `__init__.py` | `FEATURE_DESCRIPTION`, optional `FEATURE_GROUP` and `register()` (below) |
| `declaration.py` | What the feature declares to the app, with the callbacks it binds (below) |
| `__main__.py` | Only for a feature that also runs as its own program (`python -m features.system_tools.subfeatures.bulk_rename`) |
| `mobile_sources.json` | The files the mobile app ships for this feature |
| `README.md` | A short link to the feature's guides in `docs/features/<owner>/` |
| `config/` | Packaged defaults and configuration logic (below) |
| `desktop/` | Qt glue that no topic owns: the page or window shell, host registration and settings screens |
| `mobile/` | Toga glue that no topic owns, shipped through `mobile_sources.json` |
| `tests/` | The feature's own tests: `tests/desktop/` (run by the desktop suite) and `tests/mobile/` (run by the mobile host suite), [described below](#feature-tests) |
| `user_docs/` | The in-app help link, where present |
| `assets/` | Packaged web assets, only when the whole feature shares them |
| `subfeatures/` | Optional parts with their own on/off switch, one folder each, [described below](#sub-features) |
| `<topic>/` | Everything else: portable logic at the topic root, its Qt UI in `<topic>/desktop/`, its Toga UI in `<topic>/mobile/`, and the data files (CSV, `keymaps.ini`, HTML/JS) the topic uses |

A small feature has one or two topic folders, such as Minecraft's `servers/` or
Dropbox's `accounts/` and `conflicts/`. Avoid a vague catch-all like `core/`
unless it is genuinely the feature's central model, as Notes Library's is.
`desktop_*.py` modules are desktop-only services without widgets; they belong
in their topic's `desktop/` folder.

`config/` holds the feature's packaged defaults (`config.ini`, Blender's `config-<version>.ini`) and its configuration logic: `settings.py` (or precisely named modules) for settings keys, defaults, validation and reading or writing them, and any configuration files the feature keeps in folders or documents it opens (Notes Library's `config/library_folder.py` owns `.noteslibrary`, Reading's `config/comic_library_folders.py` reads a folder's `remoteConfig.ini`, rclone's `config/rclone_conf.py` owns rclone's `.conf` files). Settings screens stay in `desktop/` and `mobile/`. Personal overrides keep the name without `config/` (`configuration/features/<id>/config.ini`).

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

## Sub-features

A sub-feature is a part of a feature that people can turn on or off on its
own, or that the project can drop by deleting one folder, such as a format
defined by another product. It lives in `features/<feature>/subfeatures/<name>/`,
next to an empty `subfeatures/__init__.py`, and its root follows the same
standard layout as a feature's.

- **Identity.** Its stable id is `<feature>.<name>` (`rclone.fuse`). Its
  `__init__.py` holds `FEATURE_LABEL`, `FEATURE_DESCRIPTION` and `register()`,
  which returns a `Feature` from its `declaration.py` with that id. It declares
  the same contribution types as a feature (pages, workflows, settings, folder
  actions, document launchers, file types and browser bindings).
- **Discovery.** The registry loads each feature's sub-features after the
  features. A folder whose name starts with `_` is skipped, exactly like a
  feature, and a sub-feature that fails to import stays listed with its error.
- **On and off.** A sub-feature always requires its feature: turning the
  feature off turns its sub-features off without changing their own choice,
  and contributions of a sub-feature that is off or absent are never
  registered. Its choice is stored like a feature's: a personal
  `FeatureOverrides` `<id>_bool` entry, and the application default in
  `FeatureDefaults` `disabled_list-str` (`configFile.ini`). It is on unless the
  packaged defaults list it there. Mobile stores the device's explicit choices
  in the `sub_features` preference and uses the same packaged default.
- **Plugging into its feature.** A feature never imports its own sub-features
  (`python3 dev.py architecture` enforces this). Where a sub-feature changes
  how its feature behaves, the feature offers a `services.sub_features.ExtensionSlot`
  and the sub-feature's `install()` fills it. A slot installs each present,
  enabled sub-feature the first time it is asked, on both platforms, and skips
  the values of one that is off, so the feature works with any sub-feature
  absent or off. A sub-feature may import its own feature.
- **Settings.** Its switch appears under **Sub-features** on its feature's page
  in Settings → Features, on desktop and mobile, with ↶ (desktop) or
  **Use default** (mobile) while a choice is stored. Its settings appear on the
  same page while it is on. Packaged defaults in its `config/` keep the
  personal name `features/<feature>/subfeatures/<name>/<file>.ini`.
- **Tests and packaging.** Its tests sit in its own `tests/desktop/` and
  `tests/mobile/` and run with the suites of its platform; they belong to the
  feature's owner. On mobile it ships through its own `mobile_sources.json`;
  an underscored sub-feature is not staged.

To turn a feature into a sub-feature, or to bundle features, add the id change
to `RENAMED_FEATURES` in `feature_registry/migrations.py` under a new
migration id. On the next start each person's stored choice moves to the new
id (personal `FeatureOverrides`) and the application default list names the new
id; each migration runs once, so a bundle may keep the old feature's id.
When several features merge into one (`books`, `comics` and `pdf` →
`reading`), list each old id against the new one; a feature that others join
keeps its id by listing itself (`'video': 'video'`). The merged feature stays
on if any former part was on, for personal choices and the application default
list alike; the mobile catalogue applies the same rule to its stored list
(`services.mobile_features.MERGED_FEATURES`).

| Feature | Sub-features (id) | Default | Guide |
| --- | --- | --- | --- |
| Notes Library | `notes_library.obsidian_compat` | On | [Compatibility](../../features/notes_library/obsidian_compat.md) |
| Reading | `reading.calibre` (formerly the `calibre` feature) | On | [Calibre](../../features/calibre/development/development.md) |
| rclone | `rclone.fuse` (formerly the `fuse` feature) | Off | [FUSE mounts](../../features/rclone/development/fuse.md) |
| System Tools | `system_tools.maintenance` (formerly `system_tools`), `system_tools.file_tools` (formerly `file_tools`), `system_tools.bulk_rename` (formerly `bulk_rename`) | On | [System Tools development](../../features/system_tools/development/development.md) |

## Feature tests

A feature's tests sit beside its code. `tests/desktop/` runs with the desktop
suite in the root `.venv`; `tests/mobile/` runs with the mobile host suite in
`mobile_build/.venv`. A large feature mirrors its topic folders inside each
(`rclone/tests/desktop/localcrypt/`, `notes_library/tests/mobile/canvas/`), and
data files such as fixtures, JavaScript drivers and probes stay next to the
test that reads them. Notebooks keeps its device probes and corpus tools in
`tests/desktop/validation/`.

`tests/` and `tests/desktop/` are packages (`features.<id>.tests.desktop`);
`tests/mobile/` folders have no `__init__.py`, like the rest of the mobile host
suite. Tests may import their own feature, other features and the hosts. The
[architecture boundaries](../testing/runner-reference.md#test-folders) apply
to product code only, and `mobile_sources.json` may never list a test folder,
so tests never ship in the app.

Tests that do not belong to one feature stay in the central suites, grouped by
owner. See [test folders](../testing/runner-reference.md#test-folders).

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

## Settings pages

Each feature has one page under Settings → Features on each platform: its
switch, its settings while it is on, then its sub-features' switches. Its
settings are found in one place per platform:

| Platform | Where | Built by |
| --- | --- | --- |
| Desktop | `features/<id>/desktop/settings_page.py` (a sub-feature's: `subfeatures/<name>/desktop/settings_page.py`) | `create_settings` (or `create_<name>_settings`) in `declaration.py` imports it lazily for a `SettingsContribution`; the declaration builds no widgets itself |
| Mobile | `mobile/settings/feature_pages/<id>.py` with `settings_controls(app, box)`, listed in `SETTINGS_MODULES` | `mobile/settings/feature_pages/pages.py:feature_page` |

A section that is only an INI file declares `config_files` and needs no module:
the host builds its editor. Mobile pages stay in the host because they use its
settings form kit (`mobile/settings/forms.py`), and Reading's page its reader
sections; mobile features must not import the mobile application. A mobile
page may mount a section the feature owns when that section needs nothing from
the host (Image Tools' `mobile/burst_camera.py:settings_controls`, LM Chat's
`mobile/chat_settings.py:ChatSettingsPanel`). A sub-feature's settings belong
on its feature's page, after the feature's own. `test_settings_pages.py`
checks these rules and the [screen index](screens.md) lists every page.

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
type ownership; no shipped feature uses it now that Books, Comics and PDF are
the one Reading feature. Reading requires Images, Plex requires rclone (as
does its `rclone.fuse` sub-feature), and YouTube can use rclone optionally.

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
