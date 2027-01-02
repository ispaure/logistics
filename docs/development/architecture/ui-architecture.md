# Screen and panel ownership

## Find a screen by its visible name

The [screen index](screens.md) lists every page, Settings section, route and
dialog with the file that builds it. Start with the label in the table below.
If it appears in more than one place, find its registration or host first,
then follow the factory to the widget, window or renderer. Source paths below are relative to `Python/`. Test names can be
passed to `python3 dev.py test desktop`, `mobile` or `shared` as indicated.

Keep cross-feature navigation, window lifetime and registration projection in
`desktop/` and `mobile/`. Keep feature panels, controllers and assets with
their feature, using `features/<owner>/ui/` for Qt and
`features/<owner>/mobile/` for native mobile. The host supplies capabilities such as artwork, provider access and navigation
through the adapter. Portable services own behavior and data. Reusable controls
belong under the appropriate toolkit in commonUtils.

### Desktop

The desktop shell groups its code by what you see:

| Package | Holds |
| --- | --- |
| `desktop/shell/` | Main window, sidebar rail, landing, header menus, launch catalog, fullscreen, shortcuts, updates, Help entry points and process-wide services (indexing, narration output) |
| `desktop/browser/` | File Browser window and its drags, drops, moves, copies, exports, header commands and location rows |
| `desktop/documents/` | Documents hosted in the main window (`workspace.py`), and favourites and recent (`catalog.py`) |
| `desktop/notifications/` | Application notices (`routing.py`) and transfer outcome delivery |
| `desktop/pages/` | Core pages: Workspaces (`workspaces/`), Workspace actions (`workspace_actions.py`, the operation tabs) and Debug |
| `desktop/settings/` | The Settings page (`page.py`), its standalone window (`window.py`) and one module per sidebar section: feature pages (`feature_settings.py`), Connections (`connections.py`) and Reset (`reset.py`) among them |

`desktop/shell/main_window.py:CORE_TABS` mounts the core pages.
`desktop/shell/launch_catalog.py:LaunchCatalog` projects enabled
`PageContribution` declarations into `desktop/shell/landing.py` and
`desktop/shell/sidebar.py:DestinationRail`. For a contributed label, search for its
declaration in the feature and follow the lazy factory. Keep the reserved
`DestinationRail.tools_menu` and its Misc icon for future nested destinations. The same page can be
shown in a standalone window; the chooser and rail are shell presentation.

Document panes record a new file identity when the document becomes ready.
Location notifications refresh presentation only. Catalog changes notify
visible Home, chooser and saved-data views. Hidden launch pages reload on
show and respond immediately to credential revocation. Cover this sequence in
`test_landing_appearance.py` and `test_saved_data_settings.py`.

Settings registers its categories at startup and builds a panel on first
use. Select a requested category before revealing the page so a direct link
does not construct Appearance. The About panel scans license notices on a
worker and applies the latest search when the result arrives.

Desktop settings search in `desktop/settings/search.py` matches visible titles
and topic names without building panels. Keep the stored category keys stable
for direct links. Each General page owns its sections of the original INI.
`SectionEditor` checks the selected sections in each layer before accepting
unrelated changes to the same file. A change to an edited section still
requires a reload. Snow and clipboard choices save immediately. The personal
reset reloads personal forms and leaves software drafts intact.

Appearance creates the Fonts form on first visit and validates all its
style fields on save. The pickers share one list of families per font database.
The code font picker checks fixed pitch in short batches after focus. Opening
it early completes the list. A font database change invalidates both lists.

The shell creates the File Browser workspace on Home. If Home stays visible,
it prepares unbound controls after a short delay. Opening a location starts
the directory listing and extension setup. A supplied location can be the
first view. Standalone browsers still open immediately.
The Logistics menu reads one feature snapshot per opening and populates its
submenus on demand.

| Visible label or entry point | Current owner and next edit point | Desktop check |
| --- | --- | --- |
| Home, File Browser | `desktop/shell/{landing,sidebar}.py`, `desktop/browser/file_browser.py`; core entries in `LaunchCatalog.CORE` | `test_main_window_navigation.py`, `test_file_browser_window.py` |
| Workspaces → Sources, Info, Actions; Bulk Rename | `desktop/pages/workspaces/{page,panes,controller}.py` mount provider and action contributions; `desktop/pages/workspace_actions.py` (Workspace actions) hosts the running operations and the `bulk_rename` feature (`features/bulk_rename/desktop/`) owns the rename UI | `test_folder_sources_ui.py`, `test_main_window_navigation.py` |
| New / Open Document, Read & edit, Open Documents | `desktop/shell/landing.py:DocumentChooser` and the rail use `catalog.py:document_launchers` (built-in Markdown and registered `DocumentLauncherContribution` entries). `desktop/documents/workspace.py` owns retained docks; the selected feature owns the document and its controls | `test_document_launchers.py`, `test_document_hosting.py` |
| Settings sidebar: General (Appearance, Workspaces & menus, File browser, File indexing, Page turning, Privacy & Security, Updates, Advanced), Features (a checkable row per feature), then Connections (Cloud credentials, Servers, reMarkable tabs; shown with rclone/Notebooks), About and a red Reset (Settings, Cache & history tabs) | `desktop/settings/page.py:SettingsPage.GROUPS` → `desktop/settings/{appearance,configuration,feature_settings,connections,reset}.py`. Sidebar checkboxes and each feature page's **Enabled** switch both call `SettingsPage.set_feature`, which uses `registry.set_feature_enabled` (or `set_feature_default` in software scope). `FeatureSettingsPanel` shows ↶ while `registry.feature_overrides()` holds the feature and keeps a hidden `sub_features` area for future sub-features. A registered `SettingsContribution` owns its feature widget and scope | `test_settings_page.py`, `test_feature_overrides.py` |
| Logistics → Tool Settings; Help / Guides | `desktop/shell/header_menus.py` routes to `SettingsPage.show_feature` or `desktop/shell/help_guides.py:open_guide` | `test_settings_page.py`, `test_documentation_viewer.py` |
| IDE, Links, Smart Home | `features/{ide,links,smart_home}/desktop/page.py`; each declares its page in `declaration.py` | `test_ide.py`, `test_smart_home.py`, `test_main_window_navigation.py` |
| Git; Git preferences | `features/git/declaration.py:declare` → `desktop/page.py:GitPage` or `desktop/settings_page.py:GitPreferencesPanel` | `test_git_ui_actions.py`, `test_git_preferences.py` |
| Blender → Settings → Presets | `features/blender/desktop/settings_page.py:BlenderSettings` mounts `desktop/page.py:BlenderPage` in settings mode; `desktop/addon_panels.py` presents preset add-ons and `addons/ui/page.py` owns the Addon Library | `test_blender_page.py`, `test_blender_settings.py` |
| Aviation Tools → Aircraft / Airports | `features/aviation_tools/declaration.py:declare` → `desktop/page.py:AviationToolsPage.open_tool` → `desktop/dataset_browser.py:DatasetBrowser` | `test_aviation_tools.py` |
| Workspaces → Cloud → Pull; transfer progress and credential packages | rclone contributes actions and views. Follow the [transfer path](../../features/rclone/development/transfers.md#find-desktop-transfer-controls) to `features/rclone/transfers/desktop/progress.py`; package controls live in `features/rclone/credentials/desktop/panels.py` | `test_transfer_adapters.py` |
| Markdown, Notebook (.rmdoc), Notes Library | Markdown enters via `ui_toolkit/qt/documents/markdown/window.py` and commonUtils `ui/markdown/window.py`. Notebook enters via `ui_toolkit/qt/documents/opening/notebooks.py` → `features/notebooks/desktop/canvas_page.py:CanvasPage` (Qt WebEngine and feature `assets/`). Notes Library uses `features/notes_library/desktop/{page,document,dataview}.py` (Qt and isolated script worker) | `test_document_launchers.py`, `test_notes_library_desktop.py` |
| EPUB Reader, Comic Reader, PDF Reader | `features/{books,comics,pdf}/desktop/reader.py` (comics opens through `desktop/reader_opening.py`). Desktop EPUB uses Qt rich text | `test_books_reader.py`, `test_comic_reader.py`, `test_pdf_reader.py` |
| Video Player → Subtitles | `features/video/playback/desktop/player.py` mounts `desktop/chrome.py` and delegates the subtitle dialog to `desktop/panels.py` | `test_video_player.py` |
| Open in Text Editor, Save As…, Find…, Replace… | `features/text_editor/declaration.py` opens `desktop/service.py` and `desktop/window.py`; `desktop/file_operations.py` owns saving and `desktop/editing.py` owns search and replacement | `test_text_editor.py`, `test_text_editor_extensions.py` |
| Image Viewer, Archives, LM Chat | Image routes start in `features/images/declaration.py` and mount `desktop/viewer.py`. Archives and LM Chat declare routes in their `declaration.py`, then mount `features/archives/desktop/{page,browser,window}.py` and `features/lm/desktop/{page,conversation_view}.py` | `test_document_launchers.py`, `test_lm_appearance.py` |

### Mobile

`mobile/app/navigation.py:DESTINATION_ITEMS` maps visible tab names to IDs
(`Workspaces` is `files`). `mobile/app/screen_switching.py:select_destination` dispatches
through `mobile/app/routes.py` and `mobile/documents/workspace_navigation.py`. Native shell layout,
retained stacks and Back behavior belong to the host. Mobile Settings has
its own lazy category declarations in `mobile/settings/categories.py`.

| Visible label or entry point | Current owner and next edit point | Mobile check |
| --- | --- | --- |
| Home, Documents | `mobile/hubs/{home,documents_hub,controls}.py`; `mobile/hubs/screens.py` retains sessions and reopen | `test_navigation.py`, `test_document_navigation.py` |
| Workspaces, browser heading, drawer | `mobile/workspaces/screen.py`, `mobile/files/{browser_location,drawer}.py`; `mobile/workspaces/folder_actions.py` owns discovery and workflows | `test_workspace_navigation.py`, `test_files_ui.py` |
| Workspaces → item menu → Move… or selected-items toolbar → Move… | `mobile/files/manager/item_actions.py` and `selection.py` → `text-destination` → `mobile/documents/pickers/destination_form.py:DestinationForm.build_destination_form` → `mobile/documents/pickers/editor_picker/picker.py:EditorPicker.show_move_destination`, then `editor_picker/destination_actions.py` `complete_move` and `complete_selected_move` | `test_destination_workflows.py`, `test_document_mutations.py` |
| Home → New Document, Workspaces file browsing and editor Save As | `mobile/hubs/home.py` offers New, `mobile/documents/choices.py` selects formats, and `mobile/files/manager/item_actions.py` handles browser opens. `mobile/documents/pickers/destination_form.py` and the `mobile/documents/pickers/editor_picker/` package own the New/Open/Save As form and state | `test_document_navigation.py`, `test_storage_reader_opening.py` |
| Settings → Appearance (with Markdown and Text sections), App, Privacy & Security, Workspaces, Help | `mobile/settings/{appearance,app,privacy_security,workspaces,help,text,epub}.py`. Accent, audio and trusted Wi-Fi have sibling modules; EPUB Reader reuses its Settings form | `test_settings_navigation.py`, `test_settings_ui.py` |
| Settings → Features → a feature, Read aloud | `mobile/settings/feature_pages/pages.py` lists features and pushes `settings-feature`: the switch first, then `mobile/settings/feature_pages/<feature>.py:settings_controls` while the feature is on, then the reserved `SUB_FEATURES` area. Feature pages are host-owned because mobile features must not import the mobile application | `test_settings_ui.py`, `test_mobile_features.py` |
| Settings → Connections, Reset, About | `mobile/settings/connections.py` stacks rclone, SMB, reMarkable and iOS External Storage. `SettingsCategories` mounts history reset controls and delegates About to `help.py` | `test_settings_ui.py`, `test_connection_settings.py` |
| Settings → Help → Mobile documentation; Saved files | `mobile/settings/documentation.py` (built on commonUtils `ui/native/markdown.py:MarkdownWikiView`), `mobile/settings/saved_files.py` | `test_documentation_ui.py`, `test_saved_files.py` |
| Cloud credential packages and unlock; Workspaces → Transfers | `features/rclone/mobile/{cloud_ui,credential_panels}.py`; `mobile/workspaces/transfer_status.py` mounts the shortcut to `features/rclone/transfers/mobile/{ui,review_ui,surface,native_fallback}.py`. `transfers/assets/surface.{html,css,js}` supplies the offline WebView | `test_credential_packages.py`, `test_mirror_ui.py`, `test_transfer_feedback.py` |
| Chat → Model & server settings, Conversations | `features/lm/mobile/chat_screen.py:ChatUI` → `chat_settings.py:ChatSettingsPanel`; `presentation.py` owns the embedded transcript, `laptop.py` the server connection UI | `test_chat_ui.py`, `test_chat_dom.py` |
| Documents → Libraries → Notes; Markdown | `mobile/hubs/documents_hub.py` → `mobile/libraries/notes_discovery.py` → `features/notes_library/{browser/mobile/browser,panels/mobile/panels,document/mobile/documents,editors/mobile/markdown}.py`. Host capabilities are composed in `mobile/app/composition/notes.py:notes_host`; shared Markdown authoring is in `services/documents/authoring/markdown_editor.py` | `test_notes_library.py`, `test_markdown_library_workflow.py` |
| Notes → New Document or Files drawer → New document → Choose location | `features/notes_library/file_commands/mobile/forms.py:LibraryFileForms.name_document` (`notes-new`) → `choose_location` (`notes-new-location`) → `destination.py:LibraryDestination` and `mobile/documents/pickers/destination_controls.py:FolderDestinationPanel` | `test_notes_library_panels.py`, `test_markdown_library_workflow.py` |
| Notes → Files drawer → file actions → Move… | `features/notes_library/file_commands/mobile/actions.py:FileActions.file_actions` → `notes-move` → `move_picker` → `LibraryDestination` and `FolderDestinationPanel`. `entries.py:EntryCommands.move_entry_to` handles the move | `test_notes_library_panels.py`, `test_notes_library_modes.py` |
| Destination location, status, Move here, Create here, Cancel, Back to name | `mobile/documents/pickers/destination_controls.py` builds retained controls used by Notes and Workspaces. Typography and spacing come from `mobile/ui/metrics.py`. Semantic colors come from `mobile/ui/appearance/surfaces.py` and `services/appearance_palette.py` | `test_notes_library_panels.py`, `test_destination_workflows.py`, `test_appearance.py` |
| PDF opened from a file or provider; Contents / Search | `mobile/documents/providers/opening.py` → `mobile/documents/providers/view.py` supplies host artwork to `features/reading/pdf/reader/mobile/canvas.py`; `contents.py` and `search.py` own dialogs, `continuous.py` and `scroll_script.py` the continuous WebView | `test_pdf_reader.py`, `test_pdf_scroll.py` |
| Books & Comics → Refresh / Import…; EPUB and comic readers | `mobile/reading/{library_reader_controls,reader_sessions}.py` mounts `features/reading/library/mobile/{catalog_panel,catalog}.py`. EPUB content uses `features/reading/mobile/{content,provider_reader,text_reader}.py`; comics use `features/reading/comics/reader/mobile/reader_controller.py` | `test_library_catalog.py`, `test_reader_cohesion.py` |
| Notebook → Layers | `features/notebooks/documents/mobile/workspace.py:open_notebook` mounts `features/notebooks/mobile/panel.py:NotebookPanel`. `surface.py` loads the shared canvas and `features/notebooks/ink/assets/mobile.js` owns the Layers sheet | `test_notebook_panel.py`, `test_notebook_native_tools.py`, `test_navigation.py` |
| Text Editor → View document, Find and replace…, Formatted editing, Source editing, Save As… | `features/text_editor/editing/mobile/editor_view.py:TextEditorView` owns the controls. `mobile/documents/managed.py:show_preview` and `mobile/ui/markdown_preview.py` mount the Markdown WebView; `mobile/documents/pickers/editor_picker/saving.py` owns Save As | `test_markdown_editor.py`, `test_editor_picker.py` |
| Video Player → Subtitles and audio…, Current folder… | `mobile/documents/sources.py` routes to `features/video/playback/mobile/player.py:open_video`. The native controls live in the feature's `mobile/ios/PlaybackControls.m` and `mobile/android/io/github/ispaure/logistics/video/PlaybackControls.java` | `test_video_player.py`; native `video_ui_probe.py` |

For a label outside these routes, use the [feature catalog](../../features/features.md)
and the [extension points](extension-points.md) to find its declaration. For
provider opens, follow [provider to reader](document-storage.md#trace-a-mobile-provider-reader).
For new mobile Python or embedded assets, update the owning
`mobile_sources.json` and run `test_mobile_packaging.py` (desktop) and
`test_packaged_startup.py` (mobile).

`mobile/reading/speech_overlay.py:SpeechOverlay` mounts anchored and modal overlays.
The feature or browser builder owns the contents and the dismissal callback.
Notes builds its Files and Links drawers and file-action choice in `drawers.py`.
`mobile/documents/pickers/destination_controls.py:drawer_prompt_content` supplies the shared text and
button treatment for that choice. Native alerts are rendered by `services/mobile_prompts.py`.

## Try the lookup on each platform

| Platform | Kind | Start at the visible control and follow its owner |
| --- | --- | --- |
| Desktop | Feature panel | **Aviation Tools → Aircraft / Airports**: find its page declaration, then `AviationToolsPage.open_tool` and `DatasetBrowser`. `test_aviation_tools.py` checks popup reuse. |
| Desktop | Shell screen | **Workspaces → Sources / Info / Actions**: find the core page in `MainWindow`, then follow `WorkspacesPage` and the controller. `test_folder_sources_ui.py` checks source selection and contributions. |
| Desktop | Shared widget | **Cancel** in a Cloud transfer: follow the rclone progress adapter to commonUtils `ui/tasks/process_progress.py:ProcessProgressWindow`. Run shared `test_process_progress.py` for cancellation and close behavior. |
| Mobile | Feature panel | **Chat → Model & server settings**: find the action in `ChatUI` and its form in `ChatSettingsPanel`. `test_chat_ui.py` and native `chat_settings_probe.py` exercise the panel and return path. |
| Mobile | Shell screen | **Workspaces**: follow the `files` destination to `WorkspacesScreen` and the frame in `mobile/documents/workspace_frame.py`. `test_workspace_navigation.py` checks retained browsing and Back. |
| Mobile | Shared widget | **API key (session only)** in Chat settings: follow `ChatSettingsPanel` to commonUtils `ui/native/password_input.py:PasswordInput`, also used by the mobile credential forms. Run shared `test_native_password_input.py` for the control contract. |

For **Workspaces → Cloud → Pull** on desktop, **Confirm Pull…** is in
`features/rclone/transfers/desktop/review.py:ReviewDialog`. Follow the
[desktop transfer controls](../../features/rclone/development/transfers.md#find-desktop-transfer-controls)
to the Qt window and run `test_rclone_review.py` and `test_rclone_progress.py`.
On mobile, **Open transfers** (`mobile/workspaces/transfer_status.py:SyncButton`) calls
`MirrorUI.show_transfers` in `features/rclone/transfers/mobile/transfers_screen.py`.
`TransferSurface` renders **Stop transfer** and **Continue browsing** through
`transfers/assets/surface.js`. `NativeTransferFallback` presents the same
actions. `test_native_transfer_service.py` covers renderer recovery and the
managed `rclone-transfer` probe checks WebView layout at larger text sizes.

## Add or change a Settings panel

1. Add a visibly named mobile module in `mobile/settings/` and reuse `forms.py`.
   Register its lazy factory, icon and feature gates in `categories.py`.
   `SettingsNavigation` retains the page per window. Category titles are route
   IDs, so check callers and restored selection when renaming. On a wide Back,
   `routes.py:prepare_settings_sidebar` hands the one sidebar to the revealed
   page through commonUtils `PersistentSidebar.prepare_return`; while it is
   `returning`, `SettingsNavigation.reflow` keeps the sidebar there and fits
   that page, even though the route stack lists the outgoing page until the
   pop ends. On a push, `routes.py:settle_settings_push` shows the page's bar
   and applies its native layout (`layout_now`) before returning, so UIKit's
   first frame of the new page is already beside the sidebar at full width.
   On an unfolded Duo in portrait, the sidebar retains its measured overview
   top beside the pushed page. The detail page uses its own native inset.
2. Put defaults/validation in `mobile/app/preference_schema.py`, persistence/migrations in
   `mobile/app/preferences.py`, and register new mobile files in the owning source manifest.
   Give every control with a default the shared ↶: `switch_row(..., key=...)` for a
   switch, `forms.resettable(app, control, key, title=...)` for a choice, number or
   slider (`value=` converts a stored key to what the control shows). It resets
   through the control's own `on_change` handler; `test_settings_ui.py` fails for a
   Settings control without one. Desktop instant-save settings use commonUtils
   `ui/settings/forms.py:reset_button`. Put text, number and choice fields in a grouped
   row (`group_rows`, `connection_group` or a presented section): the group frames them,
   so they show no outline of their own on iOS.
3. Add desktop application panels in `desktop/settings/` and wire `SettingsPage`.
   Feature panels use [SettingsContribution](extension-points.md#feature-settings).
   Preserve scope, close vetoes and the `CommonUtilsPanel` alias. Lay out
   labelled rows with commonUtils `ui/settings/forms.py:settings_form`, not a
   bare `QFormLayout`; store-backed panels use `LayeredSettingsEditor`.
4. Run `python3 dev.py test mobile 'test_settings*.py'`,
   `python3 dev.py test desktop test_settings_page.py` or
   `python3 dev.py test desktop test_mobile_packaging.py` for the affected panel
   and manifest. Check native focus, layout and gestures separately.

## Appearance and shared control edit points

| Change | Owner and default |
| --- | --- |
| Qt light/dark palette, native buttons and scrolling | commonUtils `ui/appearance/theme.py`: opt-in Slate uses Qt Fusion, a palette and a shared stylesheet. Buttons and padding use that stylesheet; native scrollbars inherit the Qt style. |
| Qt interface, browser, reading and code fonts | commonUtils `ui/appearance/styling.py:STYLE_FIELDS` supplies families and sizes. An empty family selects the runtime font for the role. `typography.py:point_size` adapts the 96-DPI reference to the display. |
| Mobile semantic colors and native controls | `services/skins/slate.py` defines the default light and dark color roles. `services/appearance_palette.py` resolves accents, and `mobile/ui/{palette,appearance}.py` maps roles to UIKit and Android. Native scroll views keep platform behavior unless a route owns an override. |
| Media appearance | `services/skins/media.py` supplies the role-specific treatment and change subscription. Use `ui_toolkit/qt/media_appearance.py` for Qt viewports and covers, `services/documents/raster/mobile/presentation.py` for native mobile images, and `services/skins/web.py` for DOM and canvas presentation. Use the thumbnail role for previews, image for full-size artwork and video for frame output. Keep decoding, source bytes, markup and export outside these adapters. |
| Mobile text size, button dimensions and forms | `mobile/app/preference_schema.py` sets saved text sizes; `mobile/ui/metrics.py` sets native text roles and exposes the touch target from commonUtils `ui/native/presentation.py` and the named control sizes from `services/mobile_sizes.py`: `BUTTON_HEIGHT` (48, the touch target) for page, form and settings controls, `COMPACT_BUTTON_HEIGHT` (44) for reader strips and dense Notes panels, `ROW_GAP` (8) and `SECTION_GAP` (16). Feature screens import `services/mobile_sizes.py` directly; use these names instead of new height or gap numbers. `mobile/reading/font_scaling.py` applies saved reader sizes. `mobile/settings/forms.py` supplies Logistics row styles and delegates fitting to commonUtils `ui/native/forms.py`. |
| Progress, cancellation and status | commonUtils `ui/tasks/operation_progress.py` handles worker-driven desktop actions, including dialogs such as comic encryption. Panel footers, LM Chat's included, are `ui/appearance/status_line.py:StatusFooter` rows rather than a `QStatusBar`. Panels with their own worker (Git) add the same footer bar with `ui/appearance/status_line.py:StatusFooter.add_activity`; do not build a separate `QProgressBar`. `ui/tasks/process_progress.py:ProcessProgressWindow` owns the process dialog and Cancel/Close behavior. Logistics `features/rclone/transfers/desktop/progress.py:transfer_presentation` owns rclone metrics and dry-run labels. Mobile transfer uses its own review and progress model with WebView and native presentations. |
| Mobile busy strips and spinners | `services/mobile_busy.py` builds every mobile progress strip (`busy_bar`, one height and margin) and small spinner (`busy_spinner`, `busy_row`). Mobile hosts and feature screens both import it; commonUtils `ui/native/page_loading.py` keeps the in-article page-loading row and `mobile/ui/loading_progress.py` its reading percentages. |
| Mobile document status wording | `services/documents/status_text.py` holds the save-state phrases ("Unsaved changes", "Recovered draft", "Session only", "Saved on this device") and their short badges for Workspaces rows, editor footers, private readers and the notebook protocol. |
| Desktop menus and shortcuts | `ui_toolkit/qt/menus/commands.py:CommandMenus` builds the menu bar from `Command` lists for the PDF reader, image viewer, video player, Notes, books and comics (`ui_toolkit/qt/menus/reader_menus.py:ReaderCommandMenus` adds File/Edit/View/Navigate and Open recent), the text editor (keyed, configurable actions adopted with `adopt_action`), notebooks and LM Chat. `adopt_menu_bar` moves a window built in commonUtils (the Markdown window) onto it without changing its entries. IDE and Git still build their own menus in `features/{ide,git}/desktop/menus.py`. |
| Desktop spacing | commonUtils `ui/appearance/spacing.py` names the gaps and margins (`TIGHT`, `NORMAL`, `GROUP`, `SECTION`…). The sidebar, landing page, video chrome, LM Chat layout and Git changes/history panels use the names; other panels still pass numbers, and values off the scale stay literal. Reader chrome sizes stay in `ui/readers/layout.py:READER_LAYOUT`. |
| Desktop side panes | commonUtils `ui/pyside/side_pane.py:fit_splitter_side`/`fit_dock_side` keep a side column at the width its own controls need until it is dragged, then keep the dragged logical pixels (double-click the divider to go back). Logistics `ui_toolkit/qt/pane_widths.py:fit_side`/`fit_dock` bind them to one store, `state/pane-widths.json` beside the preferences. Users: Workspaces sources (`workspaces.sources`, the Local Dropbox / Rclone Copies / On This Computer row), Notes Library (`notes_library.side`), Bulk Rename folders, IDE file tree (`ide.browser`; the saved `splitter` layout entry is still written but no longer restored), LM Chat conversations, Git navigation, the book reader sidebar and Blender presets. Give a new side column a natural-width callable and a key rather than fixed `setSizes` shares. |
| Desktop questions and error boxes | `ui_toolkit/qt/prompts.py`: `ask_to_save` (Save / Discard / Cancel, or Discard / Cancel when saving failed), `confirm` (Yes / No), `confirm_replace` and `show_error`/`show_info`. Cancel or No is always the default button. Document windows, Notes, notebooks, the text editor, IDE, LM Chat and comic metadata use it; mobile uses `services/mobile_prompts.py`. |
| Desktop icons | commonUtils `ui/appearance/icons.py:painted_icon`/`set_painted_icon` renders every painted glyph; `ui/readers/reader_chrome.py:ReaderIcon` is the base painter. Feature glyph sets subclass it: video `features/video/desktop/icons.py`, LM Chat `features/lm/desktop/icons.py`, Git `features/git/desktop/chrome.py`. |
| Web views before their first frame | A new web view is white until its page draws, which flashed while a notebook, board, base or Neural view opened in dark mode. On desktop, `ui_toolkit/qt/web_pages.py:match_theme(page, view)` gives the page the window colour before it loads and repaints it when the app's palette changes; call it wherever a `QWebEngineView` gets a page. On mobile, `services/documents/mobile_views.py:document_webview` calls `mobile/ui/appearance/surfaces.py:paint_webview_background`: iOS makes the WKWebView non-opaque over the dynamic window colour, and Android sets the palette's window colour (the active paper color with E Ink) and repaints it in `refresh_appearance`. |
| Embedded rendering | `services/appearance_palette.py:css_variables` and `mobile/ui/palette.py` expose mobile web colors; transfer `assets/surface.css` keeps its compatibility fallbacks and scroll layout. Notebook `assets/{base,theme,desktop,mobile}.css`, Markdown authoring `markdown_style.py` and Chat `presentation.py` own their specific rendering and CSS units. |

Provider PDF reads in the desktop resource dialog, mobile file opening, managed
transfers and IDE search use `services.operation_status.OperationStatus` to
describe the active phase. A percentage needs a positive total and a count
within that total. Qt and Toga keep their own controls. Mobile **Cancel** binds
to the provider request until its handoff. Leaving a loading panel allows an
admitted reader to finish in its session. Find in Files closes and retires its
workers when dismissed. Transfers retain their existing review and notice
owners. Run `test_background_operations.py` for the desktop controls and
`test_file_loading.py` for mobile reader navigation.

Reuse the control when the input, cancellation and accessibility contracts
match. For example, a worker progress footer and a subprocess file list share
semantics but have different data and retirement callbacks. Keep saved native
font preferences and CSS dimensions in their respective units.

[Shared appearance APIs](../../../Python/commonUtils/docs/development/reference/ui/appearance/appearance.md?checkout)

### High Contrast and E Ink simulation

Use `mobile.ui.appearance.surfaces.surface` for native surface colors. High contrast leaves
passive text and layout wrappers flat by default. A standalone command retains
its outline. Use `list_button` for navigation rows and `selection_row` for
selectable content. Use `outline_card` for a group or tile with its own title.
The outline belongs to the whole card and appears in High Contrast. Keep ordinary
rows and panels on the same paper tone. Selected navigation items use inverse
fill and icon colors. High Contrast groups related iOS toolbar actions inside
one outline and gives each command its own touch target. The iPhone Duo status
outline follows live UIKit occlusions in the horizontal and side layouts. It
uses the design resource's visible capsule bounds when UIKit reports the idle
layout area without visual margins.
Desktop palette and state rules live in
`ui_toolkit/qt/skin_appearance.py`; semantic roles, web rules and simulation
settings live in `services/skins/`.

The simulation adds viewport texture and uses filters for web media, a
RenderEffect shader on Android API 33 and later, and cached Core Image
rendering for native Apple images. Older Android versions use a color matrix.
The thumbnail treatment is stronger at small sizes and is applied to Home artwork
and to browser tiles and recycled rows. The recycled lists keep the decoded
source available while the row is visible so a skin switch can repaint in
place. Desktop Qt and canvas presentation cache treated thumbnails. Board exports and
notebook files retain their original pixels and colors. A notebook with a PDF
background decodes the destination background before presenting it with the
new ink. The bounded cache holds up to four rendered neighboring backgrounds
when they fit within the memory budget.

Refresh and ghosting are independent. The incoming ink mask gets a short,
stepped pulse after the new content is visible. The outgoing mask fades over
about 20 seconds or clears when another change is captured. The two masks
retain only differences between before and after, so unchanged paper and
controls stay steady. Native window captures are suppressed during screen
protection and cleared when it starts.

### Shared locked/unlocked folder artwork

Edit `services/folders/appearance.py` paths, fills, stroke and state colors.
`desktop/pages/workspaces/icons.py` and `mobile/ui/control_icons.py` render them.
Keep distinct shapes and accessible labels for monochrome. Regenerate passive
mobile PNGs in `Python/mobile/ui/assets/` for geometry changes and commit them with the source:

```sh
.venv/bin/python mobile_build/build_support/generate_folder_icons.py
.venv/bin/python mobile_build/build_support/generate_folder_icons.py --check
```

## Smooth zoom in documents and boards

Ctrl or Command with the mouse wheel zooms the same way in rmdoc pages, canvas and Better Canvas boards, the Neural view and the desktop PDF viewer. `services/smooth_zoom.py` owns the curve. One wheel notch changes the zoom by `NOTCH` (20 %), and a fast flick moves at most `MAX_NOTCHES`. Qt views call `qt_wheel_target`: only a scroll with trackpad phases follows directly, so a macOS mouse, which also reports pixels, still steps and eases. In web editors a Ctrl+wheel with the Control key held is a mouse, and each event moves at least a third of a notch. The view eases there over about `DURATION_MS`, keeping the point under the pointer still. A trackpad pinch follows the fingers directly. Zoom buttons and the plus and minus keys step by `BUTTON` and ease too. A fit, a pinch or a reset stops any easing still running.

The web editors inline `services/web_assets/smooth_zoom.js` through `services.web_assets.smooth_zoom_script()`, which writes the Python constants into the script. Each editor creates one `createSmoothZoom({get, set, min, max})`, where `set` applies a zoom about an anchor in the editor's own coordinates. Its direct zoom function calls `stop()` unless `applying` is true. Qt views use `target_after_wheel()` and `eased()`; `ContinuousPDFView.zoom_toward()` is the PDF example. A new editor with Ctrl+wheel zoom should use the same owner rather than its own factor. Web editors that style Markdown as it is typed inline `services.web_assets.live_markdown_script()`: the `commonUtils.formats.markdown.editing` grammar (`web_patterns()`, `WEB_EDITING_JS`) plus `live_markdown.js:liveSegments()`, which splits a source line into styled parts and marker intervals. The mobile formatted note editor and canvas Markdown cards both build on it ([canvas Markdown cards](../../features/notes_library/development/development.md)).

Safari and the iPad report a trackpad pinch as `gesturestart`/`gesturechange`/`gestureend` with a cumulative `scale`, not as Ctrl+wheel. `smooth.gestures(element, at, busy)` follows that scale and ignores Ctrl+wheel while a gesture runs. iOS reports finger pinches the same way, so `busy()` returns true while the editor's own pointer pinch has contacts. Canvas boards and the Neural view use it; rmdoc pages keep their own handler in `zoom.js`.

### Editor keyboard shortcuts

Web editors share one set, with Ctrl on Windows, Linux and Android and Command on macOS and iPadOS: **S** save, **Z** undo, **Shift+Z** or **Y** redo, **+**, **-** and **0** zoom (0 resets or fits). Canvas boards add **A** (select all) and **Delete**. Text fields keep their own undo; the notebook and formatted Markdown editors still save from them. Notebook pages load `features/notebooks/ink/assets/keys.js` in both presentations; the formatted Markdown editor sends `?save=1` to its bridge, which calls the host's `on_save`. Kanban has a single-step undo and no redo; Bases apply each edit at once.

Key events reach a page only while its WebView has focus. `services/documents/mobile_views.document_webview()` therefore claims focus when a page loads and, on iOS, when it is tapped or clicked (`claim_keyboard`; Android focuses a touched WebView itself). Text editors marked `_document_editor` take focus only from a tap. Tests: `Python/features/notebooks/tests/desktop/test_notebook_keys.py`, `Python/features/notes_library/tests/desktop/canvas/test_smooth_zoom.py`, `test_notes_library_json_canvas.py` and `mobile_build/tests/documents/test_mobile_views.py`.

## Check appearance changes

Use disposable preferences and synthetic content. Separate time in Settings
Save, theme application and event delivery. Verify a relevant update rerenders
LM or Books, and a repeated or unrelated notification avoids reimporting content.
Run from the repository root:

```sh
python3 dev.py test shared test_layered_settings_editor.py
python3 dev.py test desktop test_lm_appearance.py
python3 dev.py test desktop test_books_reader.py
```

When profiling startup, measure imports, feature initialization, main-window
construction and first show separately, with both empty and populated state.
For lazy-page changes, check direct file/IDE opens, toggles, safe close and
background ownership.

## Check ownership and packaging

Run `python3 dev.py architecture` and `python3 dev.py test desktop test_portable_imports.py`
when a move changes imports. The [portable owner policy](extension-points.md#portable-owner-policy)
and `test_architecture_contracts.py` check reviewed feature-to-host edges
and prevent mobile feature adapters from importing the application host.
Use [test ownership](../testing/testing.md) to select the workflow suites.
A host test can check dispatch, retention and assets; use the
[platform suites](../testing/platform-checks.md) for native focus, scaling,
touch, Back and WebView behavior.

Notes owns Files and Links in `features/notes_library/mobile/drawers/drawers.py`,
with native swipe binding in `gestures.py` and animation in
`motion.py` beside it. `mobile/app/composition/notes.py:notes_drawer_host`
supplies the current window, fold geometry, appearance, overlays, scroll
clearance and privacy gate. The native reader host applies bottom clearance
through a view callback. See the [Notes lifecycle](../../features/notes_library/development/development.md#files-and-links-drawers)
for the open, Back and disposal paths.

## Desktop workspace host operations

File Browser, Documents, Git and IDE select existing tabs through the shared
workspace activation operation. Documents, IDE and Workspace Actions configure
their empty docking surface through the workspace. File Browser, Documents,
IDE and Notes read the workspace closing phase before accepting new work.
Document close requests continue to flow through the document host and its
cooperative shutdown decisions. The shared workspace guide in commonUtils
owns the API and native Qt compatibility contract.

## Desktop Workspaces page requests

`desktop/pages/workspaces/controller.py` captures each detail request's workspace root,
storage scope, feature list and credential generation at selection. It retains the
latest selection while detection runs and admits completion only for that request.
Credential changes can return Actions to unlock or trigger fresh detection, even
when a detector fails. Private tools must declare backend-aware support.
`WorkspacesPage` owns the workers and mounts Info and Actions on the GUI thread.
Browsing a child keeps Actions scoped to the selected workspace root.
[Folder source contract](features.md#remote-folder-source-context)

Shared Qt initialization owns hover recovery. `services.seasonal.snow_enabled`
owns the December 15–January 2 season and high-contrast exclusion.
`desktop.shell.snow.SnowOverlay` draws on the welcome screen while the window is active and visible.
