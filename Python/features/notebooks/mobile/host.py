"""Application services that mobile notebook documents use; the mobile app composes them."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class NotebookHost:
    refresh_thumbnails: Callable          # () redraws notebook previews in open browsers
    style_template_row: Callable          # (row, *, selected=None) styles a template list row
    hold_document: Callable               # (provider, path, *, private) -> release
    document_already_open: type           # raised by hold_document while another window owns it
    max_sessions: Callable                # () -> the workspace's open-document limit
    resource_imports: Callable            # (private_root, **options) -> imported-resource index
    protection_changed: Callable          # () re-evaluates screen protection
    local_folder: Callable                # (path) -> ordinary on-device provider rooted at path
    install_document_location: Callable   # (view, *, copies) installs the location title
    storage_identity: Callable            # (resource) -> (label, remote, encrypted)
    icon_image: Callable                  # (name) -> native control icon image
    workspace_display_path: Callable      # (path) -> path as Workspaces shows it
    show_in_folder: Callable              # async (session, owner) reveals the file in Files
    document_chrome: Callable             # (view, controls, **options) -> native reader actions
    sync_reader_toolbar: Callable         # (view) redraws the system bar for a shown document
