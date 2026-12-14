"""Home and Documents workflow state and the application services their session rows use."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from services.workflow_host import HostAttribute, HostService
from mobile.hubs.screens import HubUI


class HubController(HubUI):
    METHODS = (
        "session_visible",
        "recent_items",
        "recent_opener",
        "recent_row",
        "build_home",
        "refresh_home_documents",
        "reflow_home",
        "reflow_documents_hub",
        "build_documents_hub",
        "show_document_collection",
        "populate_document_libraries",
        "open_document_search",
        "close_document_search",
        "refresh_document_list",
        "clear_recent_documents",
        "open_document_category",
        "session_card",
        "session_summary",
        "session_panel",
        "new_hub_document",
        "open_hub_file",
        "refresh_hub",
    )
    FIELDS = (
        "document_categories",
        "document_grids",
        "document_launchers",
        "document_search",
        "document_recent_list",
        "document_saved_list",
        "document_notes_list",
        "documents_search_open",
        "documents_view",
        "document_views",
        "document_view_buttons",
        "document_results",
        "document_search_results",
        "document_libraries_list",
        "document_favourites_list",
        "document_comics_list",
        "document_books_list",
        "home_content",
        "home_continue",
        "home_continue_button",
        "home_sections",
        "documents_sections",
    )

    def __init__(self, app):
        from ..files.document_search import DocumentSearch
        from ..ui.layout_participants import participants

        self.app = app
        self.search = DocumentSearch(app)
        self.documents_view = 'Libraries'
        participants(app).register('document-hubs', self, HubUI.reflow_layout, order=20)

    @property
    def document_search(self):
        return self.search.view.input

    @property
    def document_search_results(self):
        return self.search.view.results

    @property
    def documents_search_open(self):
        return self.search.active

    def open_document_search(self, widget=None, *, scope=None, destination='documents', **kwargs):
        return self.search.open(scope=scope, destination=destination)

    def close_document_search(self, widget=None, **kwargs):
        self.search.close()

    def stop_local_search(self):
        self.search.dispose()
        self.stop_library_discovery()

    def credentials_changed(self):
        self.search.credentials_changed()
        self.stop_library_discovery()
        for name in ('document_notes_list', 'document_comics_list', 'document_books_list',
                     'document_favourites_list'):
            target = getattr(self, name, None)
            if target is not None:
                from .controls import retire_document_actions
                retire_document_actions(target)
                target.clear()
        self._document_libraries_ready = False
        self.refresh_document_list()

    adaptive = HostAttribute("adaptive")
    checkpoint = HostService("checkpoint")
    choose_document_type = HostAttribute("choose_document_type")
    cloud_restore_task = HostAttribute("cloud_restore_task")
    folder_picker_or_error = HostService("folder_picker_or_error")
    main_window = HostAttribute("main_window")
    open_book = HostAttribute("open_book")
    open_document = HostAttribute("open_document")
    preferences = HostAttribute("preferences")
    private_sessions = HostAttribute("private_sessions")
    reader_manager = HostAttribute("reader_manager")
    recent_documents = HostAttribute("recent_documents")
    refresh_documents = HostAttribute("refresh_documents")
    register_transfer_status = HostAttribute("register_transfer_status")
    routes = HostAttribute("routes")
    session_closer = HostService("session_closer")
    session_opener = HostService("session_opener")
    show_cloud = HostService("show_cloud")
    start_cloud_restore = HostAttribute("start_cloud_restore")
    show_documents = HostService("show_documents")
    show_home_files = HostService("show_home_files")
    show_library = HostAttribute("show_library")
    store = HostAttribute("store")
    text_views = HostAttribute("text_views")
    window_id = HostAttribute("window_id")
    workspace = HostAttribute("workspace")
