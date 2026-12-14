"""Mobile composition root, host navigation and aggregate lifecycle guards."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from services.mobile_prompts import choose as prompt_choose

import asyncio
from pathlib import Path
import toga
from toga.style import Pack
from toga.style.pack import COLUMN
from ..documents.private_text import DocumentStore
from .preferences import Preferences
from ..reading.reader_sessions import ReaderWorkspace
from commonUtils.ui.native.navigation import NativeNavigationHost
from .routes import MobileRoutes
from .navigation import DESTINATION_ITEMS
from ..documents.workspace import Workspace
from features.text_editor.mobile.ui import TextEditorView
from ..documents.workspace_navigation import WorkspaceNavigation as AdaptiveWorkspace
from ..documents.managed import ManagedDocumentWorkflows
from services.workflow_host import OwnedAttribute
from .composition.assembly import composed_workflow
from ..documents.providers.ui import ProviderUI
from ..reading.reader_lifecycle import ReaderLifecycle

from features.comics.mobile.collection.workflows import ComicBatchController
from features.lm.mobile.controller import ChatController
from features.rclone.mobile.controller import CloudController
from features.rclone.transfers.mobile.controller import TransferController
from mobile.workspaces.controller import FolderController
from mobile.hubs.controller import HubController
from mobile.settings.storage_controller import StorageController


@composed_workflow('comic_batch_controller', ComicBatchController)
@composed_workflow('chat_controller', ChatController)
@composed_workflow('cloud_controller', CloudController)
@composed_workflow('transfer_controller', TransferController)
@composed_workflow('folder_controller', FolderController)
@composed_workflow('hub_controller', HubController)
@composed_workflow('storage_controller', StorageController)
class LogisticsMobile(ManagedDocumentWorkflows, ReaderLifecycle, ReaderWorkspace, ProviderUI, toga.App):
    storage_root = None  # Host tests may supply a private fixture directory.

    def __init__(self, *args, **kwargs):
        from ..ui.metrics import install_font_units
        install_font_units()
        # Before any document or reader WebView exists, including startup restore.
        from ..ui.keyboard import install_editor_accessory_policy
        install_editor_accessory_policy()
        super().__init__(*args, **kwargs)
        if type(self._impl).__module__.startswith('toga_iOS.'):
            from ..platform.ios.window_scenes import SceneManager
            self.window_id = 'primary'
            self.scene_manager = SceneManager(self, prepare_only=True)
        # Install before Android starts cooperative dispatch or registers Java
        # wake-up callbacks. Desktop/iOS loops lack this method and are unchanged.
        from commonUtils.ui.native.event_loop import bind_cooperative_loop
        bind_cooperative_loop(self.loop)

    def comic_batch_controller(self) -> ComicBatchController:
        """Return the retained owner of this workflow."""
        if "_comic_batch_controller" not in self.__dict__:
            self._comic_batch_controller = ComicBatchController(self)
        return self._comic_batch_controller

    def chat_controller(self) -> ChatController:
        """Return the retained owner of this workflow."""
        if "_chat_controller" not in self.__dict__:
            self._chat_controller = ChatController(self)
        return self._chat_controller

    def chat_keyboard_visible(self):
        from ..ui.keyboard import picker_keyboard_visible
        return picker_keyboard_visible(self, self.native_host.adapter)

    def file_item_actions(self, provider, row):
        from ..files.item_commands import row_actions
        from ..documents.completion import file_commands
        return [*row_actions(self, provider, row), *file_commands(self, provider, row)]

    def cloud_controller(self) -> CloudController:
        """Return the retained owner of this workflow."""
        if "_cloud_controller" not in self.__dict__:
            self._cloud_controller = CloudController(self)
        return self._cloud_controller

    def transfer_controller(self) -> TransferController:
        """Return the retained owner of this workflow."""
        if "_transfer_controller" not in self.__dict__:
            self._transfer_controller = TransferController(self)
        return self._transfer_controller

    def folder_controller(self) -> FolderController:
        """Return the retained owner of this workflow."""
        if "_folder_controller" not in self.__dict__:
            self._folder_controller = FolderController(self)
        return self._folder_controller

    def hub_controller(self) -> HubController:
        """Return the retained owner of this workflow."""
        if "_hub_controller" not in self.__dict__:
            self._hub_controller = HubController(self)
        return self._hub_controller

    def storage_controller(self) -> StorageController:
        """Return the retained owner of this workflow."""
        if "_storage_controller" not in self.__dict__:
            self._storage_controller = StorageController(self)
        return self._storage_controller

    def provider_book_controller(self):
        from features.books.mobile.provider_controller import ProviderBookController
        if not hasattr(self, '_provider_book_controller'):
            self._provider_book_controller = ProviderBookController(self)
        return self._provider_book_controller

    def provider_comic_controller(self):
        from features.comics.mobile.provider_controller import ProviderComicController
        if not hasattr(self, '_provider_comic_controller'):
            self._provider_comic_controller = ProviderComicController(self)
        return self._provider_comic_controller

    @property
    def format_services(self):
        from .composition.presentation import reading_presentation
        return reading_presentation(self)

    @property
    def speech_presentation(self):
        if not hasattr(self, '_speech_presentation'):
            from .composition.presentation import speech_presentation
            self._speech_presentation = speech_presentation(self)
        return self._speech_presentation

    @property
    def presentation(self):
        if not hasattr(self, '_presentation'):
            from .composition.presentation import mobile_presentation
            self._presentation = mobile_presentation(self)
        return self._presentation

    @property
    def notebook_host(self):
        if not hasattr(self, '_notebook_host'):
            from .composition.notebooks import notebook_host
            self._notebook_host = notebook_host(self)
        return self._notebook_host

    def notes_host(self):
        """Compose fresh host services for one Notes Library owner."""
        from .composition.notes import notes_host
        return notes_host(self)

    @property
    def rclone_ui(self):
        if not hasattr(self, '_rclone_ui'):
            from .composition.presentation import rclone_host_ui
            self._rclone_ui = rclone_host_ui(self)
        return self._rclone_ui

    def startup(self):
        if type(self._impl).__module__.startswith('toga_iOS.'):
            from ..platform.ios.cycle_collection import bind_ios_timer_ownership, bind_ui_cycle_collection
            bind_ios_timer_ownership()
            bind_ui_cycle_collection(self.loop)
        if toga.Command.ABOUT in self.commands:
            del self.commands[toga.Command.ABOUT]
        from ..ui.appearance import install_appearance
        install_appearance(self)
        self._startup_in_progress = True
        native = type(self._impl).__module__.startswith(('toga_iOS.', 'toga_android.'))
        try:
            if native and getattr(self, 'window_id', 'primary') == 'primary':
                self._async_startup = True
                from .startup import begin_startup
                begin_startup(self)
            else:
                # Scene creation needs a fully constructed host before attaching
                # its native window. Other callers retain synchronous startup.
                for _ in self._startup_steps():
                    pass
                self._startup_in_progress = False
        except BaseException:
            from .lifecycle import lifecycle
            lifecycle(self).abort_startup()
            raise

    async def _prepare_startup_phase(self, index):
        from .startup import StartupPhase
        if index == StartupPhase.STORAGE:
            from .startup import prepare_storage_on_worker
            self.private_root = await prepare_storage_on_worker(self, self._startup_storage_job())
            return
        if index != StartupPhase.PREFERENCES:
            return
        from .startup import load_startup_models
        from .lifecycle import lifecycle
        self._startup_models = await lifecycle(self).prepare_startup_models(load_startup_models)

    def _start_background_cloud(self):
        from .startup import restore_cloud_in_background
        self.cloud_startup_task = self.loop.create_task(restore_cloud_in_background(self))

    def _startup_steps(self):
        """Yield before each phase, preserving native draw and worker boundaries."""
        from .startup import STEPS, StartupPhase
        yield STEPS[StartupPhase.STORAGE]
        root = self.private_root if getattr(self, '_async_startup', False) else self._prepare_startup_storage()
        yield STEPS[StartupPhase.PREFERENCES]
        models, workspace_root = self._prepare_startup_preferences(root)
        if not self.active_host:
            raise asyncio.CancelledError
        yield STEPS[StartupPhase.DOCUMENTS]
        restored_document = self._prepare_startup_documents(root, models, workspace_root)
        yield STEPS[StartupPhase.EDITOR]
        self._prepare_startup_editor()
        yield STEPS[StartupPhase.NAVIGATION]
        self._prepare_startup_navigation()
        yield STEPS[StartupPhase.RESTORE]
        self._restore_startup_documents(restored_document)
        yield STEPS[StartupPhase.WORKSPACE]
        self._prepare_startup_workspace()
        yield STEPS[StartupPhase.WINDOW]
        self._attach_startup_window(restored_document)

    def _prepare_startup_storage(self):
        self.private_root = self._startup_storage_job()(lambda label, done, total: None)
        return self.private_root

    def _startup_storage_job(self):
        """Capture native paths on the UI thread before handing off file I/O."""
        root = Path(self.storage_root or self.paths.data)
        backend = type(self._impl).__module__
        from ..files.device_name_cache import retire_legacy_mobile_index

        def migrate_location_data(private):
            from services.location_cache.manager import LocationCache
            from services.location_data import mobile_root
            from ..files import location_stores  # noqa: F401  (registers the mobile stores)
            copies = None
            try:
                from services.documents.locations import collection_path
                from services.documents.mobile_locations import enabled
                copies = collection_path(private) if enabled(private) else None
            except (OSError, ValueError, RuntimeError):
                pass  # Unsorted history stays under This device until reopened.
            LocationCache(mobile_root(private), private, mobile=True).migrate(
                cache_directory=private / 'Cache', copies_root=copies)
        if backend.startswith('toga_iOS.') and self.storage_root is None:
            from .reset import finish_ios_reset
            from services.documents.migrations.ios_storage import prepare_ios
            private = Path(self.paths.config).parent / 'Logistics'
            finish_ios_reset(self, private)
            def prepare(report):
                from rubicon.objc.runtime import autoreleasepool
                with autoreleasepool():
                    prepared = prepare_ios(root, private, report=report)
                    retire_legacy_mobile_index(prepared / 'Cache')
                    migrate_location_data(prepared)
                    return prepared
            return prepare
        if backend.startswith('toga_android.') and self.storage_root is None:
            from services.documents.migrations.mobile_layout import prepare_android
            def prepare(report):
                prepare_android(root, report=report)
                retire_legacy_mobile_index(root / 'Cache')
                migrate_location_data(root)
                return root
            return prepare
        return lambda report: root

    def _prepare_startup_preferences(self, root):
        from .lifecycle import lifecycle
        owner = lifecycle(self)
        identity = owner.startup_identity()
        if not getattr(self, '_async_startup', False):
            owner.claim_startup_sync(identity)
        owner.require_startup_claim(identity)
        self.active_host = True
        self.navigation_generation = 0
        workspace_root = getattr(self, 'workspace_root', root)
        models = self.__dict__.pop('_startup_models', None)
        primary = LogisticsMobile.original_window(self)
        if primary is not self:
            from .preferences import WindowPreferences
            preferences = WindowPreferences(primary.preferences, self)
        else:
            preferences = models['preferences'] if models is not None else Preferences(root)
        owner.require_startup_claim(identity)
        self.preferences = preferences
        from ..privacy.clipboard import install as install_clipboard
        install_clipboard(self)
        from ..ui.palette import set_accent
        set_accent(self.preferences.values['accent_hue'], self.preferences.values['accent_saturation'])
        from ..ui.appearance import configure_android_eink
        configure_android_eink(self)
        return models, workspace_root

    def _prepare_startup_documents(self, root, models, workspace_root):
        from ..files.browser import BrowserStatusLabel
        from commonUtils.ui.native.password_input import PasswordInput
        self.document_status = BrowserStatusLabel(value='')
        self.document_password = PasswordInput()
        self.store = models['store'] if models is not None else DocumentStore(root / 'Documents')
        if models is None:
            from services.documents.migrations.references import upgrade_local_references
            upgrade_local_references(root)
        from ..hubs.recent_documents import RecentDocuments, MAX_RECENT
        primary = LogisticsMobile.original_window(self)
        self.recent_documents = models['recent'] if models is not None else RecentDocuments(
            workspace_root, private_root=root, shared=primary.recent_documents if primary is not self else None)
        self.workspace = models['workspace'] if models is not None else Workspace(workspace_root)
        self._startup_display = models['display'] if models is not None else {}
        from features.rclone.mobile.document_lists import CredentialDocumentLists, forget_cache
        from services import location_data
        # Saved data deletes a credential's sealed lists through the owner of their memory copies.
        location_data.forget_credential_lists = forget_cache
        async def reopen_reference(source):
            from ..documents.sources import reopen_file
            return await reopen_file(self, source)
        self.credential_document_lists = CredentialDocumentLists(self,
            references=self.recent_documents, max_recent=MAX_RECENT, reopen=reopen_reference)
        if primary is self and models is None:
            # Unlocking a connection sorts its older saved data to it.
            from ..settings.saved_data import watch_unlocks
            watch_unlocks(self)
        restart =self.preferences.values['document_restart']
        if models is None and restart != 'keep_open':
            self.clear_restored_documents()
        if restart != 'resume':
            self.workspace.active = None
        restored_document = self.workspace.sessions.get(self.workspace.active)
        self.pending_reader_restore = None
        if hasattr(self, 'scene_manager'):
            self.scene_manager.owners.attach(self.window_id, self)
            self.scene_manager.bind_workspace(self.window_id, self)
        return restored_document

    def original_window(self):
        return getattr(getattr(self, 'scene_manager', None), 'app', self)

    def _prepare_startup_editor(self):
        self.text_views = {}
        from ..ui.layout_participants import participants
        from ..documents.managed import reflow_text_views
        participants(self).register('text-readers', self, reflow_text_views, order=60)
        self.current = None
        self.loading = True
        self.labels = {}
        self.editor_view = TextEditorView(self)
        self.editor_view.bind()

    def _prepare_startup_navigation(self):
        self.native_host = NativeNavigationHost(DESTINATION_ITEMS, on_select=self.select_destination)
        self.native_host.workspace_owner = self
        self.routes = MobileRoutes(self, self.native_host, guard=self.checkpoint, changed=self.route_changed,
                             intent=self.mark_navigation)
        self.adaptive = AdaptiveWorkspace(self)
        self.routes.on_render = self.adaptive.render
        self.navigation = self.native_host.root
        for body in self.native_host.bodies.values():
            body._notebook_thumbnail_appearance_changed = self.schedule_notebook_thumbnail_refresh
        self.body = self.routes.body()
        if not hasattr(self, '_startup_window'):
            from features.notebooks.mobile.ios_input_window import main_window_class
            window_class = getattr(self, 'window_class', None) or main_window_class(self)
            self.main_window = window_class(title='Logistics', content=self.navigation)
        self.main_window.on_lose_focus = self.checkpoint
        self.main_window.on_resize = self.resize_workspace
        if not hasattr(self, 'scene_manager'):
            from ..platform.ios.window_scenes import install_scenes
            install_scenes(self)
        self.scene_manager.activate()
        self.on_exit = self.exit_app

    def _restore_startup_documents(self, restored_document):
        self.refresh_documents()
        self.loading = False
        if (restored_document is not None and restored_document.provider == 'managed-text'
                and not getattr(self, '_async_startup', False)):
            self.open_document(restored_document.resource)

    def _prepare_startup_workspace(self):
        if not getattr(self, '_async_startup', False):
            self.show_documents_hub()
            self.folder_controller().show_folder_picker(initialize=False)
        self.show_home()
        self.save_workspace(capture=False)

    def _attach_startup_window(self, restored_document):
        if hasattr(self, 'startup_screen'):
            self.startup_screen.cover_workspace(self)
            self.startup_screen.restore_chrome(self)
        self.main_window.content = self.navigation
        self.main_window.show()
        from ..ui.keyboard import install as install_keyboard
        install_keyboard(self)
        from ..privacy.screen_privacy import ScreenPrivacy
        self.screen_privacy = ScreenPrivacy(self)
        from ..system.audio_output import for_app
        for_app(self)
        self.native_host.install(self.main_window)
        from .navigation import install_destination_icons, install_apple_selection
        install_destination_icons(self.native_host)
        install_apple_selection(self)
        from .navigation import sync_feature_destinations
        sync_feature_destinations(self)
        self.routes.install()
        self.refresh_native_theme()
        self.adaptive.install()
        from ..ui.snow import SeasonalSnow
        self.seasonal_snow = SeasonalSnow(self)
        self.seasonal_snow.clock_changed()
        from ..ui.fold_layout import install as install_fold_layout
        install_fold_layout(self)
        from commonUtils.ui.native.memory import MemoryPressure
        self.memory_pressure = MemoryPressure(self, on_pressure=self.release_disposable_resources,
                                              on_configuration=self.native_configuration_changed)
        if restored_document is not None and not restored_document.transient:
            if restored_document.provider == 'library':
                self.workspace.active = restored_document.id
                self.show_documents_hub()
                self.startup_document_task = self.loop.create_task(self.resume_library_session(restored_document))
            elif restored_document.provider == 'notebook':
                from features.notebooks.mobile.documents import open_notebook
                self.show_documents_hub()
                self.startup_document_task = self.loop.create_task(open_notebook(self, key=restored_document.resource, destination='documents'))
            elif restored_document.provider == 'managed-text':
                if self.current is not None or (getattr(self, '_async_startup', False)
                                                and self.open_document(restored_document.resource)):
                    self.show_documents(resume=True, destination='documents')
        self.save_workspace()

        from ..system.incoming_files import start_receiving
        start_receiving(self)

    def feature_enabled(self, name):
        from services.mobile_features import enabled
        return enabled(self.preferences, name)

    def require_feature(self, name, *, destination=None, present=True):
        from .feature_settings import require
        return require(self, name, destination=destination, present=present)

    def acquire_awake_lease(self):
        """Provide foreground idle-sleep ownership to feature workflows."""
        from ..system.keep_awake import AwakeLease
        return AwakeLease(self)

    def set_feature_enabled(self, name, value, *, refresh=True):
        from .feature_settings import set_enabled
        return set_enabled(self, name, value, refresh=refresh)

    def require_document_feature(self, name, *, kind=None, copies=None):
        from services.mobile_features import document_feature
        feature = document_feature(name, kind)
        if feature is not None and not self.require_feature(feature):
            return False
        if copies is not None:
            from services.documents.mobile_reading import reading_capabilities
            required = reading_capabilities(copies).required_feature
            if required is not None and not self.require_feature(required):
                return False
        return True

    def select_destination(self, destination):
        if destination == 'chat' and self.window_id != 'primary':
            self.show_window_boundary()
            return False
        if destination == 'chat' and not self.feature_enabled('lm'):
            return False
        if not self.checkpoint(save_workspace=False):
            return False
        origin = self.native_host.state.destination
        if destination != origin:
            screens = self.routes.screens[origin]
            transfer = next((i for i, (route, *_) in enumerate(screens)
                             if route in ('transfers', 'transfer-detail')), None)
            if transfer is not None:
                self.routes.trim(origin, transfer)
                self.routes.render(origin)
        if destination != 'files':
            self.comic_batch_controller().retire_private_comic_batch()
        self.mark_navigation()
        self.save_workspace()
        adaptive = getattr(self, 'adaptive', None)
        if destination == self.native_host.state.destination:
            # Reselecting any tab returns to its root without closing retained
            # document/chat sessions or asking for a reader-close decision.
            if adaptive is not None and destination in adaptive.menu_open:
                adaptive.menu_open[destination] = False
            if destination == 'documents':
                self.pending_reader_restore = None
                self.show_documents_hub()
                return True
            cancel = getattr(self.transfer_controller(), '_cancel_transfer_review', None)
            if destination == 'files' and cancel is not None:
                cancel()
            if destination == 'chat':
                chat = self.chat_controller()
                if (getattr(chat, 'chat_drawer_open', False)
                        and adaptive is not None and adaptive.width() < 640):
                    chat.toggle_chat_conversations()
            if destination == 'settings' and hasattr(self, 'settings_navigation'):
                self.settings_navigation.detail_requested = False
            self.routes.trim(destination, 0)
            self.routes.render(destination)
        if destination == 'chat' and not self.routes.screens['chat']:
            self.chat_controller().show_chat(present=False)
        if destination == 'settings':
            self.show_settings(present=False, preserve_category=True)
        self.hub_controller().refresh_hub(destination)
        if (destination == 'documents' and adaptive is not None and adaptive.split is not None
                and adaptive.in_detail and adaptive.detail_routes):
            self.body = adaptive.detail_routes[-1][1]
        else:
            self.body = self.routes.body(destination)
        if adaptive is not None:
            # Tab selection callbacks run before the host commits destination.
            # Render the new root and its toolbar against the selected tab.
            adaptive.render(destination=destination)
        from ..reading.reader_chrome import sync_comic_chrome
        sync_comic_chrome(self, self.body, destination=destination)
        # Material selection is reported before the shared destination commits.
        self.routes.sync_back(destination)
        if destination != origin:
            from ..files.browser import schedule_visible_file_browser_refresh
            schedule_visible_file_browser_refresh(self)
        key = self.pending_reader_restore
        if destination == 'documents' and key is not None:
            self.pending_reader_restore = None
            session = self.workspace.sessions.get(key)
            if session is not None and self.workspace.active == key:
                self.loop.create_task(self.resume_library_session(session))
        self.schedule_reader_resume()
        return True

    def schedule_reader_resume(self):
        from ..reading.epub_resume import resume_visible_reader
        self.loop.call_soon(resume_visible_reader, self)

    def _flush_reader_progress(self):
        private = getattr(self, 'private_sessions', None)
        if private is not None:
            private.flush_visible_progress()
        readers = getattr(self, 'readers', None)
        if readers is not None:
            readers.flush_progress()

    def mark_navigation(self):
        self._flush_reader_progress()
        from features.books.mobile.markdown_speech import stop_markdown_speech
        stop_markdown_speech(self)
        self.navigation_generation += 1

    def _cancel_abandoned_cloud_listing(self, body):
        """Leaving a remote folder that is still loading cancels that load.

        Any other screen or tab counts as leaving; the browser keeps the folder
        it showed before. Downloads and other remote work are left alone.
        """
        from .routes import contains
        cloud = self.__dict__.get('_cloud_controller')
        workflow = getattr(cloud, 'browser_workflow', None)
        abandon = getattr(getattr(workflow, 'state', None), 'abandon_listing', None)
        view = getattr(cloud, 'cloud_view', None) if cloud is not None else None
        if abandon is not None and view is not None and not contains(body, view):
            abandon()

    def route_changed(self, body):
        from features.books.mobile.markdown_speech import stop_markdown_speech
        stop_markdown_speech(self)
        self.body = body
        from .routes import contains
        for overlay in tuple(getattr(self, '_speech_overlays', ())):
            owner = getattr(overlay, 'chapter_owner', None)
            if owner is not None and not contains(body, owner):
                overlay.panel.hide()
        from ..files.browser import sync_browser_population
        sync_browser_population(self, body)
        self._cancel_abandoned_cloud_listing(body)
        if self.native_host.state.destination == 'settings' and hasattr(self, 'settings_navigation'):
            self.settings_navigation.reflow()
        comics = self.comic_batch_controller()
        batch = getattr(comics, 'private_comic_batch', None)
        if batch is not None and batch.view is not None and batch.view not in body.children:
            comics.retire_private_comic_batch()
        # UIKit Back/swipe callbacks also need to restore the retained toolbar.
        self.loop.call_soon(self.adaptive.render)
        private = getattr(self, 'private_sessions', None)
        if private is not None and getattr(self, 'files_view', None) in body.children:
            # Native Back does not call show_view. Apply the same hidden private
            # preview/image cleanup while retaining drafts and their sessions.
            private.suspend()
        from ..reading.reader_chrome import sync_comic_chrome
        sync_comic_chrome(self, body)
        if (hasattr(self, 'editor_view') and self.editor_view.session is not None
                and self.document_view in body.children):
            self.editor_view.session.view['markdown_mode'] = 'edit'
        self.schedule_reader_resume()

    def resize_workspace(self, widget=None, *args, **kwargs):
        from ..ui.layout_events import defer_host_resize
        if defer_host_resize(self, widget, lambda current: LogisticsMobile._resize_workspace_now(self, current)):
            return
        LogisticsMobile._resize_workspace_now(self, widget)

    def _resize_workspace_now(self, widget=None):
        if not getattr(self, 'active_host', True) and not getattr(self, '_reset_scheduled', False):
            return
        if (getattr(self, '_startup_in_progress', False)
                and not getattr(self, '_startup_layout_ready', False)):
            return
        from ..ui.layout_events import native_resize_changed
        if not native_resize_changed(self, widget):
            return
        snow = getattr(self, 'seasonal_snow', None)
        if snow is not None:
            snow.resize()
        from ..ui.keyboard import fit_editors
        fit_editors(self)
        from ..settings.forms import fit_section
        if getattr(self, '_reset_scheduled', False):
            content = self.main_window.content
            fit_section(content.content if isinstance(content, toga.ScrollContainer) else content,
                        self.main_window.size.width)
            return
        for overlay in tuple(getattr(self, '_speech_overlays', ())):
            overlay.reposition()
        if self.native_host.state.destination == 'settings' and hasattr(self, 'settings_navigation'):
            self.settings_navigation.reflow()
        self.adaptive.render()
        if getattr(self, '_focus_navigation_active', False):
            from ..reading.reader_chrome import sync_document_tabs
            sync_document_tabs(self, self.body, fullscreen=self._reader_chrome_hidden)
        from ..ui.fold_layout import sync_epub_geometry
        sync_epub_geometry(self)
        from ..ui.layout_participants import LayoutFrame, participants
        participants(self).reflow(LayoutFrame(self.main_window.size.width, self.adaptive.content_width))
        from ..ui.layout_events import notify_layout
        self.loop.call_soon(notify_layout, self)

    def refresh_native_theme(self):
        from ..ui.appearance import refresh_appearance, native_theme_configuration
        from ..files.browser_preview import refresh_notebook_thumbnails
        refresh_appearance(self)
        refresh_notebook_thumbnails(self)
        enabled = self.preferences.values.get('android_eink') != 'true'
        editors = [owner.editor for owner in self.text_views.values()]
        private = getattr(self, 'private_sessions', None)
        if private is not None:
            editors.extend(owner.crypt_text for owner in private.controllers.values() if hasattr(owner, 'crypt_text'))
        for editor in editors:
            if hasattr(editor, 'highlighting'):
                editor.highlighting = enabled
                editor.changed(notify=False)
        self._native_theme_configuration = native_theme_configuration(self)

    def schedule_notebook_thumbnail_refresh(self):
        from ..files.browser_preview import refresh_notebook_thumbnails
        self.loop.call_soon(refresh_notebook_thumbnails, self)

    def show_view(self, view, *, checkpoint=True, destination=None, route=None, title='', root=False,
                  retain_private=None):
        target = destination or self.native_host.state.destination
        if target == 'settings' and not root and not hasattr(self, 'settings_navigation'):
            self.show_settings(present=False)
        self.comic_batch_controller().retire_private_comic_batch(view=view)
        privacy = getattr(self, 'screen_privacy', None)
        if privacy is not None:
            privacy.refresh()
        if checkpoint and not self.checkpoint():
            return False
        self.mark_navigation()
        target = destination or self.native_host.state.destination
        self.bind_reader_exit(view, route, target)
        if self.routes.apple:
            from ..platform.ios.toolbar import prepare_form
            form_actions = {
                'chat-settings': dict(primary='Save & return to chat', back='Back to conversation'),
                'transfer-settings': dict(primary='Save settings', cancel='Cancel'),
                'unlock-credential': dict(primary='Unlock', cancel='Cancel'),
                'transfers': dict(back='Back'),
                'local-push': dict(cancel='Cancel'),
            }
            if route in form_actions:
                prepare_form(view, **form_actions[route])
            elif route and route.endswith(':metadata'):
                prepare_form(view, primary='Save metadata', back='Return to reading')
            elif route and route.endswith((':layout', ':appearance')):
                prepare_form(view, primary='Apply and return')
        view = self.adaptive.prepare(view, target, route=route, root=root)
        private = getattr(self, 'private_sessions', None)
        if private is not None:
            owner = private.active
            if owner is None or view not in (getattr(owner, 'crypt_view', None), getattr(owner, 'crypt_metadata_view', None)):
                private.suspend(except_owner=retain_private)
        searching = any(route.startswith(('search:', 'search-folder:'))
                        for route, _, _ in self.routes.screens[target])
        if self.adaptive.split is not None and target == 'documents' and not root and not searching and not hasattr(view, '_search_route'):
            self.routes.retire_other_presentations(view, target, 'editor' if route == 'preview' else route)
            self.native_host.activate('documents')
            self.adaptive.present(view, route=route, title=title)
            from ..reading.reader_chrome import sync_comic_chrome
            sync_comic_chrome(self, self.body)
            if privacy is not None:
                privacy.refresh()
            return True
        self.routes.show(view, destination=destination, route=route, title=title, root=root)
        if root and target == 'documents':
            self.adaptive.show_list()
        if privacy is not None:
            privacy.refresh()
        return True

    def show_home(self, widget=None, **kwargs):
        self.show_view(self.hub_controller().build_home(), destination='home', root=True)

    def show_locations(self, widget=None, **kwargs):
        self.folder_controller().show_folder_picker()

    async def show_local_location(self, widget=None, **kwargs):
        return await self.show_files()

    async def show_home_files(self, widget=None, **kwargs):
        # A local shortcut must not wait for credentials or reuse a previous
        # remote/private location and its search filter.
        self.show_locations()

    def show_documents_hub(self, widget=None, *, collection=None, library=None, **kwargs):
        if not self.checkpoint():
            return False
        hub = self.hub_controller()
        if collection is not None:
            hub.documents_view = collection
            hub.document_library = library
        return self.show_view(hub.build_documents_hub(), checkpoint=False,
                              destination='documents', root=True)

    def stored_document_opener(self, resource):
        def activate(widget=None, **kwargs):
            if self.checkpoint():
                if self.open_document(resource):
                    self.show_documents(resume=True)
        return activate

    def session_opener(self, key):
        def activate(widget=None, **kwargs):
            session = self.workspace.sessions.get(key)
            if session is not None and self.checkpoint():
                if not self.document_available(session.identity):
                    return
                if session.provider == 'notes-library':
                    owner = getattr(self, 'vault_browser', None)
                    if owner is not None and owner.session is session:
                        owner.present()
                    else:
                        self.show_unavailable_session(key)
                    return
                self.adaptive.focus_session(key)
                if session.provider == 'notebook':
                    from features.notebooks.mobile.documents import open_notebook
                    self.loop.create_task(open_notebook(self, key=session.resource))
                elif session.provider == 'library':
                    self.loop.create_task(self.resume_library_session(session))
                elif session.provider == 'credential-reference':
                    self.loop.create_task(self.credential_document_lists.open(session))
                elif session.provider == 'provider-session':
                    self.provider_sessions().activate(session.id)
                else:
                    if self.open_document(session.resource):
                        self.show_documents(resume=True)
                    else:
                        self.show_unavailable_session(key)
        return activate

    async def resume_library_session(self, session):
        destination = self.native_host.state.destination
        try:
            await self.open_book(session.resource)
        except (OSError, ValueError, KeyError, TypeError):
            if (session.id in self.workspace.sessions and self.workspace.active == session.id
                    and self.native_host.state.destination == destination):
                self.show_unavailable_session(session.id)

    def show_unavailable_session(self, key):
        box = toga.Box(style=Pack(direction=COLUMN, margin=16, flex=1))
        box.add(toga.Label('Document unavailable', style=Pack(font_size=18)))
        box.add(toga.Label('Its stored data could not be opened.\nExisting files have been preserved.'))
        box.add(toga.Button('Try again', on_press=self.session_opener(key), style=Pack(height=48)))
        box.add(toga.Button('Remove from open documents', on_press=self.session_closer(key), style=Pack(height=48)))
        box.add(toga.Button('All documents', on_press=self.show_documents_hub, style=Pack(height=48)))
        self.show_view(box, route='unavailable:' + key, title='Unavailable document')

    def session_closer(self, key):
        def close(widget=None, **kwargs):
            self.request_close_session(key)
        return close

    def request_close_session(self, key):
        from ..documents.session_workflows.transitions import transitions_for
        return transitions_for(self).request_close_session(key)

    def cancel_close_session(self, key):
        from ..documents.session_workflows.transitions import transitions_for
        return transitions_for(self).cancel_close_session(key)

    async def request_delete_document(self, key):
        owner = self.text_views.get(key)
        if owner is None or key not in self.workspace.sessions:
            return False
        try:
            if len(self.scene_manager.owners.hosts) > 1:
                raise ValueError('Close other app windows before deleting a document.')
            warning = ('Are you sure you want to close and delete this document? '
                       'Its saved content and recovery copy will be permanently removed from this device.')
            if owner.document.modified:
                warning += ' Your unsaved changes will be lost.'
            from services.documents.authoring.document_dialogs import DocumentDialog
            if await prompt_choose(self.main_window, DocumentDialog(
                    'Delete ' + owner.document.name + '?', warning, delete=True)) != 'delete':
                return False
            if not self.active_host or self.text_views.get(key) is not owner or key not in self.workspace.sessions:
                return False
            if len(self.scene_manager.owners.hosts) > 1:
                raise ValueError('Close other app windows before deleting a document.')
            closing = self.__dict__.setdefault('_reader_closing', set())
            if self.visible_reader() == key:
                closing.add(key)
            try:
                return self.close_session(key, choice='delete')
            finally:
                closing.discard(key)
        except (OSError, ValueError) as error:
            owner.status.text = 'Could not delete; document retained: ' + str(error)
            return False

    def close_session(self, key, *, choice='keep'):
        from ..documents.session_workflows.transitions import transitions_for
        closed = transitions_for(self).close(key, choice=choice).committed
        if closed:
            from ..documents.completion import refresh_browsers
            refresh_browsers(self)
        return closed

    def save_workspace(self, *, capture=True):
        if not self.active_host:
            return
        if capture:
            self.editor_view.capture()
        for view in self.text_views.values():
            view.session.transient = bool(getattr(view.document, 'private', False))
        try:
            self.credential_document_lists.refresh()
            self.workspace.save()
            active = self.workspace.sessions.get(self.workspace.active)
            self.recent_documents.remember(active)
            if active is not None and active.provider != 'notebook' and getattr(active, 'history_source', None):
                self.recent_documents.remember_file(active, active.history_source)
            self.scene_manager.save_destination(self)
        except (OSError, ValueError) as error:
            self.recovery_notice.text = str(error)

    def show_documents(self, widget=None, *, resume=False, edit=False, destination=None, **kwargs):
        if not self.require_feature('text_editor'):
            return False
        if self.current is None:
            self.new_document()
        if self.current is None:
            return False
        self.pending_reader_restore = None
        self.workspace.activate(self.editor_view.session.id)
        mode = self.editor_view.session.view.get('markdown_mode',
            'preview' if self.editor_view.session.kind == 'markdown' else 'edit')
        preview = not edit and ((resume and mode == 'preview')
            or (self.editor_view.session.kind == 'markdown' and not resume))
        if preview:
            return self.show_preview(destination=destination)
        self.editor_view.session.view['markdown_mode'] = 'edit'
        return self.show_view(self.document_view, destination=destination, route='editor', title=self.current.name if self.current else 'New document')

    def show_editor_actions(self, owner, *, menu=None):
        menu = menu or owner.actions
        box = toga.Box(style=Pack(direction=COLUMN, margin=12))
        from ..ui.action_menu import command_groups
        for index, group in enumerate(command_groups(menu.actions)):
            if index:
                box.add(toga.Divider(style=Pack(margin_top=8, margin_bottom=8)))
            for title, action in group:
                def command(widget=None, target=action, **kwargs):
                    menu.invoke(target)
                box.add(toga.Button(title, on_press=command, style=Pack(height=48)))
        self.show_view(toga.ScrollContainer(horizontal=False, content=box, style=Pack(flex=1)), route='actions', title='Document actions')

    def show_settings(self, widget=None, *, present=True, rebuild=False, preserve_category=False, **kwargs):
        from ..settings.navigation import SettingsNavigation
        from ..settings.categories import settings_sections
        from ..ui.appearance import batch_surfaces
        revision = self.original_window().preferences.values
        rebuild = rebuild or getattr(self, '_settings_preferences', None) is not revision
        # Native controls receive several default/intermediate styles while
        # building. Paint only their final appearance, before presenting them.
        with batch_surfaces():
            if rebuild or not hasattr(self, 'settings_navigation'):
                for name in ('font_choice', 'markdown_font_size_choice', 'text_font_size_choice', 'epub_font_size_choice', 'markdown_justify_choice', 'epub_justify_choice'):
                    self.__dict__.pop(name, None)
                previous = getattr(self, 'settings_navigation', None)
                self.settings_navigation = SettingsNavigation(self, settings_sections(self))
                self._settings_preferences = revision
                if preserve_category and previous is not None:
                    self.settings_navigation.restore_selection(previous)
            # Fit before mounting to avoid repeatedly laying out visible rows.
            self.settings_navigation.reflow()
        if present:
            self.show_view(self.settings_navigation, destination='settings', root=True)
        else:
            # Native tab-selection callbacks must not activate another tab or
            # recursively dispatch selection while its adapter is committing it.
            view = self.adaptive.prepare(self.settings_navigation, 'settings', root=True)
            root = self.routes.roots['settings']
            if list(root.children) != [view]:
                for child in list(root.children):
                    root.remove(child)
                root.add(view)
        if preserve_category:
            self.settings_navigation.restore_detail_scroll()

    def refresh_document_overview(self):
        # Replace only the retained root, including when a detail is open.
        # Presenting a new root route would discard the editor's navigation.
        self.refresh_documents()
        root = self.routes.roots['documents']
        view = self.hub_controller().build_documents_hub()
        view = self.adaptive.prepare(view, 'documents', root=True)
        for child in list(root.children):
            root.remove(child)
        root.add(view)

    def change_seasonal_snow(self, widget, **kwargs):
        from ..settings.forms import save_boolean_switch
        if not save_boolean_switch(self.preferences, widget, 'seasonal_snow', self.change_seasonal_snow, self.settings_status):
            return
        self.seasonal_snow.refresh()
        self.settings_status.text = ''

    def change_android_eink(self, widget, **kwargs):
        from ..settings.forms import save_boolean_switch
        if not save_boolean_switch(self.preferences, widget, 'android_eink', self.change_android_eink, self.settings_status):
            return
        from ..ui.appearance import configure_android_eink
        configure_android_eink(self)
        self.refresh_native_theme()
        self.settings_status.text = ''

    def change_session_speech(self, widget, **kwargs):
        from ..settings.forms import save_boolean_switch
        if not save_boolean_switch(self.preferences, widget, 'session_speech_when_locked', self.change_session_speech, self.settings_status):
            return
        from features.books.mobile.media_controls import settings_changed
        settings_changed(self)
        self.settings_status.text = ''

    def change_playlist_speech(self, widget, **kwargs):
        from ..settings.forms import save_boolean_switch
        if not save_boolean_switch(self.preferences, widget, 'playlist_speech_when_locked',
                                   self.change_playlist_speech, self.settings_status):
            return
        from features.books.mobile.media_controls import settings_changed
        settings_changed(self)
        self.settings_status.text = ''

    def save_preferences(self, widget=None, **kwargs):
        try:
            from ..reading.font_scaling import FONT_KEYS, refresh
            previous_fonts = tuple(self.preferences.values[key] for key in FONT_KEYS)
            alignment_keys = ('markdown_justify', 'epub_justify')
            previous_alignment = tuple(self.preferences.values[key] for key in alignment_keys)
            changes = {}
            for key in FONT_KEYS:
                choice = getattr(self, key + '_choice', None)
                if choice is not None:
                    changes[key] = choice.value
            for key in alignment_keys:
                choice = getattr(self, key + '_choice', None)
                if choice is not None:
                    changes[key] = 'true' if choice.value else 'false'
            self.preferences.save(**changes)
            if (tuple(self.preferences.values[key] for key in FONT_KEYS) != previous_fonts
                    or tuple(self.preferences.values[key] for key in alignment_keys) != previous_alignment):
                refresh(self)
            self.settings_status.text = ''
        except (OSError, ValueError) as error:
            self.settings_status.text = str(error)

    def reload_preferences(self, widget=None, **kwargs):
        self.preferences.reload()
        from ..privacy.clipboard import controller
        policy = controller(self)
        if policy is not None:
            policy.publish()
        from ..ui.palette import set_accent
        set_accent(self.preferences.values['accent_hue'], self.preferences.values['accent_saturation'])
        from ..reading.magnifier import refresh
        refresh(self.preferences)
        from ..ui.appearance import configure_android_eink
        configure_android_eink(self)
        self.refresh_native_theme()
        self.folder_controller().refresh_folder_visibility()
        from ..reading.font_scaling import refresh
        refresh(self)
        self.refresh_document_overview()
        self.show_settings(rebuild=True)

    def checkpoint(self, *args, save_workspace=True, **kwargs):
        picker = getattr(self, '_editor_picker', None)
        if picker is not None and picker.moving():
            return False
        self._flush_reader_progress()
        if getattr(self, '_startup_in_progress', False) and not hasattr(self, 'current'):
            return True
        if getattr(self, '_reset_scheduled', False):
            return True
        if not self.active_host:
            return False
        chat = self.chat_controller()
        if hasattr(chat, 'chat_current') and not chat.checkpoint_chat():
            return False
        try:
            self.store.flush_checkpoints()
            self.credential_document_lists.flush_writes()
        except (OSError, ValueError) as error:
            self.status.text = 'Could not preserve edits: ' + str(error)
            return False
        if self.current is None or self.loading:
            return True
        if getattr(self.current, 'private', False):
            self.status.text = 'This draft is session-only. Save it before leaving.'
            return not self.current.modified
        try:
            self.store.checkpoint(self.current)
            if save_workspace:
                self.save_workspace()
            return True
        except (OSError, ValueError) as error:
            self.status.text = 'Could not preserve edits: ' + str(error)
            return False

    def exit_app(self, app, **kwargs):
        from .lifecycle import exit_app
        return exit_app(self, app, **kwargs)

    def native_configuration_changed(self):
        if self.active_host:
            from ..ui.appearance import native_theme_configuration
            configuration = native_theme_configuration(self)
            # Android sends this callback for rotation as well as theme changes.
            # Layout has its own native notifications; avoid repainting every
            # retained control and editor when the palette is unchanged.
            if (configuration is not None
                    and configuration == getattr(self, '_native_theme_configuration', None)):
                return
            self.refresh_native_theme()

    def release_disposable_resources(self):
        from .lifecycle import release_disposable_resources
        return release_disposable_resources(self)

    def cancel_cloud(self, widget=None, **kwargs):
        picker = getattr(self, '_editor_picker', None)
        if picker is not None:
            picker.cancel()
        transfer = getattr(self, '_transfer_controller', None)
        if transfer is not None:
            review = getattr(transfer, '_cancel_transfer_review', None)
            if review is not None:
                review()
            cancelled = getattr(transfer, '_transfer_cancel', None)
            if cancelled is not None:
                cancelled.set()
        return self.cloud_controller().cancel_cloud(widget, **kwargs)

    saved_files_message = OwnedAttribute('saved_files', 'saved_files_message')
    saved_files_status = OwnedAttribute('saved_files', 'saved_files_status')
    saved_files_summary = OwnedAttribute('saved_files', 'saved_files_summary')

    def saved_files(self):
        from ..settings.saved_files import SavedFilesController
        if not hasattr(self, '_saved_files'):
            self._saved_files = SavedFilesController(self)
        return self._saved_files

    def show_saved_files(self, widget=None, **kwargs):
        return self.saved_files().show_saved_files(widget, **kwargs)

    async def delete_saved_file(self, key):
        return await self.saved_files().delete_saved_file(key)

    async def delete_all_saved_files(self, widget=None, **kwargs):
        return await self.saved_files().delete_all_saved_files(widget, **kwargs)

    def editor_picker(self):
        from ..documents.pickers.editor_picker.picker import EditorPicker
        if not hasattr(self, '_editor_picker'):
            self._editor_picker = EditorPicker(self)
        return self._editor_picker

    def finish_save_as_source(self, source_document):
        if self.current is source_document:
            self.loading = True
            try:
                self.editor.value = source_document.text
            finally:
                self.loading = False
        source_document.private = False
        self.store.checkpoint(source_document)

    async def open_local_document(self, path, *, destination=None):
        from ..documents.sources import open_local_document
        return await open_local_document(self, path, destination=destination)

    async def open_download(self, widget=None, *, path=None, destination=None, **kwargs):
        if path is None:
            return await self.cloud_controller().open_download(widget, destination=destination, **kwargs)
        if not self.require_document_feature(str(path)):
            return False
        from ..documents.window_owners import local_open_available
        if not await local_open_available(self, path):
            return False
        from ..documents.sources import opening_status
        from ..documents.sources import open_local_document
        with opening_status(self, dict(path=str(path)), destination=destination):
            await asyncio.sleep(0)
            return await open_local_document(self, path, destination=destination)

    def provider_sessions(self):
        from ..documents.providers.private_sessions import PrivateSessions
        if not hasattr(self, 'private_sessions'):
            self.private_sessions = PrivateSessions(self)
        return self.private_sessions

    def hold_document(self, provider, path):
        from services.access_policy import session_only
        from services.documents.storage import DocumentPolicy
        from ..documents.window_owners import hold_document
        private = not DocumentPolicy.for_provider(provider).persistent or session_only(provider)
        return hold_document(self, provider, path, private=private)

    @property
    def protection(self):
        from ..privacy.protection import for_app
        return for_app(self)

    @property
    def clipboard(self):
        from ..privacy.clipboard import controller
        return controller(self)

    async def open_crypt(self, widget=None, *, copies=None, key=None, prepared=None, destination=None,
                         privacy_gate=None, edit=False, password=None, **kwargs):
        copies = copies or self.cloud_controller().crypt_copies
        if key is None:
            cloud = self.cloud_controller()
            key = cloud.crypt_labels.get(cloud.crypt_selector.value)
        if key is None:
            return False
        from commonUtils.archives.zip_access import ArchivePasswordError
        from ..documents.sources import opening_status, opening_ready
        from ..documents.window_owners import hold_document
        origin_destination = destination or self.native_host.state.destination
        generation = self.navigation_generation
        release = None
        sessions = self.provider_sessions()
        try:
            if len(self.scene_manager.owners.hosts) > 1:
                try:
                    release = hold_document(self, copies, key)
                except (ValueError, OSError) as error:
                    return await sessions.opening_rejected(str(error))
            with opening_status(self, dict(key=key), destination=destination):
                if not await opening_ready(self):
                    return False
                supplied_password = {} if password is None else {'password': password}
                return await sessions.open(copies, key, prepared=prepared, destination=destination,
                                           privacy_gate=privacy_gate, edit=edit, **supplied_password)
        except ArchivePasswordError as error:
            if self.active_host and self.navigation_generation == generation:
                from ..reading.reader_host import show_archive_unlock
                show_archive_unlock(self, copies, key, error, destination=origin_destination,
                                    privacy_gate=privacy_gate, edit=edit)
            return False
        finally:
            if release:
                release()

    def private_dirty(self):
        return self.provider_sessions().dirty()

    def clear_private_reader(self, *, discard=False):
        from features.notebooks.mobile.documents import prepare_notebook_lock
        if not prepare_notebook_lock(self, discard=discard):
            return False
        return self.provider_sessions().clear(discard=discard)

    def resume_crypt(self, widget=None, **kwargs):
        owner = self.provider_sessions().active
        if owner is not None:
            return owner.resume_crypt()

    async def save_crypt(self, widget=None, **kwargs):
        owner = self.provider_sessions().active
        if owner is not None:
            return await owner.save_crypt()

    def edit_crypt_metadata(self, widget=None, **kwargs):
        owner = self.provider_sessions().active
        if owner is not None:
            return owner.edit_crypt_metadata()

    async def save_crypt_metadata(self, widget=None, **kwargs):
        owner = self.provider_sessions().active
        if owner is not None:
            return await owner.save_crypt_metadata()

    async def read_crypt_page(self, widget=None, **kwargs):
        owner = self.provider_sessions().active
        if owner is not None:
            return await owner.read_crypt_page()

    def close_crypt(self, widget=None, **kwargs):
        owner = self.provider_sessions().active
        if owner is not None:
            return owner.close_crypt()

    def discard_crypt(self, widget=None, **kwargs):
        owner = self.provider_sessions().active
        if owner is not None:
            return owner.discard_crypt()

    def request_provider_close(self, owner):
        async def save():
            if owner.session.id not in self.workspace.sessions or self.cloud_controller().cloud_busy:
                return
            if owner.crypt_metadata_fields:
                await owner.save_crypt_metadata()
            else:
                await owner.save_crypt()
            if not owner.private_dirty():
                await close()

        async def close(*, discard=False):
            progress = getattr(owner, '_provider_progress', None)
            if progress is not None:
                progress.sample_surface()
                await progress.flush()
            key = owner.session.id
            if self.active_host and key in self.workspace.sessions:
                self.close_session(key, choice='discard' if discard else 'keep')

        return self.document_close_dialog(owner.session.id, owner.session.title,
            save, lambda: close(discard=True))


def main():
    return LogisticsMobile('Logistics Mobile', 'io.github.ispaure.logisticsmobile')
