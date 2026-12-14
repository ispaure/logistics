# Logistics host services

Paths below are under `Python/services/`. Keep portable policy importable
without Qt, Toga or the mobile application.

| Change | Owner |
| --- | --- |
| Permission, protection and resume | `{access_policy,protection,session_auth}.py`; [privacy](access-privacy.md) |
| Device-protected keys on mobile | `protected_vault.py` (`ProtectedVault`: rclone credentials and packages, tablet passwords, video progress) |
| Connection credentials without rclone | `connection_credentials.py`; rclone's `session.py` provides the lookup |
| Provider I/O and previews | `documents/`; [document sessions](document-storage.md). Desktop editor hand-offs are in the [UI toolkit](ui-toolkit.md) (`ui_toolkit/qt/documents/opening/`) |
| PDF input and page rasterization | `documents/pdf/` (`document.py:PDFDocument` over the Qt, Apple and Android `backends/`, `limits.py`, `links.py`), shared by the PDF reader, Notebooks, Notes Library and previews |
| Source discovery, exclusions, destructive checks | `folders/` (`managed_folders.py` holds the local, remote and logical `FolderEntry` types; `entries.py` discovers and merges them); the desktop shell owns process-shared indexing (`desktop/shell/folder_indexing.py`) and its source pages (`desktop/pages/workspaces/{sources,source_categories}.py`) |
| Appearance, provisioning or Help | `appearance_palette.py`, `software.py`, `updates.py`; desktop Help guides are `desktop/shell/help_guides.py` |

Services do not import the mobile shell. When a service needs a mobile-only
object, such as `file_source`, the completion refresh calls or the WebView
background painter, it asks `services.mobile_host.host_object(name)`. The
shell provides those objects in `mobile/app/composition/service_hooks.py`,
installed by `mobile/__init__.py`, so they exist whenever the mobile package
is loaded. Two older direct imports remain: `location_cache/sealing.py`
(saved connections) and `documents/history_controls.py` (workspace limits and
imported book libraries).

Desktop connection credentials follow the same idea without the mobile shell.
rclone owns them; `connection_credentials.credentials(context)` answers with
the unlocked settings for a credential context, through the lookup that
`features/rclone/credentials/application_session.py` provides when it loads. Video resume keys derive
from those settings, so the video resume code never imports rclone. No provider means no
credentials are loaded.

`MobilePresentation` injects icons, font binding, previews, favourites and fold
geometry through portable callable protocols. `workflow_host` supplies explicit
host/state aliases. `mobile.app.composition.assembly.composed_workflow` creates one
lazy controller per app, installs declared compatibility names and rejects
competing aliases. Keep mutable state on the controller.
Check `test_workflow_ownership.py`.

`folders.catalog` projects descriptors by logical, physical or mobile name
identity. Credential scope uses full package identity. Availability requires one
available copy; lock requires all copies locked. The caller still owns filtering,
discovery and admission. Providers declare encrypted names. Case-insensitive
exclusions apply whole-name rules to remotes and suffix rules to both.
Check `test_folder_catalog.py` and `test_folder_policy.py`.

`documents.page_visits.PageVisits` owns 100 session-only page visits and retires
Back on successful display. `ui_toolkit.qt.documents.page_transition` overlays the last
painted page during successful turns. `documents.mobile_views.retire_webview`
detaches memory-only views and clears native content before replacement.

Use backend-independent `DocumentProtection` and explicit protected roots.
rclone supplies its own LocalCrypt policy adapter. Run
`python3 dev.py test-owner document-services` for storage, wrapper restrictions,
resume, screen/audio and payload contracts.

For a folder-catalog change, follow desktop `desktop.pages.workspaces.source_categories` or
mobile `folder_hub` from discovered copies to `project_catalog`. Capture two
copies with the same display name and distinct package identities. Run
`python3 dev.py test desktop test_folder_catalog.py` and expect identity,
deduplication and lock state to follow the requested grouping. The stable
physical key drives UI selection restoration. Run `test_folder_sources_ui.py`
for the provider discovery and encrypted-name snapshot handoff.

`personal_paths.get_marc_dropbox_root()` owns the historical Windows B-drive and
home-directory fallback. rclone credential discovery and features that live
outside this repository both use it, so it stays in services.
