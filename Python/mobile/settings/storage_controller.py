"""Collection storage and app reset workflow state, and the application services they use."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from services.workflow_host import HostAttribute, HostService
from mobile.settings.storage import StorageUI
from mobile.settings.reset import ResetUI


class StorageController(StorageUI, ResetUI):
    METHODS = (
        "open_android_developer_settings",
        "show_collection_storage",
        "allow_collection_storage",
        "change_collection_storage",
        "recover_collection_storage",
        "wipe_collection_storage",
        "start_empty_collection",
        "collection_target_changed",
        "show_app_reset",
        "reset_phrase_changed",
        "confirm_app_reset",
    )
    FIELDS = (
        "collection_storage_progress_view",
        "_storage_changing",
        "collection_drive",
        "collection_drives",
        "collection_storage_status",
        "collection_storage_page",
        "collection_target_status",
        "collection_copy",
        "collection_existing",
        "collection_empty",
        "collection_erase",
        "reset_phrase",
        "reset_button",
        "reset_status",
        "reset_page",
    )

    def __init__(self, app):
        self.app = app

    _impl = HostAttribute("_impl")
    checkpoint = HostService("checkpoint")
    cloud_busy = HostAttribute("cloud_busy")
    exit = HostAttribute("exit")
    main_window = HostAttribute("main_window")
    private_root = HostAttribute("private_root")
    set_cloud_busy = HostService("set_cloud_busy")
    show_cloud = HostService("show_cloud")
    show_view = HostService("show_view")
    transfer_busy = HostAttribute("transfer_busy")
    workspace = HostAttribute("workspace")
