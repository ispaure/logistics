# Screen index

Every screen, page and panel a person can open, with the file that builds it,
its owner in `logistics_build/dev/ownership.json` and how it is reached. Paths are relative
to `Python/`; `file.py:Name` names the class or function that builds the screen.
For the controls inside a screen and its tests, continue with
[screen and panel ownership](ui-architecture.md).

`Python/tests/tooling/test_screen_index.py` (`python3 dev.py test desktop
test_screen_index.py`) keeps this page accurate. It fails when:

- a desktop core page, rail destination, feature page, Settings section or
  document launcher is missing from its table;
- a feature page or a mobile destination, Settings category or route is listed
  here but no longer registered;
- a route that mobile code pushes with `show_view` (or keeps in a `route`
  variable or `ROUTE` constant) is missing from the routes table;
- a file or named class or function does not exist, or an owner is unknown.

Add the row in the same change that adds, renames or removes the screen.

## Desktop

The main window mounts `desktop/shell/main_window.py:CORE_TABS` and the enabled
feature pages. `desktop/shell/launch_catalog.py:LaunchCatalog` projects them,
with the Bulk Rename feature's page and Workspace actions, into the Home cards and the
`DestinationRail` on the left. **Logistics** in the menu bar repeats them under
**Go to Tool** (`desktop/shell/header_menus.py`).

### Main window pages

| Screen | File | Owner | Reached from |
| --- | --- | --- | --- |
| Home | `desktop/shell/landing.py:LandingPage` | desktop-shell | Rail Home button; shown at start |
| New / Open Document | `desktop/shell/landing.py:DocumentChooser` | desktop-shell | Logistics → New / Open Document…; an empty Open Documents tab |
| File Browser | `desktop/browser/file_browser.py:FileBrowserPage` | desktop-shell | Rail and Home card (`CORE_TABS`) |
| Workspaces | `desktop/pages/workspaces/page.py:WorkspacesPage` | desktop-shell | Rail and Home card (`CORE_TABS`) |
| Workspace actions | `desktop/pages/workspace_actions.py:WorkspaceActionsPage` | desktop-shell | Rail, while a sync or transfer tab exists |
| Bulk Rename | `features/system_tools/subfeatures/bulk_rename/desktop/window.py:BulkRenameWindow`, `features/system_tools/subfeatures/bulk_rename/desktop/widget.py:BulkRenameWidget` | system_tools | Rail, Home card, Logistics → Bulk Rename…, Debug page, File Browser selection (while the sub-feature is on) |
| Open Documents | `desktop/documents/workspace.py:DocumentsPage` | desktop-shell | Rail button resumes the active document. Right-click opens the document tree. Also available from Logistics → Open Documents. |
| Settings | `desktop/settings/page.py:SettingsPage`, `desktop/settings/window.py:SettingsWindow` | desktop-shell | Floating settings button; Logistics → Settings; `open_settings()` from Text Editor and Git |
| Debug | `desktop/pages/debug.py:DebugPage` | desktop-shell | `CORE_TABS` |

### Feature pages

Declared as `PageContribution` in each feature's `declaration.py`, built by its
`create_page` factory and shown on the rail when `navigation_icon` is set.

| Screen | File | Owner | Reached from |
| --- | --- | --- | --- |
| Aviation Tools | `features/aviation_tools/desktop/page.py:AviationToolsPage` | aviation_tools | Rail and Home card |
| Blender | `features/blender/desktop/page.py:BlenderPage` | blender | Rail and Home card |
| Git | `features/git/desktop/page.py:GitPage` | git | Rail and Home card |
| IDE | `features/ide/desktop/page.py:IDEPage` | ide | Rail and Home card |
| Links | `features/links/desktop/page.py:LinksPage` | links | Rail and Home card |
| LM Chat | `features/lm/desktop/page.py:LMPage` | lm | Rail and Home card |
| Notes Library | `features/notes_library/desktop/page.py:NotesLibraryPage` | notes_library | Rail and Home card |
| Smart Home | `features/smart_home/desktop/page.py:SmartHomePage` | smart_home | Rail and Home card |

### Settings sections

`SettingsPage.GROUPS` lists the sidebar in the same order as mobile: General,
Features, then Connections, About and Reset (red, last) without headings. Each
feature gets a row with its checkbox under **Features**, built by
`desktop/settings/feature_settings.py:FeatureSettingsPanel`: its **Enabled**
switch first, then its `SettingsContribution` entries. A feature's own settings
widgets are in its `desktop/settings_page.py`
([Settings pages](features.md#settings-pages)).

| Screen | File | Owner | Reached from |
| --- | --- | --- | --- |
| Appearance | `desktop/settings/appearance.py:AppearanceSettingsPanel` | desktop-shell | Settings → General |
| Workspaces & menus | `desktop/settings/workspaces.py:WorkspaceSettingsPanel` | desktop-shell | Settings → General |
| File browser | `desktop/settings/appearance.py:InterfaceSettingsPanel` | desktop-shell | Settings → General |
| File indexing | `desktop/settings/indexing.py:IndexSettingsPanel` | desktop-shell | Settings → General |
| Page turning | `desktop/settings/appearance.py:InterfaceSettingsPanel` | desktop-shell | Settings → General |
| Privacy & Security | `desktop/settings/privacy_security.py:PrivacyPanel` | desktop-shell | Settings → General |
| Updates | `desktop/settings/configuration.py:UpdatesPanel` | desktop-shell | Settings → General |
| Advanced | `desktop/settings/configuration.py:AdvancedPanel` | desktop-shell | Settings → General |
| Feature settings | `desktop/settings/feature_settings.py:FeatureSettingsPanel` | desktop-shell | Settings → Features → a feature; Logistics → Tool Settings |
| Connections | `desktop/settings/connections.py:ConnectionsPanel` | desktop-shell | Settings, with rclone or Notebooks |
| Cloud credentials | `desktop/settings/accounts.py:CloudCredentialsPanel` | desktop-shell | Settings → Connections (with rclone) |
| Servers | `desktop/settings/accounts.py:ServersPanel` | desktop-shell | Settings → Connections (with rclone) |
| reMarkable | `desktop/settings/accounts.py:RemarkablePanel` | desktop-shell | Settings → Connections (with Notebooks) |
| About | `desktop/settings/licenses.py:LicensesPanel` | desktop-shell | Settings |
| Reset | `desktop/settings/reset.py:ResetPanel` | desktop-shell | Settings, last |
| Cache & history | `desktop/settings/saved_data.py:SavedDataPanel`, `desktop/settings/reader_history.py:ReaderHistoryPanel` | desktop-shell | Settings → Reset |
| Git preferences | `features/git/desktop/settings_page.py:GitPreferencesPanel` | git | Settings → Features → Git |
| Blender configuration | `features/blender/desktop/settings_page.py:BlenderSettings` | blender | Settings → Features → Blender |
| Push exclusions, Software downloads | `features/rclone/desktop/settings_page.py:PushSettings`, `features/rclone/desktop/settings_page.py:software_downloads_note` | rclone | Settings → Features → rclone |
| Reader defaults | `features/reading/desktop/settings_page.py:reader_defaults_note` | reading | Settings → Features → Reading |

### Document windows

Declared as `DocumentLauncherContribution`; they appear under New / Open
Document and in the rail's document tree.

| Screen | File | Owner | Reached from |
| --- | --- | --- | --- |
| Markdown | `ui_toolkit/qt/documents/markdown/window.py:ProgressMarkdownWindow` | ui-toolkit | Built-in launcher in `desktop/documents/catalog.py:document_launchers` |
| Text Editor | `features/text_editor/desktop/window.py:EditorWindow`, `ui_toolkit/qt/documents/opening/editors.py:choose_editor_resource` | text_editor | New / Open Document; File Browser open |
| EPUB Reader | `features/reading/epub/reader/desktop/reader.py:BookWindow`, `ui_toolkit/qt/documents/opening/readers.py:choose_reader_document` | reading | New / Open Document; File Browser open |
| Comic Reader | `features/reading/comics/reader/desktop/window.py:ComicReaderWindow` | reading | New / Open Document; File Browser open |
| PDF Reader | `features/reading/pdf/reader/desktop/window.py:PDFWindow` | reading | New / Open Document; File Browser open |
| Image Viewer | `features/images/viewer/desktop/viewer.py:ImageWindow` | images | New / Open Document; File Browser open |
| Video Player | `features/video/playback/desktop/player.py:VideoWindow` | video | New / Open Document; File Browser open |
| Notebook (.rmdoc) | `features/notebooks/desktop/workspace.py:NotebookWindow`, `ui_toolkit/qt/documents/opening/notebooks.py:choose_notebook_document` | notebooks | New / Open Document; File Browser open |
| Canvas | `features/notes_library/desktop/standalone_document.py:StandaloneDocumentWindow` | notes_library | New / Open Document |
| Better Canvas | `features/notes_library/desktop/standalone_document.py:StandaloneDocumentWindow` | notes_library | New / Open Document |
| Base | `features/notes_library/desktop/standalone_document.py:StandaloneDocumentWindow` | notes_library | New / Open Document, while its sub-feature is on |
| Archives | `features/archives/desktop/window.py:ArchiveWindow` | archives | New / Open Document; File Browser open |

### Dialogs and tool windows

Dialogs live next to the screen that opens them. A dialog that several owners
open lives in `ui_toolkit/qt/`.

| Screen | File | Owner | Reached from |
| --- | --- | --- | --- |
| Archive password | `ui_toolkit/qt/documents/archive_password.py:ValidatedPasswordDialog` | ui-toolkit | Opening a protected archive, comic or book |
| Hunk review | `ui_toolkit/qt/code_editors/hunk_review.py:HunkReview` | ui-toolkit | IDE, Text Editor and Git change markers |
| Remote browser | `features/rclone/remote/desktop/browser.py:RemoteBrowserView` | rclone | Workspaces → Cloud → Browse |
| Encrypted copy browser | `features/rclone/localcrypt/desktop/views.py:CryptBrowserView` | rclone | Workspaces → LocalCrypt source |
| Review changes (Pull) | `features/rclone/transfers/desktop/review.py:ReviewDialog` | rclone | Workspaces → Cloud → Pull |
| Push | `features/rclone/transfers/desktop/push_dialog.py:RclonePushDialog` | rclone | Workspaces → Cloud → Push |
| Unlock credentials | `features/rclone/credentials/desktop/unlock.py:CredentialUnlockDialog` | rclone | Workspaces or Settings → Connections → Cloud credentials |
| SMB server | `features/rclone/smb/desktop/connection.py:ServerConnectionDialog` | rclone | Settings → Connections → Servers → Add Server… |
| Comic library | `features/reading/comics/desktop/library.py:ComicLibraryWindow` | reading | Workspaces → Actions |
| Comic metadata | `features/reading/comics/metadata/desktop/editor.py:MetadataEditor` | reading | Comic reader and File Browser |
| Encrypt comics | `features/reading/comics/archive/desktop/encryption.py:EncryptComicsDialog` | reading | File Browser selection |
| Comic tools (Convert CBR, Author, Series, Folders, Compress) | `features/reading/comics/desktop/dialogs.py:ComicsToolDialog` | reading | Debug page |
| Book metadata | `features/reading/library/metadata_editor/desktop/window.py:MetadataWindow` | reading | EPUB reader and File Browser |
| New archive | `features/archives/desktop/create.py:NewArchiveDialog` | archives | Archives → Create Archive… |
| Calibre library | `features/reading/subfeatures/calibre/desktop/manage_dialog.py:CalibreManageDialog` | reading | Workspaces → Actions |
| Image compression, EXIF comments | `features/images/processing/desktop/dialogs.py:ImageCompressDialog` | images | File Browser selection → Compress images; Debug page (EXIF comments) |
| LM profiles | `features/lm/generation/desktop/profiles.py:ProfilesDialog` | lm | LM Chat page |
| Notes Library settings | `features/notes_library/desktop/settings_dialog.py:LibrarySettingsDialog` | notes_library | Notes Library → File → Library Settings… |
| Neural view | `features/notes_library/neural_view/desktop/page.py:NeuralViewPage` | notes_library | Notes Library → Files → Open Neural view (a page in the document tab) |
| Retrieve from reMarkable | `features/notebooks/remarkable/desktop/retrieval.py:RetrievalDialog` | notebooks | Debug page |
| Notebook setup | `features/notebooks/creation/desktop/setup.py:NotebookSetup` | notebooks | New / Open Document → new Notebook |
| Repository settings | `features/git/repository/desktop/settings.py:RepositorySettingsDialog` | git | Git page |
| IDE project settings | `features/ide/projects/desktop/settings.py:ProjectSettings` | ide | IDE page |
| Video source folder | `features/video/playback/desktop/source_folder.py:VideoSourceFolder` | video | Video Player |
| Plex manage PMS | `features/plex/desktop/manage_pms_dialog.py:PlexManagePMSDialog` | plex | Workspaces → Actions |
| YouTube Downloader | `features/youtube_downloader/desktop/dialog.py:YouTubeDownloaderDialog` | youtube_downloader | Workspaces → Actions |
| Dropbox conflicts | `features/dropbox/desktop/dialogs.py:DropboxConflictsDialog` | dropbox | Debug page |
| File tools (weird characters, .pyc) | `features/system_tools/subfeatures/file_tools/desktop/dialogs.py:WeirdCharactersDialog` | system_tools | File Browser selection menu |
| Rename MKA from CSV | `features/video/media/desktop/dialogs.py:RenameMkaDialog` | video | Debug page |

## Mobile

`mobile/app/navigation.py:DESTINATION_ITEMS` lists the tab bar or rail.
`mobile/app/screen_switching.py:select_destination` switches destinations, and
each screen above a destination root is pushed with
`show_view(view, destination=…, route=…, title=…)` through
`mobile/app/routes.py:MobileRoutes`. Back pops one route. A feature's mobile
screens reach the host through the ports composed in `mobile/app/composition/`.

### Destinations

| Screen | File | Owner | Reached from |
| --- | --- | --- | --- |
| Home | `mobile/hubs/home.py:HomeScreen` | mobile-host | Home tab (`home`); shown at start |
| Workspaces | `mobile/workspaces/screen.py:WorkspacesScreen`, `mobile/workspaces/folder_actions.py:WorkspacesUI` | mobile-host | Workspaces tab (`files`) |
| Documents | `mobile/hubs/documents_hub.py:DocumentsHub` | mobile-host | Documents tab (`documents`) |
| Chat | `features/lm/mobile/chat_screen.py:ChatUI` | lm | Chat tab (`chat`), shown while LM Chat is enabled |
| Settings | `mobile/settings/navigation.py:SettingsNavigation` | mobile-host | Settings tab (`settings`) |

### Settings categories

`mobile/settings/categories.py:CATEGORIES` lists the categories, their menu
groups, icons and the features that show them.

| Screen | File | Owner | Reached from |
| --- | --- | --- | --- |
| App | `mobile/settings/app.py:application` | mobile-host | Settings |
| Appearance | `mobile/settings/appearance.py:appearance`, `mobile/settings/text.py:text_size` | mobile-host | Settings; Markdown and Text are sections, with Text Editor or Notes Library |
| Read aloud | `mobile/settings/speech.py:speech_voice_setting` | mobile-host | Settings |
| Workspaces | `mobile/settings/workspaces.py:workspaces` | mobile-host | Settings |
| Privacy & Security | `mobile/settings/privacy_security.py:privacy` | mobile-host | Settings |
| Features | `mobile/settings/feature_pages/pages.py:features_list` | mobile-host | Settings |
| Connections | `mobile/settings/connections.py:connections`, `mobile/settings/rclone.py:rclone`, `mobile/settings/smb.py:smb`, `mobile/settings/remarkable.py:remarkable`, `mobile/settings/external_storage.py:external_storage` | mobile-host | Settings on iOS or with rclone or Notebooks |
| Help | `mobile/settings/help.py:help` | mobile-host | Settings |
| About | `mobile/settings/help.py:about` | mobile-host | Settings |
| Reset | `mobile/settings/categories.py:reset` | mobile-host | Settings, last |

### Feature pages in Settings

Settings → Features opens one page per feature from
`mobile/settings/feature_pages/pages.py:feature_page`: the feature's switch,
then its settings while it is on, then a **Sub-features** section with one
switch per sub-feature (`pages.py:_add_sub_feature`). A feature with settings has a module named
after it in `mobile/settings/feature_pages/` (`SETTINGS_MODULES`;
[Settings pages](features.md#settings-pages)).

| Screen | File | Owner | Reached from |
| --- | --- | --- | --- |
| Notes Library | `mobile/settings/feature_pages/notes_library.py:settings_controls` | mobile-host | Settings → Features |
| Notebooks | `mobile/settings/feature_pages/notebooks.py:settings_controls` | mobile-host | Settings → Features |
| Reading | `mobile/settings/feature_pages/reading.py:settings_controls`, `mobile/settings/epub.py:epub`, `mobile/settings/reader_cover.py:controls` | mobile-host | Settings → Features |
| Video Player | `mobile/settings/feature_pages/video.py:settings_controls` | mobile-host | Settings → Features, on iPhone and iPad |
| LM Chat | `mobile/settings/feature_pages/lm.py:settings_controls`, `features/lm/mobile/chat_settings.py:ChatSettingsPanel` | lm | Settings → Features |
| rclone | `mobile/settings/feature_pages/rclone.py:settings_controls` | mobile-host | Settings → Features |

### Routes

A route id names a screen pushed above a destination root. `…` stands for a
session, folder or feature id added at run time.

| Route | File | Owner | Screen and how it is reached |
| --- | --- | --- | --- |
| `browser` | `mobile/files/manager/browsing.py:show_files`, `mobile/workspaces/scene_browser.py:OrdinarySceneBrowser` | mobile-host | Local File Browser: Workspaces → On this device, or a folder |
| `workspace-browser`, `workspace-browser:…` | `mobile/documents/workspace_navigation.py:show_browser`, `mobile/files/drawer.py:FileDrawer` | mobile-host | Browse files beside a document; Home's folder shortcuts (scoped) |
| `workspace-status` | `mobile/workspaces/folder_actions.py:show_workspace_status` | mobile-host | A workspace that is waiting or unavailable |
| `file-actions` | `mobile/files/manager/item_actions.py:show_file_actions` | mobile-host | Workspaces → item menu |
| `folder-item-name:…` | `mobile/files/manager/scoped_actions.py:name_form` | mobile-host | Workspaces → New folder / Rename |
| `search-folder:…` | `mobile/files/search_panels.py:visit_folder` | mobile-host | A folder opened from search results |
| `document-library-folder` | `mobile/files/drawer.py:FileDrawer` | mobile-host | Documents → Libraries → a library folder |
| `file-loading:…` | `mobile/documents/sources.py:reopen_file` | mobile-host | Loading panel while a file opens, replaced by its reader |
| `editor`, `preview` | `mobile/app/screen_switching.py:show_documents`, `mobile/documents/managed.py:show_preview` | mobile-host | A text or Markdown document; View document |
| `actions` | `mobile/app/screen_switching.py:show_editor_actions` | mobile-host | Editor → Document actions |
| `document-name` | `features/text_editor/editing/mobile/editor_view.py:rename_document` | text_editor | Editor → Rename |
| `text-destination` | `mobile/documents/pickers/editor_picker/picker.py:show_editor_browser`, `mobile/documents/pickers/editor_picker/saving.py:PickerSaving` | mobile-host | New document, Open, Save As and Move… |
| `pair-document` | `mobile/documents/workspace_navigation.py:show_pair_picker` | mobile-host | Documents → Two documents |
| `unavailable:…` | `mobile/app/document_sessions.py:show_unavailable_session` | mobile-host | A retained document whose source went away |
| `feature-disabled:…` | `mobile/app/feature_settings.py:require` | mobile-host | A screen of a feature that was switched off |
| `private:…`, `private:…:layout` | `mobile/documents/providers/private_sessions.py:PrivateSessions`, `mobile/documents/providers/provider_ui/format_commands.py:ProviderFormatCommands` | mobile-storage | A provider (cloud or encrypted) document and its layout options |
| `private-tools` | `mobile/documents/providers/provider_ui/text_controls.py:show_private_tools` | mobile-host | Provider document → tools |
| `reader:…`, `library` | `mobile/reading/reader_sessions.py:ReaderController`, `mobile/reading/library_reader_controls.py:show_library` | mobile-host | Books & Comics library and an open book or comic |
| `tools`, `appearance` | `mobile/reading/reader_chrome.py:show_reader_tools`, `mobile/reading/reader_chrome.py:show_reader_appearance` | mobile-host | Reader → Comic pages; Reader → Reading appearance |
| `metadata` | `mobile/reading/library_reader_controls.py:show_book_metadata` | mobile-host | Reader or library → Edit metadata (comics open the categorised editor of `features/reading/comics/metadata/mobile/editor.py`) |
| `search` | `features/reading/epub/reader/mobile/reader_controller.py:show_epub_search` | reading | EPUB reader → Find in chapter |
| `provider-archive-unlock` | `mobile/reading/reader_host.py:show_archive_unlock` | mobile-host | Opening a protected archive from a provider |
| `metadata-batch` | `features/reading/comics/collection/mobile/imported.py:edit_imported_comics` | reading | Selected imported comics → comic metadata editor |
| `comic-folder-batch`, `private-comic-batch` | `features/reading/comics/collection/mobile/workflows.py:ComicBatchController` | reading | Workspaces → … → Edit comic metadata…, or Select items → Metadata… (local or LocalCrypt) |
| `archive-workspace` | `features/archives/mobile/workspace.py:ArchiveWorkspace` | archives | Opening an archive |
| `notebook:…`, `notebook-error` | `features/notebooks/documents/mobile/workspace.py:open_notebook` | notebooks | Opening a notebook, or its error page |
| `notes-library:…` | `features/notes_library/mobile/sessions.py:open_library_session`, `features/notes_library/browser/mobile/browser.py:NotesLibraryBrowser` | notes_library | Documents → Libraries → Notes |
| `notes-new`, `notes-new-location`, `notes-manage` | `features/notes_library/file_commands/mobile/forms.py:LibraryFileForms` | notes_library | Notes → New Document → Choose location; Files drawer → manage |
| `notes-move`, `notes-copy` | `features/notes_library/file_commands/mobile/actions.py:FileActions` | notes_library | Notes → Files drawer → Move… / Copy… |
| `notes-properties` | `features/notes_library/editors/mobile/tools.py:show_tool` | notes_library | Notes → page tools |
| `notes-settings`, `notes-settings-folder` | `features/notes_library/mobile/settings_form.py:show_library_settings` | notes_library | Notes → Library settings → Choose folder |
| `chat-actions` | `features/lm/mobile/chat_screen.py:show_chat_actions` | lm | Chat → Conversation |
| `chat-settings` | `features/lm/mobile/chat_settings.py:show_chat_configuration` | lm | Chat or Settings → Chat settings |
| `remote-browser`, `remote-actions`, `remote-item` | `features/rclone/remote/mobile/browser_view.py:CloudUI` | rclone | Workspaces → a cloud remote; its actions; a protected item |
| `connections`, `import-credentials`, `import-credentials-password`, `import-credentials-history` | `features/rclone/remote/mobile/browser_view.py:CloudUI` | rclone | Settings → rclone → connections and credential ZIP import |
| `choose-credential`, `credential-package`, `unlock-credential` | `features/rclone/credentials/mobile/presentation.py:CredentialWorkflow` | rclone | Unlock a connection or credential ZIP |
| `smb-connection`, `smb-connections`, `smb-share` | `features/rclone/smb/mobile/connection.py:SMBSettings` | rclone | Settings → SMB shares |
| `transfers`, `transfer-detail`, `transfer-copy` | `features/rclone/transfers/mobile/transfers_screen.py:show_transfers`, `features/rclone/transfers/mobile/transfers_screen.py:choose_transfer_copy` | rclone | Workspaces → Open transfers; a transfer; Choose local copy |
| `transfer-review`, `local-push`, `transfer-settings` | `features/rclone/transfers/mobile/review_ui.py:TransferReviewUI` | rclone | Review changes; Push to server; Transfer settings |
| `settings-category` | `mobile/settings/navigation.py:SettingsNavigation` | mobile-host | A Settings category on a narrow screen |
| `settings-about` | `mobile/settings/help.py:show_about` | mobile-host | Settings → About |
| `settings-feature` | `mobile/settings/feature_pages/pages.py:show_feature` | mobile-host | Settings → Features → a feature |
| `documentation` | `mobile/settings/documentation.py:show_documentation` | mobile-host | Settings → Help → Mobile documentation |
| `saved-data`, `saved-data-location` | `mobile/settings/saved_data.py:show` | mobile-host | Settings → Reset → Cache & history |
| `saved-files` | `mobile/settings/saved_files.py:show_saved_files` | mobile-host | Settings → Reset → Cached documents |
| `collection-storage-progress` | `mobile/settings/storage.py:StorageUI` | mobile-host | File storage progress |
| `app-reset` | `mobile/settings/reset.py:show_app_reset` | mobile-host | Settings → Reset → Erase all app data |
| `trusted-wifi` | `mobile/settings/trusted_wifi.py:show` | mobile-host | Settings → Privacy & Security → Trusted Wi-Fi networks |
| `open-source-licenses`, `open-source-notice` | `mobile/settings/licenses.py:show_licenses` | mobile-host | Settings → About → Open-source licenses |
| `remarkable-settings`, `remarkable-tablet` | `mobile/settings/remarkable.py:show_tablets`, `mobile/settings/remarkable.py:TabletPage` | mobile-host | Settings → Connections → reMarkable → a tablet |

### Drawers, sheets and prompts

| Screen | File | Owner | Reached from |
| --- | --- | --- | --- |
| Files drawer | `mobile/files/drawer.py:FileDrawer` | mobile-host | Browser and document library side panel |
| Chapter drawer | `mobile/reading/chapter_drawer.py:ChapterDrawer` | mobile-host | Reader → Contents |
| Speech overlay | `mobile/reading/speech_overlay.py:SpeechOverlay` | mobile-host | Read aloud from a reader or note |
| Notes Files and Links drawers | `features/notes_library/mobile/drawers/drawers.py:NotesDrawers` | notes_library | Notes → swipe or toolbar |
| Notes playlist | `features/notes_library/playlists/mobile/panel.py:PlaylistPanel` | notes_library | Notes → Play |
| Neural view | `features/notes_library/neural_view/mobile/page.py:MobileNeuralView` | notes_library | Notes → Files → Open Neural view (a page in the note history) |
| Read aloud panels | `features/reading/speech/mobile/view.py:ReadAloudPanel`, `features/reading/speech/mobile/epub.py:EpubReadAloudPanel` | reading | EPUB and Markdown → Read aloud |
| Notebook panel and Layers sheet | `features/notebooks/mobile/panel.py:NotebookPanel` | notebooks | Open notebook; Layers (`features/notebooks/ink/assets/mobile.js`) |
| reMarkable tablet panel | `features/notebooks/remarkable/mobile/panel.py:TabletPanel` | notebooks | Notebook → reMarkable |
| PDF page bar | `features/reading/pdf/reader/mobile/page_bar.py:PDFPageBar` | reading | PDF reader |
| Books library catalogue | `features/reading/library/mobile/catalog_panel.py:LibraryCatalogPanel` | reading | Documents → Libraries → Books & Comics |
| Transfer review dialog | `features/rclone/transfers/mobile/review_ui.py:TransferReviewDialog` | rclone | Review changes |
| Keep credentials | `features/rclone/credentials/mobile/dialog.py:CredentialStorageDialog` | rclone | Importing a credential ZIP |
| Destination picker | `mobile/documents/pickers/destination_form.py:DestinationForm`, `mobile/documents/pickers/destination_controls.py:FolderDestinationPanel` | mobile-host | New document, Save As and Move… |
| Menus | `mobile/ui/action_menu.py:ActionMenu` | mobile-host | Overflow and item menus |
| Alerts and choices | `services/mobile_prompts.py:ChoicePrompt` | document-services | Confirmations in every screen |
| New document type, Notes open choice | `services/documents/authoring/document_dialogs.py:DocumentTypeDialog` | document-services | Home → New Document; opening a Notes folder |
| Startup progress | `mobile/app/startup.py:StartupScreen` | mobile-host | App launch |
