"""The services a host app gives the mobile Notes Library browser."""

from contextlib import nullcontext
from dataclasses import dataclass
from typing import Callable
from ...mobile.drawers.drawers import DrawerHost


@dataclass(frozen=True)
class NotesHost:
    presentation: object
    storage: Callable
    loop: object
    workspace: object
    apple: bool
    client: Callable
    active: Callable
    privacy_gate: Callable
    privacy_gates: Callable
    content_width: Callable
    folder_visible: Callable
    show_documents: Callable
    close_session: Callable
    show_view: Callable
    show_error: Callable
    destination: Callable
    render: Callable
    speech: Callable
    commands: Callable
    list_button: Callable
    middle_filename: Callable
    entry_icon: Callable
    breadcrumb_separator: Callable
    highlight_entry: Callable
    preview: Callable
    drawer_host: DrawerHost
    tab_style: Callable
    folder_browser: Callable
    destination_panel: Callable
    view_current: Callable
    document_editor: Callable = None
    confirm: Callable = None
    choose_type: Callable = None
    add_attachment: Callable = None
    pick_attachment: Callable = None
    # Asks for the app-wide PDF paper appearance (Follow system, Light or Dark).
    choose_pdf_paper: Callable = None
    toolbar_insets: Callable = lambda toolbar: (8, 8)
    open_timing: Callable = None
    open_resource: Callable = None
    open_external: Callable = None
    relocate_references: Callable = lambda provider, source, destination: None
    remember_document: Callable = lambda owner: None
    batch_rows: Callable = nullcontext
    tree_rows: Callable = lambda owner: None
    audio_output: Callable = lambda: None
    style_font: Callable = lambda size: size
    playlists: Callable = None
    playlist_speech: Callable = None
    file_actions: Callable = lambda owner, row: ()
    # Splits file actions into menu sections (open, organise, share, archive, remove).
    file_sections: Callable = lambda actions: [list(actions)]
    hold_document: Callable = lambda provider, path, **options: lambda: None
    # The app preferences (values/save), for per-device choices such as saved board pens.
    preferences: Callable = lambda: None
    # (Location Data folder, app) for the Neural view cache; False saves nothing.
    neural_view_cache: Callable = lambda: (False, None)
    # Redraws the system bar buttons of a shown view after they change.
    sync_document_bar: Callable = lambda view: None
    # (host, provider, root, destination) -> the app-wired NotesLibraryBrowser for this host
    library_browser: Callable = None
