"""Mobile composition root, host navigation and aggregate lifecycle guards."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"


import toga
from ..reading.reader_sessions import ReaderWorkspace
from ..documents.managed import ManagedDocumentWorkflows
from services.workflow_host import OwnedAttribute
from .composition.assembly import composed_workflow
from ..documents.providers.provider_ui.provider_ui import ProviderUI
from ..reading.reader_lifecycle import ReaderLifecycle

from features.reading.comics.collection.mobile.workflows import ComicBatchController
from features.lm.mobile.controller import ChatController
from features.rclone.mobile.controller import CloudController
from features.rclone.transfers.mobile.controller import TransferController
from mobile.workspaces.controller import FolderController
from mobile.hubs.controller import HubController
from mobile.settings.storage_controller import StorageController
from .startup_steps import ApplicationStartup
from .screen_switching import ScreenSwitching
from .document_sessions import DocumentSessionCommands
from .preference_changes import PreferenceChanges
from .private_documents import PrivateDocumentCommands


@composed_workflow('comic_batch_controller', ComicBatchController)
@composed_workflow('chat_controller', ChatController)
@composed_workflow('cloud_controller', CloudController)
@composed_workflow('transfer_controller', TransferController)
@composed_workflow('folder_controller', FolderController)
@composed_workflow('hub_controller', HubController)
@composed_workflow('storage_controller', StorageController)
class LogisticsMobile(ApplicationStartup, ScreenSwitching, DocumentSessionCommands, PreferenceChanges,
                      PrivateDocumentCommands, ManagedDocumentWorkflows, ReaderLifecycle, ReaderWorkspace,
                      ProviderUI, toga.App):
    """The mobile application: composition root for controllers and feature presentation ports.

    Startup, screen switching, document sessions, preference changes and
    private-document commands live in the sibling mixin modules named above.
    """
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

    async def show_file_transfers(self, widget=None, **kwargs):
        from ..files.transfer_queue import show
        await show(self)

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
        from features.reading.epub.reader.mobile.provider_controller import ProviderBookController
        if not hasattr(self, '_provider_book_controller'):
            self._provider_book_controller = ProviderBookController(self)
        return self._provider_book_controller

    def provider_comic_controller(self):
        from features.reading.comics.reader.mobile.provider_controller import ProviderComicController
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
            from ..ui.appearance.theme import native_theme_configuration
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


def _credential_protection():
    from features.rclone.remote.mobile.cloud_bridge import CloudClient
    state = CloudClient.credential_state
    return bool(state.privacy_gates()) or any(not item.get('saved', False) for item in state.package_records)


def main():
    # Before anything can log: session-only names never reach the system log or a traceback.
    from services import log_privacy
    log_privacy.install(_credential_protection)
    return LogisticsMobile('Logistics Mobile', 'io.github.ispaure.logisticsmobile')
