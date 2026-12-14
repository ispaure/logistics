"""Bind the mobile app's file browser, menus and Favourites to the Archives workspace."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"


def archive_host(app):
    from features.archives.mobile.workspace import ArchiveHost
    from ...files.browser_location import BrowserStatusLabel
    from ...ui.control_icons import icon_button
    from ...hubs.favourites import favourite_resource, resource_reference
    from ...files.item_commands import native_menu, row_actions
    from ...files.operations import retiring_work
    from ..routes import contains

    return ArchiveHost(
        status_label=BrowserStatusLabel,
        icon_button=icon_button,
        file_menu=lambda button, load_actions: native_menu(app, button, load_actions),
        file_actions=lambda provider, row, **options: row_actions(app, provider, row, **options),
        resource_reference=lambda provider, path: resource_reference(app, provider, path),
        favourite_resource=lambda provider, path, **options: favourite_resource(app, provider, path, **options),
        view_shown=lambda view: contains(app.body, view),
        retiring_work=retiring_work,
    )


def archive_workspace(app):
    """The app's single archive workspace, created on first use."""
    owner = getattr(app, '_archives', None)
    if owner is None:
        from features.archives.mobile.workspace import ArchiveWorkspace
        owner = app._archives = ArchiveWorkspace(app, archive_host(app))
    return owner


def archive_commands(app, provider, row):
    from features.archives.mobile.workspace import archive_commands as commands
    return commands(app, provider, row, lambda: archive_workspace(app))


async def reopen_archive(app, source):
    """Reopen a saved on-device archive in the archive workspace."""
    from commonUtils.filesystem.local_access import check_local_path
    from features.archives.mobile.operations import ArchiveItem
    from ...documents.sources import local_document_path, ordinary_browser_location
    if source['type'] != 'local':
        raise ValueError('Choose an on-device archive.')
    path = local_document_path(app, source['path'])
    if not app.feature_enabled('archives'):
        return False
    check_local_path(path)
    location = ordinary_browser_location(app, path) if path.is_file() else None
    if location is None:
        raise FileNotFoundError('This archive is no longer available at its saved location.')
    _, provider, row = location
    return await archive_workspace(app).open(ArchiveItem.from_row(provider, row))
