"""The ordered steps LogisticsMobile.startup runs: storage, preferences, documents, navigation and the window."""

import asyncio
from pathlib import Path

import toga

from commonUtils.ui.native.navigation import NativeNavigationHost
from features.text_editor.editing.mobile.editor_view import TextEditorView

from ..documents.private_text import DocumentStore
from ..documents.workspace import Workspace
from ..documents.workspace_navigation import WorkspaceNavigation as AdaptiveWorkspace
from .navigation import DESTINATION_ITEMS
from .preferences import Preferences
from .routes import MobileRoutes


class ApplicationStartup:
    """Prepare storage, preferences, documents, navigation and the main window at launch."""

    def startup(self):
        backend = type(self._impl).__module__
        if backend.startswith('toga_iOS.'):
            from ..platform.ios.cycle_collection import (
                bind_ios_timer_ownership,
                bind_ui_cycle_collection,
            )
            bind_ios_timer_ownership()
            bind_ui_cycle_collection(self.loop)
        if toga.Command.ABOUT in self.commands:
            del self.commands[toga.Command.ABOUT]
        from ..ui.appearance.backend_install import install_appearance
        install_appearance(self)
        self._startup_in_progress = True
        native = backend.startswith(('toga_iOS.', 'toga_android.'))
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
        from .lifecycle import lifecycle
        from .startup import load_startup_models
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

            from ..files import (
                location_stores,  # noqa: F401  (registers the mobile stores)
            )
            copies = None
            try:
                from services.documents.collection_drive import collection_path
                from services.documents.phone_storage_paths import enabled
                copies = collection_path(private) if enabled(private) else None
            except (OSError, ValueError, RuntimeError):
                pass  # Unsorted history stays under This device until reopened.
            LocationCache(mobile_root(private), private, mobile=True).migrate(
                cache_directory=private / 'Cache', copies_root=copies)
        if backend.startswith('toga_iOS.') and self.storage_root is None:
            from mobile.platform.ios.storage_migration import prepare_ios

            from .reset import finish_ios_reset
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
        primary = ApplicationStartup.original_window(self)
        if primary is not self:
            from .preferences import WindowPreferences
            preferences = WindowPreferences(primary.preferences, self)
        else:
            preferences = models['preferences'] if models is not None else Preferences(root)
        owner.require_startup_claim(identity)
        self.preferences = preferences
        backend = type(self._impl).__module__
        if primary is self:
            from services.skins import media
            media.configure(media.MediaPreferences.read(preferences.values.get))
        if primary is self and backend.startswith(('toga_iOS.', 'toga_android.')):
            from services.documents.raster.pipeline import apply_mobile_preferences
            from services.documents.raster.mobile.presentation import install
            apply_mobile_preferences(preferences.values)
            install(backend)
        # Sub-feature slots follow the saved switches from the first document on.
        from services.mobile_features import publish_sub_features
        publish_sub_features(self.preferences)
        # Reading lends its PDF reader to Notes Library's file preview.
        from features.reading.pdf.embedding import install as lend_pdf_reader
        lend_pdf_reader()
        from ..privacy.clipboard import install as install_clipboard
        install_clipboard(self)
        from ..ui.palette import set_accent
        set_accent(self.preferences.values['accent_hue'], self.preferences.values['accent_saturation'])
        from ..ui.appearance.theme import configure_android_eink
        configure_android_eink(self)
        return models, workspace_root

    def _prepare_startup_documents(self, root, models, workspace_root):
        from commonUtils.ui.native.password_input import PasswordInput

        from ..files.browser_location import BrowserStatusLabel
        self.document_status = BrowserStatusLabel(value='')
        self.document_password = PasswordInput()
        self.store = models['store'] if models is not None else DocumentStore(root / 'Documents')
        if models is None:
            from mobile.app.local_reference_upgrade import (
                upgrade_local_references,
            )
            upgrade_local_references(root)
        from ..hubs.recent_documents import MAX_RECENT, RecentDocuments
        primary = ApplicationStartup.original_window(self)
        self.recent_documents = models['recent'] if models is not None else RecentDocuments(
            workspace_root, private_root=root, shared=primary.recent_documents if primary is not self else None)
        self.workspace = models['workspace'] if models is not None else Workspace(workspace_root)
        self._startup_display = models['display'] if models is not None else {}
        from features.rclone.remote.mobile.document_lists import (
            CredentialDocumentLists,
            forget_cache,
        )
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
            self.workspace.note_reference = None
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
        from ..documents.managed import reflow_text_views
        from ..ui.layout_participants import participants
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
            from features.notebooks.ink.mobile.pencil.input_window import main_window_class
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
        if hasattr(self, 'startup_screen'):
            self.startup_screen.retain_workspace_cover()
        from .navigation import install_apple_selection, install_destination_icons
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
                from features.notebooks.documents.mobile.workspace import open_notebook
                self.show_documents_hub()
                self.startup_document_task = self.loop.create_task(open_notebook(self, key=restored_document.resource, destination='documents'))
            elif restored_document.provider == 'managed-text':
                if self.current is not None or (getattr(self, '_async_startup', False)
                                                and self.open_document(restored_document.resource)):
                    self.show_documents(resume=True, destination='documents')
        elif restored_document is None and self.workspace.note_reference is not None:
            # A note in a Notes Library reopens through the same path as Recent.
            from ..hubs.favourites import reopen
            row, self.workspace.note_reference = self.workspace.note_reference, None
            self.show_documents_hub()
            self.startup_document_task = self.loop.create_task(
                reopen(self, row, error_title='Reopen last document'))
        self.save_workspace()

        from ..system.incoming_files import start_receiving
        start_receiving(self)
