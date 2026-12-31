"""Bind the mobile app's document, history and browser services to notebook documents."""


def style_template_row(row, *, selected=None):
    """A notebook template row: a wrapped list button, outlined while selected."""
    from commonUtils.ui.native.appearance import accessible_name
    from ...ui.appearance.controls import list_button
    from ...ui.appearance.surfaces import surface
    from ...files.browser.presentation import wrapped_filename
    if selected is None:
        wrapped_filename(list_button(row))
        return
    surface(row, background='hover' if selected else 'surface', foreground='text',
            outlined=selected, eink_outlined=selected, eink_selected=selected)
    accessible_name(row, row.text + (', selected' if selected else ''))


def notebook_host(app):
    # Each service imports its owner when called, so the shell modules stay
    # lazy and replaceable through their own module attributes.
    from features.notebooks.documents.mobile.host import NotebookHost
    from ...documents.window_owners import DocumentAlreadyOpen

    def refresh_thumbnails():
        from ...files.browser_preview import refresh_notebook_thumbnails
        refresh_notebook_thumbnails(app)

    def hold_document(provider, path, *, private):
        from ...documents import window_owners
        return window_owners.hold_document(app, provider, path, private=private)

    def max_sessions():
        from ...documents import workspace
        return workspace.MAX_SESSIONS

    def resource_imports(private_root, **options):
        from ...documents.resource_imports import ResourceImports
        return ResourceImports(private_root, **options)

    def protection_changed():
        from ...privacy.protection import for_app
        for_app(app).changed()

    def local_folder(path):
        from commonUtils.runtime.resources.local import LocalFiles
        return LocalFiles(path)

    def install_document_location(view, *, copies):
        from ...documents import document_title_bar as document_location
        document_location.install_document_location(view, copies=copies)

    def storage_identity(resource):
        from ...documents import document_title_bar as document_location
        return document_location.storage_identity(resource)

    def icon_image(name):
        from ...ui.control_icons import ICONS
        return ICONS[name][2]

    def workspace_display_path(path):
        from ...documents import sources as document_sources
        return document_sources.workspace_display_path(app, path)

    def show_in_folder(session, owner):
        from ...documents import sources as document_sources
        return document_sources.show_in_folder(app, session, owner)

    def document_chrome(view, controls, **options):
        from ...documents.chrome import DocumentChrome
        return DocumentChrome(view, app, controls, **options)

    def sync_reader_toolbar(view):
        from ...documents.navigation_bar_items import sync_reader_toolbar as sync
        sync(app, view)

    return NotebookHost(
        refresh_thumbnails=refresh_thumbnails,
        style_template_row=style_template_row,
        hold_document=hold_document,
        document_already_open=DocumentAlreadyOpen,
        max_sessions=max_sessions,
        resource_imports=resource_imports,
        protection_changed=protection_changed,
        local_folder=local_folder,
        install_document_location=install_document_location,
        storage_identity=storage_identity,
        icon_image=icon_image,
        workspace_display_path=workspace_display_path,
        show_in_folder=show_in_folder,
        document_chrome=document_chrome,
        sync_reader_toolbar=sync_reader_toolbar,
    )


def download_outcome():
    """A tablet retrieval, reported in the transfer list as a completed download."""
    from features.rclone.transfers.mobile.models import TransferOutcome
    return TransferOutcome('download', status='complete')


def tablet_panel_host(app):
    from features.notebooks.remarkable.mobile.panel import TabletPanelHost
    from ...ui.appearance.controls import list_button
    from ...ui.control_icons import icon_button
    from ...files.item_commands import native_menu
    from ...files.operations import retiring_work
    from ...workspaces.style import compact_icon, folder_name, folder_row, ROW_HEIGHT
    from services.documents.mutations import delete_document_tree

    def open_settings():
        from ...settings.remarkable import show_tablets
        show_tablets(app)

    return TabletPanelHost(
        open_settings=open_settings,
        credential_store=lambda: _credential_store(app),
        delete_source=delete_document_tree,
        retiring_work=retiring_work,
        list_button=list_button,
        icon_button=icon_button,
        file_menu=lambda button, load_actions: native_menu(app, button, load_actions),
        folder_row=folder_row,
        folder_name=folder_name,
        compact_icon=compact_icon,
        row_height=ROW_HEIGHT,
        download_outcome=download_outcome,
    )


def _credential_store(app):
    from ...settings.remarkable_credentials import TabletCredentialStore
    return TabletCredentialStore.for_app(app)


def new_tablet_panel(app):
    from features.notebooks.remarkable.mobile.panel import TabletPanel
    return TabletPanel(app, tablet_panel_host(app))


def tablet_panel(app):
    """Get the window's tablet connection for the Copy and Move destination picker."""
    folder = app.folder_controller()
    panel = getattr(folder, 'tablet_panel', None)
    if panel is None:
        if getattr(app, 'cloud_client', None) is None:
            app.prepare_cloud()
        panel = folder.tablet_panel = new_tablet_panel(app)
    return panel
