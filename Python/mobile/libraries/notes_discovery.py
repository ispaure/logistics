"""Cancellable, asynchronous Notes Library discovery for the Documents hub."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Callable

import toga
from toga.style import Pack
from features.notes_library.core.discovery import find_libraries
from commonUtils.runtime.operations import check_cancelled, OperationCancelled
from commonUtils.ui.native.forms import FittedLabel, fit_text
from commonUtils.ui.native.adaptive import allocated_width
from services.folders.labels import encrypted_copy_label
from commonUtils.ui.native.appearance import accessible_name
from ..ui.appearance.controls import action_button, list_button
from ..ui.appearance.surfaces import surface
from ..ui.control_icons import button_icons
from ..files.browser.presentation import middle_filename


STATUS_HEIGHT = 18


def fit_discovery_status(label, frame):
    fit_text(label, allocated_width(label, frame.content_width('documents')))


def cancel(app):
    app._notes_discovery_token = None
    _cancel_scan_task(app)


def _cancel_scan_task(app):
    task = getattr(app, '_notes_discovery_task', None)
    if task is not None and not task.done():
        task.cancel()


@dataclass(frozen=True)
class _DiscoveryRequest:
    app: object
    token: object
    client: object
    generation: object

    def is_current(self):
        app = self.app
        return (app.active_host and app._notes_discovery_token is self.token
                and self.client is getattr(app, 'cloud_client', None)
                and self.generation == getattr(self.client, 'generation', None)
                and app.feature_enabled('notes_library'))

    def cancelled(self):
        return not self.is_current()


@dataclass(frozen=True)
class _DiscoveredLibrary:
    source_label: str
    root: str
    open_provider: Callable[[], object]
    remote: str | None = None


def _source_factories(app, client):
    """(label, provider factory, LocalCrypt remote or None) for every location to search."""
    roots = app.ordinary_file_roots(include_collections=False)
    factories = [(label, lambda label=label: app.storage_provider(label, roots), None)
                 for label, provider in roots.items() if not getattr(provider, 'external_storage', False)]
    if not app.feature_enabled('rclone'):
        return factories

    from features.rclone.localcrypt.mobile.resources import encrypted_storage
    for label, remote in app.visible_locations(app.existing_crypt_locations()).items():
        factories.append((label, lambda remote=remote: encrypted_storage(app.private_root, client, remote, create=False),
                          remote))

    from features.rclone.mobile.service import native_service
    for label, linked in app.linked_crypt_locations().items():
        location = linked.location
        # Retain the location for reopening and release the enumeration lease.
        linked.close()
        if not app.location_visible(storage=label, workspace=location.remote):
            continue  # Legacy rclone copies follow Settings → Workspaces → Show Legacy.
        if label == encrypted_copy_label(f'{location.remote} · {location.remote}'):
            label = encrypted_copy_label(location.remote)
        factories.append((label, lambda location=location: native_service(client).localcrypt.open(location),
                          location.remote))
    return factories


def _reopening(app, client, label):
    """A factory for a cached library's location, found only when the row is opened."""
    def open_provider():
        for name, factory, _ in _source_factories(app, client):
            if name == label:
                return factory()
        raise FileNotFoundError('This library’s location is not available now.')
    return open_provider


def _close_provider(provider):
    if provider is not None and hasattr(provider, 'close'):
        provider.close()


async def _acquire_provider(factory):
    """Retire a provider returned after its waiting row was cancelled."""
    worker = asyncio.create_task(asyncio.to_thread(factory))
    try:
        return await asyncio.shield(worker)
    except asyncio.CancelledError:
        def retire(finished):
            if not finished.cancelled() and finished.exception() is None:
                _close_provider(finished.result())

        worker.add_done_callback(retire)
        raise


def _discover(request):
    app = request.app
    found, had_errors = [], False
    for label, factory, remote in _source_factories(app, request.client):
        check_cancelled(request.cancelled)
        provider = None
        try:
            provider = factory()
            for root in find_libraries(provider, cancelled=request.cancelled):
                if app.folder_path_visible(root):
                    found.append(_DiscoveredLibrary(label, root, factory, remote))
        except (OSError, ValueError):
            had_errors = True
        finally:
            _close_provider(provider)
    return found, had_errors


async def _open_library(request, library, status):
    if not request.is_current():
        return
    provider = None
    try:
        provider = await _acquire_provider(library.open_provider)
        if not request.is_current():
            return
        from features.notes_library.mobile.sessions import open_library_session
        await open_library_session(request.app, provider, library.root, 'documents')
    except (OSError, ValueError) as error:
        status.text = str(error)[:160]
    finally:
        _close_provider(provider)


def _library_button(request, library, status, row_font):
    from services.documents.phone_storage_paths import COPIES, enabled
    from ..files.local_sources import device_files_label

    async def open_library(widget=None, **kwargs):
        await _open_library(request, library, status)

    app = request.app
    label, root = library.source_label, library.root
    location = label.removesuffix(' - Encrypted Copy')
    encrypted = location != label
    if enabled(app.private_root):
        location = {'Local files': COPIES, 'Shared files': device_files_label(app)}.get(location, location)
    path = PurePosixPath(root)
    caption = path.name or location
    button = toga.Button(caption, on_press=open_library, style=Pack(height=48))
    if row_font is not None:
        button.style.update(font_size=row_font, font_weight='bold')
    list_button(button)
    surface(button, radius=0, background='transparent', outlined=False, eink_outlined=False)
    kinds = [('storage_local', 'On-device library')]
    if encrypted:
        kinds.append(('storage_unlocked', 'Encrypted library, unlocked'))
    middle_filename(button)
    # Keep the full source and logical path for same-named libraries.
    source_label = label if encrypted else location
    source = f'{source_label} / {path.parent}' if path.parent.parts else source_label
    accessible_name(button, f'{caption} · {source}' if root else source)
    if row_font is not None:
        from ..hubs.controls import source_title
        return source_title(button, kinds[-1:], text='Encrypted library') if encrypted else button
    return button_icons(button, kinds)


def _show_libraries(request, rows, status, row_font, libraries, had_errors=None):
    """Draw the rows, unless they already show these libraries; ``had_errors`` None keeps the status."""
    signature = tuple((library.source_label, library.root) for library in libraries)
    if rows.children and getattr(rows, '_library_signature', None) == signature:
        pass
    else:
        rows.clear()
        rows._library_signature = signature
        buttons = [_library_button(request, library, status, row_font) for library in libraries]
        if row_font is not None:
            from ..hubs.controls import document_list
            rows.add(document_list(buttons, 'No Notes libraries found.', outlined=True))
        elif buttons:
            rows.add(*buttons)
            surface(rows, radius=16)
        else:
            from ..hubs.controls import empty_document_row
            rows.add(empty_document_row('No Notes libraries found.'))
    if had_errors is not None:
        status.text = 'Some locations could not be checked.' if had_errors else ''


def _cached_libraries(request, entries):
    """Rows for the library cache, shown while discovery checks every location again."""
    return [_DiscoveredLibrary(entry['source'], entry['folder'], _reopening(request.app, request.client, entry['source']))
            for entry in entries]


async def _run_discovery(request, rows, status, row_font, finish, places):
    from . import library_cache
    app = request.app
    try:
        if any(keep.sealed for _, _, keep in places):
            # Unlocked session-only connections: their entries need the key.
            entries = await asyncio.to_thread(library_cache.read, app, 'notes', places)
            if entries and request.is_current():
                _show_libraries(request, rows, status, row_font, _cached_libraries(request, entries))
        libraries, had_errors = await asyncio.to_thread(_discover, request)
        if request.is_current():
            finish()
            _show_libraries(request, rows, status, row_font, libraries, had_errors)
            found = [dict(source=library.source_label, folder=library.root,
                          name=PurePosixPath(library.root).name or library.source_label, remote=library.remote)
                     for library in libraries]
            await asyncio.to_thread(library_cache.record, app, 'notes', found, places, complete=not had_errors)
    except (asyncio.CancelledError, OperationCancelled):
        return


def _fit_status_label(app, key, label):
    from ..ui.layout_participants import participants, LayoutFrame
    label._layout_subscription = participants(app).register(key, label, fit_discovery_status)
    fit_discovery_status(label, LayoutFrame(app.main_window.size.width, app.adaptive.content_width))


def populate(app, container, *, title='Notes Library', refresh=True, title_style=None, row_font=None):
    from ..hubs.controls import library_discovery_heading

    container.clear()
    title_style = title_style or Pack(font_size=19, font_weight='bold', margin_top=16, margin_bottom=8)
    if not app.feature_enabled('notes_library'):
        container.add(toga.Label(title, style=title_style), toga.Label('Notes Library is disabled.'))
        return
    from . import library_cache
    finish = library_discovery_heading(container, title, title_style, font_size=12)
    rows = toga.Box(style=Pack(direction='column'))
    # The status line keeps its height while empty, so a note never moves the button below it.
    status = FittedLabel('', style=Pack(font_size=12, height=STATUS_HEIGHT))
    container.add(rows, status)
    _fit_status_label(app, 'notes-discovery-status', status)

    token = app._notes_discovery_token = object()
    _cancel_scan_task(app)
    client = getattr(app, 'cloud_client', None)
    request = _DiscoveryRequest(app, token, client, getattr(client, 'generation', None))
    # Libraries found last time show at once; discovery then checks them again.
    places = library_cache.snapshot(app)
    remembered = library_cache.read(app, 'notes', [place for place in places if not place[2].sealed])
    if remembered:
        _show_libraries(request, rows, status, row_font, _cached_libraries(request, remembered))
    app._notes_discovery_task = app.loop.create_task(_run_discovery(request, rows, status, row_font, finish, places))

    async def create(widget=None, **kwargs):
        if request.is_current():
            await app.editor_picker().show_editor_browser('folder')

    container.add(action_button(toga.Button('New Notes Library…', on_press=create, style=Pack(height=48))))
    if refresh:
        container.add(toga.Button('Refresh libraries',
            on_press=lambda widget: populate(app, container, title=title,
                title_style=title_style.copy() if title_style is not None else None, row_font=row_font),
            style=Pack(height=48)))
