# Application extension points

Register lazy, owner-scoped declarations through [Feature](features.md#unified-feature-declarations).

| Add | Declaration |
| --- | --- |
| Workflow | `WorkflowContribution` with stable ID and lazy handler. `desktop.shell.actions.execute_action()` passes data/parent. Workflow handlers own confirmation and refresh. Destructive callbacks use host confirmation. |
| Standalone page | `PageContribution` with unique ID and parent-aware factory. `navigation_icon` opts into rail and focus chooser. `launch_description` overrides the card description. |
| Folder source | `LocalFolderSourceContribution` or `RemoteFolderSourceContribution`. Keep provider context opaque. [Folder scope](features.md#remote-folder-source-context) |
| Folder actions | `FolderFeatureContribution` with worker-safe detector/actions and optional GUI factory. Opt into private sources only with backend-aware handlers. |
| Document opener | `DocumentLauncherContribution` with stable editor ID, icon, Open and optional New. Publish `document_editor_id` and `document_editor_name` on the retained window. [Close contract](document-storage.md#independent-text-documents) |

## Debug

Use `DebugActionContribution` for feature actions. The core Debug page renders
them and dispatches contributed workflows. Its own Open File Browser action
starts a standalone browser. System Tools keeps its PowerShell repair commands
feature-owned and reports console startup after UAC.

## Feature settings

Declare `SettingsContribution` with a unique `settings_id`, lazy widget factory
or `config_files`. Use `scope='personal'` for user settings and `config_scope`
if the files belong to a different scope. The scope host groups INIs, preserves
dirty/close behavior and retains disabled widgets. Put feature defaults in the
owner's `config/config.ini`. Keep legacy key reads when migrating.
[Typed INI conventions](configuration-and-data.md#typed-ini-settings)

For a desktop settings change, follow the feature's registration to its
factory and open it under the declared scope. Test with
`python3 dev.py test desktop test_settings_page.py`. Expect lazy construction,
independent scoped edits and close vetoes for dirty forms. Configuration holds
application INIs; feature defaults are visible even when the feature is
disabled. CommonUtils preserves UTF-8 BOM and newline style, writes atomically
and refuses external-change conflicts.

Each feature has one settings page on both platforms, reached from Settings →
Features: its on/off switch first, then its settings, then a reserved
**Sub-features** area. Desktop builds the page from the feature's
`SettingsContribution` entries (`desktop/settings/feature_settings.py`).
Mobile features must not import the mobile application, so the host owns each
mobile page in `mobile/settings/feature_pages/<feature>.py`, named after the
feature and listed in `SETTINGS_MODULES`; its `settings_controls(app, box)`
adds controls while the feature is on. The **Sub-features** area lists the
feature's [sub-features](features.md#sub-features) with one switch each:
desktop `FeatureSettingsPanel.sub_features` from each `FeatureState.sub_features`,
mobile `feature_pages.sub_features()` from the shipped sub-feature folders. The
[screen index](screens.md#feature-pages-in-settings) lists every mobile feature
page.

## Sub-feature slots

A feature that lets sub-features change its behaviour offers named
`services.sub_features.ExtensionSlot` objects in a portable module of its own.
The sub-feature's `install()` calls `slot.provide('<feature>.<name>', value)`;
the feature reads `slot.values()` or `slot.first()`. The slot installs present,
enabled sub-features on first use and filters out those that are off, using the
states the desktop registry or the mobile app publish. Nothing else in the
feature refers to the sub-feature. `slot.values(include_off=True)` also lists
values of present sub-features that are off; use it only for checks that keep
data whole (a storage move that must not split a folder), never to add
behaviour.

Notes Library's slots are in `features/notes_library/core/extensions.py`:
`document_types` (types it opens, creates and draws on canvases),
`library_settings` (folders that mark a library, and settings another app keeps
in it) and `note_views` (views generated inside notes). With all three empty,
every document opens as what it is stored as.

Validate contribution types before constructing widgets. Action descriptors
specify exactly one callback or workflow. A server source supplies entries to
the shared host. A direct destination also needs a page contribution.

## Portable owner policy

`logistics_build/dev/architecture.json` declares portable modules and recursive packages.
`python3 dev.py architecture` checks direct and literal deferred imports,
including imports of feature and service `ui` packages.
`test_portable_imports.py` imports selected owners in fresh interpreters with Qt,
Toga, host packages and `commonUtils.ui` blocked. Review dependency additions at
the narrowest owner. Presentation-only exceptions, such as LM's desktop Git
preview, apply at their declared call sites.

See the [document storage guard](document-storage.md#enforced-architecture-contract)
for forbidden raw I/O and scoped exceptions. Use commonUtils for reusable
[presentation and persistence](commonutils-integration.md).
