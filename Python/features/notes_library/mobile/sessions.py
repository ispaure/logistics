"""Open Notes Libraries as mobile app sessions: search routing, and library opening.

Host services come from ``app.notes_host()``, composed by the mobile application."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from services.mobile_prompts import choose as prompt_choose

import asyncio
from pathlib import PurePosixPath
from uuid import uuid4
from features.notes_library.config.app_settings import SEARCH_OPENING
from features.notes_library.core.discovery import marked_library_root, local_library


def find_note_library(provider, path):
    from features.notes_library.config.library_folder import LIBRARY_MARKER
    from features.notes_library.obsidian_compat.vault_config import VAULT_FOLDER
    from services.documents.storage import document_operation
    if not local_library(provider):
        return None
    folder = provider.relative(path).rpartition('/')[0]
    with document_operation(provider):
        while True:
            rows = []
            for marker in (VAULT_FOLDER, LIBRARY_MARKER):
                key = '/'.join(part for part in (folder, marker) if part)
                try:
                    rows.append(provider.entry(key))
                except (FileNotFoundError, ValueError):
                    continue
            root = marked_library_root(provider, folder, rows)
            if root is not None or not folder:
                return root
            folder = folder.rpartition('/')[0]


async def open_search_note(app, provider, path, *, regular):
    mode = app.preferences.values[SEARCH_OPENING]
    if (mode == 'viewer' or not app.feature_enabled('notes_library')
            or PurePosixPath(path).suffix.lower() not in {'.md', '.markdown'}):
        return await regular()
    generation = app.navigation_generation
    try:
        root = await asyncio.to_thread(find_note_library, provider, path)
    except (OSError, ValueError):
        root = None
    if not app.active_host or generation != app.navigation_generation:
        return False
    if root is None:
        return await regular()
    if mode == 'ask':
        from services.documents.authoring.document_dialogs import SearchNoteOpenDialog
        mode = await prompt_choose(app.main_window, SearchNoteOpenDialog())
        if not app.active_host or generation != app.navigation_generation:
            return False
        if isinstance(mode, str) and mode.startswith('remember-'):
            mode = mode.removeprefix('remember-')
            if mode in {'notes', 'viewer'}:
                try:
                    app.preferences.save(**{SEARCH_OPENING: mode})
                    choice = getattr(app, '_notes_search_open_choice', None)
                    if choice is not None:
                        choice.value = 'Notes Library' if mode == 'notes' else 'Regular Viewer'
                except (OSError, ValueError) as error:
                    app.settings_status.text = str(error)
    if mode == 'viewer':
        return await regular()
    if mode != 'notes':
        return False
    return await open_library_note(app, provider, root, provider.relative(path), 'documents')


async def open_library_note(app, provider, root, path, destination=None):
    from services.mobile_prompts import message
    try:
        release = app.notes_host().hold_document(provider, path)
    except (OSError, ValueError) as error:
        await message(app.main_window, 'Could not open document', str(error))
        return False
    try:
        owner = await open_library_session(app, provider, root, destination)
        return owner is not None and await owner.open_note(path)
    finally:
        release()


async def open_library_session(app, provider, root, destination=None, *, title='', rows=None):
    if not app.feature_enabled('notes_library') or not local_library(provider):
        return None
    destination = destination or app.native_host.state.destination
    from services.documents.storage import DocumentPolicy
    private = not DocumentPolicy.for_provider(provider).persistent
    identifier = uuid4().hex
    try:
        release = app.workspace.hold(('notes-library', identifier), private=private)
    except ValueError as error:
        from services.mobile_prompts import message
        await message(app.main_window, 'Could not open library', str(error))
        return None
    try:
        return await _open_library_session(app, provider, root, destination, identifier, private, rows)
    finally:
        release()


async def _open_library_session(app, provider, root, destination, identifier, private, rows):
    previous = getattr(app, 'notes_library_browser', None)
    if previous is not None and previous.valid() and not await previous.prepare_leave():
        return None
    if not app.active_host or not app.checkpoint():
        return None
    owned = provider.reopen() if callable(getattr(provider, 'reopen', None)) else None
    if owned is not None:
        provider = owned
    previous = getattr(app, 'notes_library_browser', None)
    if previous is not None:
        previous.dispose()
    try:
        host = app.notes_host()
        owner = host.library_browser(host, provider, root, destination)
    except BaseException:
        if owned is not None:
            owned.close()
        raise
    owner.release_provider = owned.close if owned is not None else lambda: None
    owner.session = app.workspace.open('notes-library', identifier, 'markdown',
        owner.library_title, transient=True, protected=private)
    app.workspace.note_reference = None  # Set again when a note of this library opens.
    app.notes_library_browser = owner
    if app.show_view(owner.view, destination=destination, route='notes-library:' + owner.session.id, title=owner.session.title) is False:
        owner.dispose()
        return None
    owner.sidebar.show_detail()
    await owner.load_folder(owner.root, rows=None if rows is None else owner.library.visible_rows(rows))
    return owner
