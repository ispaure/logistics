"""Source badges and credential-bound reopen references for mobile documents."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
from mobile.ui.metrics import SECTION_GAP
from contextlib import contextmanager
from pathlib import Path
from services.documents.mobile_reading import reading_capabilities


def saved_connection(app, remote, identity):
    """Only the matching saved connection allows plaintext durable history."""
    client = app.cloud_client
    for record in getattr(client, 'package_records', ()):
        if remote in record.get('remotes', ()):
            identities = (*record.get('identities', {}).values(),
                          *record.get('crypt_identities', {}).values())
            return bool(record.get('saved') and identity in identities)
    return False


def file_source(app, copies, key, *, session_only=False):
    provider = getattr(copies, 'provider', None)
    # A saved plain path would bypass the drive identity and Files grant on reopen.
    if getattr(provider, 'external_storage', False) and not session_only:
        return None
    if not reading_capabilities(copies).private and not reading_capabilities(copies).credential_bound:
        root = getattr(provider, 'root', getattr(copies, 'root', None))
        return dict(type='local', path=str(Path(root) / key)) if root is not None else None
    if reading_capabilities(copies).remote:
        if not hasattr(copies, 'remote') or not hasattr(copies, 'client'):
            return None
        remote = copies.remote
        identity = getattr(provider, 'identity', None) or copies.client.connection_identity(remote)
        source = dict(type='remote', remote=remote, identity=identity, key=key)
    elif provider is not None and hasattr(provider, 'remote'):
        source = dict(type='crypt', remote=provider.remote, identity=provider.identity, key=key, namespace=provider.storage_namespace)
    else:
        if not hasattr(copies, 'record'):
            return None
        record = copies.record(key)
        source = dict(type='download', remote=record['remote'], identity=record['identity'], key=key)
    return source if session_only or saved_connection(app, source['remote'], source['identity']) else None


def session_source(app, session):
    notebook = getattr(app, '_notebook_views', {}).get(session.id)
    if notebook is not None and notebook.document is not None:
        resource = notebook.document.resource
        return dict(type='crypt' if resource is not None and not resource.policy.persistent else 'local')
    if session.provider == 'file-reference':
        return getattr(session, 'source', None)
    if session.provider == 'credential-reference':
        return session.cache_source
    manager = getattr(app, 'private_sessions', None)
    owner = manager.controllers.get(session.id) if manager else None
    if owner is not None:
        store = getattr(owner, '_crypt_reader_store', None)
        if reading_capabilities(store).remote:
            return dict(type='remote')
        if reading_capabilities(store).private:
            return dict(type='crypt')
    return dict(type='local')


def document_preview_source(session, *, app=None):
    source = getattr(session, 'source', None) or getattr(session, 'history_source', None)
    if not session.private_access and source is not None:
        return source
    if session.kind != 'comic':
        return None
    source = getattr(session, 'cache_source', None)
    if source is None and app is not None and session.provider == 'provider-session':
        manager = getattr(app, 'private_sessions', None)
        if manager is not None and manager.available(session.id):
            owner = manager.controllers[session.id]
            reader = owner.crypt_reader
            try:
                source = file_source(app, owner._crypt_reader_store, reader.key, session_only=True)
            except (AttributeError, OSError, ValueError, KeyError):
                return None
    return source if source and source.get('type') == 'crypt' else None


def source_icons(app, session):
    source = session_source(app, session) or dict(type='local')
    kind = source['type']
    if kind == 'local':
        return [('storage_local', 'Local file')]
    icons = [('storage_remote', 'Cloud file')] if kind == 'remote' else [('storage_local', 'Local encrypted file')]
    unlocked = False
    if session.provider == 'notebook':
        panel = getattr(app, '_notebook_views', {}).get(session.id)
        unlocked = panel is not None and panel.document is not None and not panel.document.resource.closed
    elif session.provider == 'provider-session':
        unlocked = app.private_sessions.available(session.id)
    elif source.get('remote'):
        client = getattr(app, 'cloud_client', None)
        try:
            cipher = source['type'] in {'crypt', 'download'}
            remote = client.resolve_remote(source['remote'], source['identity'], cipher=True) if cipher and hasattr(client, 'resolve_remote') else (
                client.resolve_remote(source['remote'], None) if hasattr(client, 'resolve_remote') else source['remote'])
            # Badge rendering runs on the UI thread. Credential publication
            # already supplies fingerprints; never wait on the native bridge
            # once per row while an unrelated network operation holds its lock.
            field = 'crypt_identities' if cipher else 'identities'
            unlocked = any(record.get(field, {}).get(remote) == source['identity'] if cipher
                           else remote in record.get('remotes', ())
                           for record in getattr(client, 'package_records', ()))
        except (OSError, ValueError, AttributeError):
            pass
    icons.append(('storage_unlocked' if unlocked else 'storage_crypt',
                  'Connection unlocked' if unlocked else 'Unlock connection to open'))
    return icons


@contextmanager
def opening_status(app, source, *, destination=None):
    """Present a temporary file panel, retaining the screen underneath it."""
    routes = getattr(app, 'routes', None)
    task = asyncio.current_task()
    pending = getattr(app, '_file_loading', None)
    if routes is None or (pending is not None and pending['task'] is task):
        yield
        return
    import toga
    from toga.style import Pack
    from services.mobile_busy import busy_bar
    from toga.style.pack import COLUMN, CENTER
    from ..files.browser_location import BrowserStatusLabel
    from ..files.browser.presentation import entry_icon
    name = Path(source.get('path') or source.get('key') or 'File').name
    label = BrowserStatusLabel(name, style=Pack(font_size=18, text_align=CENTER, margin_top=SECTION_GAP))
    label.style.margin_left = label.style.margin_right = 0
    image = entry_icon(False)
    image.style.width = image.style.height = 64
    progress = busy_bar()
    status = BrowserStatusLabel('Preparing document…', style=Pack(font_size=12, text_align=CENTER, margin_top=12))
    status.style.margin_left = status.style.margin_right = 0
    content = toga.Box(children=[image, label, progress, status],
                       style=Pack(direction=COLUMN, align_items=CENTER, margin=32))
    progress.style.align_self = 'stretch'
    panel = toga.Box(children=[toga.Box(style=Pack(flex=1)), content,
                               toga.Box(style=Pack(flex=1))],
                     style=Pack(direction=COLUMN, flex=1))
    destination = destination or app.native_host.state.destination
    route = 'file-loading:' + str(id(panel))
    state = dict(task=task, route=route, destination=destination, panel=panel, ready=False)
    app._file_loading = state
    # Loading is presentation, not a new user intent. Preserve the generation
    # used by provider readers to reject completion after navigation away.
    adaptive = app.adaptive
    split = adaptive.split is not None and destination == 'documents'
    if split:
        app.native_host.activate(destination)
        adaptive.present(panel, route=route, title=name)
    else:
        routes.show(panel, destination=destination, route=route, title=name)
    progress.start()
    from ..ui.loading_progress import OpeningProgress, current_progress
    reporter = OpeningProgress(app, state, progress, status)
    state['progress'] = reporter
    token = current_progress.set(reporter)
    try:
        yield
    finally:
        current_progress.reset(token)
        reporter.close()
        progress.stop()
        label.text = ''
        status.text = ''
        image.image = None
        if getattr(app, '_file_loading', None) is state:
            app._file_loading = None
        screens = adaptive.detail_routes if split else routes.screens[destination]
        if screens and screens[-1][0] == route:
            visible = app.native_host.state.destination == destination
            if split:
                adaptive.trim_details(len(screens) - 1)
                if visible and adaptive.in_detail:
                    if adaptive.detail_routes:
                        app.body = adaptive.detail_routes[-1][1]
                        app.route_changed(app.body)
                    else:
                        adaptive.show_list()
            else:
                routes.trim(destination, len(screens) - 1)
            if visible and not split:
                routes.render(destination)


async def opening_ready(app):
    state = getattr(app, '_file_loading', None)
    if state is None:
        await asyncio.sleep(0)
        return True
    if not state['ready']:
        from commonUtils.ui.native.draw_ready import wait_for_draw
        state['draw_acknowledged'] = await wait_for_draw(state['panel'])
        state['ready'] = True
    return opening_visible(app, state)


def opening_visible(app, state):
    adaptive = app.adaptive
    split = adaptive.split is not None and state['destination'] == 'documents'
    screens = adaptive.detail_routes if split else app.routes.screens[state['destination']]
    return (getattr(app, '_file_loading', None) is state and app.active_host
            and app.native_host.state.destination == state['destination']
            and bool(screens) and screens[-1][0] == state['route'])


async def reopen_file(app, source, *, kind=None):
    if source.get('type') == 'local':
        from .window_owners import local_open_available
        if not await local_open_available(app, local_document_path(app, source['path'])):
            return False
    if source.get('type') == 'remote' and getattr(app, 'cloud_busy', False):
        from features.rclone.remote.mobile.browser_view import explain_remote_busy
        await explain_remote_busy(app)
        return False
    with opening_status(app, source):
        if not await opening_ready(app):
            return False
        return await _reopen_file(app, source, kind=kind) if kind is not None else await _reopen_file(app, source)


async def open_local_document(app, path, *, destination=None):
    """Open an ordinary local file with its own folder as the source provider."""
    if path is None:
        return False
    from commonUtils.runtime.resources.local import LocalFiles
    from services.documents.mobile_storage import open_provider_document
    selected = Path(path)
    destination = destination or app.native_host.state.destination
    return await open_provider_document(app, LocalFiles(selected.parent), selected.name,
                                        destination=destination)


def local_document_path(app, path):
    """Recover iOS Documents references after an app container relocation."""
    from services.documents.progress_identity import local_document_path as relocate
    return relocate(getattr(app, 'private_root', Path('/')), path)


def local_reference_available(app, source):
    """Check local history without probing cloud or locked credential sources."""
    if not source or source.get('type') != 'local':
        return True
    try:
        return local_document_path(app, source['path']).is_file()
    except (OSError, ValueError):
        return False


async def _reopen_file(app, source, *, kind=None):
    """Resolve credentials again before constructing any encrypted provider."""
    if source['type'] == 'local':
        path = local_document_path(app, source['path'])
        if not path.is_file():
            raise FileNotFoundError('This file is no longer available at its saved location. '
                                    'It may have been moved or deleted. Open it from its current folder.')
        from commonUtils.runtime.resources.local import LocalFiles
        from services.documents.mobile_storage import open_provider_document
        return await open_provider_document(app, LocalFiles(path.parent), path.name)
    app.show_cloud(present=False)
    origin = getattr(app, 'navigation_generation', None)
    restore = getattr(app, 'cloud_restore_task', None)
    if restore is not None:
        await asyncio.shield(restore)
        if (not app.active_host or app.navigation_generation != origin):
            return False
    remote, identity = source['remote'], source['identity']
    async def resume():
        return await reopen_file(app, source, kind=kind)
    cipher = source['type'] in {'crypt', 'download'}
    client = getattr(app, 'cloud_client', None)
    if cipher:
        if hasattr(client, 'resolve_remote'):
            remote = client.resolve_remote(remote, identity, cipher=True)
        try:
            ready = client.request('crypt_path', remote=remote, path='', directory=True)['identity'] == identity
        except (OSError, ValueError, AttributeError):
            ready = False
        if not ready and not await app.require_remote_credentials_async(remote, resume=resume):
            return False
    else:
        # Online history follows the named remote's current credentials. Old
        # fingerprints can outlive ZIP reimports and must not force an unlock.
        identity = None
        if hasattr(client, 'resolve_remote'):
            remote = client.resolve_remote(remote, None)
        if not await app.require_remote_credentials_async(remote, resume=resume):
            return False
    if hasattr(client, 'resolve_remote'):
        remote = client.resolve_remote(remote, identity, cipher=True) if cipher else client.resolve_remote(remote, identity)
    if source['type'] == 'remote':
        from features.rclone.mobile.service import native_service
        from features.rclone.remote.access import NativeRemoteLocation
        resource = native_service(client).remotes.open(NativeRemoteLocation(remote, identity=identity))
        try:
            copies = resource.readers()
        except BaseException:
            resource.close()
            raise
    elif source['type'] == 'crypt':
        from features.rclone.localcrypt.mobile.resources import ManagedCopies
        from features.rclone.localcrypt.mobile.locations import LocalCryptLocation
        from features.rclone.mobile.service import native_service
        from services.documents.collection_drive import collection_path
        provider = native_service(client).localcrypt.open(LocalCryptLocation(
            collection_path(app.private_root, True), remote,
            namespace=source['namespace'], storage_root=app.private_root, create=False))
        try:
            if provider.identity != identity:
                raise ValueError('The encrypted file connection changed.')
            copies = ManagedCopies(provider)
        except BaseException:
            provider.close()
            raise
    else:
        copies = app.crypt_copies
        if copies.record(source['key'])['identity'] != identity:
            raise ValueError('The downloaded file connection changed.')
    from features.video.playback.formats import VIDEO_EXTENSIONS
    if kind == 'video' or Path(source['key']).suffix.lower() in VIDEO_EXTENSIONS:
        from features.video.playback.mobile.player import open_video
        if source['type'] == 'remote':
            video_provider, video_key = resource, source['key']
        elif source['type'] == 'crypt':
            video_provider, video_key = provider, source['key']
        else:
            from features.rclone.localcrypt.mobile.locations import OfflineCryptLocation
            from features.rclone.mobile.service import native_service
            video_provider = native_service(client).localcrypt.open(OfflineCryptLocation(copies, source['key']))
            video_key = video_provider.name
        try:
            return await open_video(app, video_provider, video_key)
        finally:
            video_provider.close()
    return await app.open_crypt(copies=copies, key=source['key'])


def folder_location(app, session, owner=None):
    """Resolve a live folder source without guessing paths for imported copies."""
    if session is None:
        return None
    if session.provider == 'notebook':
        notebook = owner or getattr(app, '_notebook_views', {}).get(session.id)
        resource = notebook.document.resource if notebook and notebook.document else None
        if resource is not None:
            resource.check()
            return dict(provider=resource.provider, key=resource.path)
    manager = getattr(app, 'private_sessions', None)
    owner = owner or (manager.controllers.get(session.id) if manager else None)
    reader = getattr(owner, 'crypt_reader', None)
    copies = getattr(owner, '_crypt_reader_store', None)
    if reader is not None and copies is not None:
        provider = getattr(copies, 'provider', None)
        if provider is not None:
            if (provider.private and manager.controllers.get(session.id) is owner
                    and not manager.available(session.id)):
                return None
            return dict(provider=provider, key=reader.key)
        if (reading_capabilities(copies).remote
                and (manager.controllers.get(session.id) is not owner or manager.available(session.id))):
            return dict(remote=copies.remote, key=reader.key)
    source = (getattr(session, 'history_source', None) or getattr(session, 'source', None)
              or getattr(app, '_document_folder_sources', {}).get((session.provider, session.resource)))
    store = None
    if session.provider == 'library':
        readers = getattr(app, 'readers', None)
        controller = getattr(readers, 'controllers', {}).get(session.id)
        store = getattr(owner or controller, 'library_store', None)
        if store is not None and not source:
            try:
                record, _ = store.read_record(session.resource)
                if record.get('source_path'):
                    source = dict(type='local', path=record['source_path'])
            except (OSError, ValueError, KeyError, TypeError):
                pass
    if source and source.get('type') == 'local':
        path = local_document_path(app, source['path'])
        if path.is_file():
            return dict(path=path, cached=bool(store and path.resolve().is_relative_to(store.root)))
    if session.provider == 'library':
        if store is not None:
            suffix = '.cbz' if session.kind == 'comic' else '.epub'
            path = store.path(session.resource, suffix)
            if path.is_file():
                return dict(path=path, cached=True)
    return None


def folder_action(app, session, owner=None):
    location = folder_location(app, session, owner)
    if location is None:
        return []
    title = 'Show cached copy in folder' if location.get('cached') else 'Show in folder'
    return [(title, lambda: show_in_folder(app, session, owner))]


async def show_in_folder(app, session, owner=None):
    location = folder_location(app, session, owner)
    if location is None:
        return False
    provider = location.get('provider')
    acquire = getattr(provider, 'acquire', None)
    release = acquire() if acquire is not None else None
    origin = app.native_host.state.destination if app.workspace.sessions.get(session.id) is session else None
    try:
        if origin is not None:
            from .session_workflows.transitions import transitions_for
            if not await transitions_for(app).close_before_navigation(session.id):
                return False
        return await show_folder_location(app, location, document_origin=origin)
    finally:
        if release is not None:
            release()


def ordinary_browser_location(app, path):
    path = path.resolve()
    matching = []
    try:
        roots = app.ordinary_file_roots()
    except (OSError, ValueError):
        return None
    for label in roots:
        try:
            candidate = app.storage_provider(label, roots)
        except (OSError, ValueError):
            continue
        root = Path(candidate.root).resolve()
        if candidate.private or not path.is_relative_to(root):
            continue
        relative = path.relative_to(root).as_posix()
        try:
            row = candidate.entry(relative)
        except (OSError, ValueError):
            # An ancestor can be a restricted browse root.
            continue
        matching.append((len(root.parts), label, candidate, row))
    if matching:
        _, label, provider, row = max(matching, key=lambda item: item[0])
        return label, provider, row
    return None


def workspace_display_path(app, path):
    """Use the same admitted roots as Show in folder for a local breadcrumb."""
    physical = Path(path)
    if physical.is_absolute():
        try:
            location = ordinary_browser_location(app, physical)
        except (OSError, ValueError, RuntimeError):
            location = None
        if location is not None:
            label, _, row = location
            folders = ['Workspaces', 'Local']
            from services.documents.phone_storage_paths import COPIES, enabled
            from ..files.local_sources import device_files_label
            if enabled(app.private_root):
                folders.append({'Local files': COPIES, 'Shared files': device_files_label(app)}.get(label, label))
            elif label != 'Local files':
                folders.append('Shared Files' if label == 'Shared files' else label)
            return ' → '.join((*folders, *Path(row['path']).parts))
    return str(path)


async def show_folder_location(app, location, *, on_selected=None, document_origin=None):
    """Reveal and select an admitted reader source in the shared file browser."""
    if location is None or not app.checkpoint():
        return False
    secondary = getattr(app, 'ordinary_scene_browser', None)
    if secondary is not None:
        provider = location.get('provider')
        path = location.get('path')
        if path is None and provider is not None and not provider.private:
            path = Path(provider.root) / location['key']
        matching = ordinary_browser_location(app, Path(path)) if path is not None else None
        if not matching:
            from services.mobile_prompts import message
            await message(app.main_window, 'Could not show folder', 'This folder is unavailable in this window.')
            return False
        label, _, row = matching
        key = row['path']
        if not await app.show_files(location=(label, key.rpartition('/')[0])):
            return False
        return await _select_folder_entry(secondary().browser, key, on_selected)
    # Capture the source before presenting Workspaces suspends private pixels.
    app.show_workspaces()
    remote = location.get('remote')
    # Back to the overview must retain the storage source of the revealed file.
    # LocalCrypt providers contain local ciphertext, even if bound to a remote.
    source = ('Network shares' if remote in app.network_share_remotes() else 'rclone') if remote else 'Local'
    app.change_folder_source(source)
    if 'remote' in location:
        app.show_cloud(present=False)
        app.remote_browser.search.value = ''
        app.remote_browser.history.clear()
        if not await app.browser_cloud_location((location['remote'], location['key'].rpartition('/')[0])):
            return False
        app.show_cloud()
        browser = app.remote_browser
        key = location['key']
    else:
        provider = location.get('provider')
        path = location.get('path')
        if path is None and not getattr(provider, 'private', True):
            path = Path(provider.root) / location['key']
        scoped = None
        if path is not None:
            matching = ordinary_browser_location(app, path)
            if matching:
                label, _, row = matching
                key = row['path']
            else:
                from commonUtils.runtime.resources.local import LocalFiles
                from commonUtils.runtime.resources.provider import ResourceCapabilities
                scoped, key = LocalFiles(path.parent), path.name
                # A revealed import or cache is outside the normal workspace
                # roots. The open reference grants browsing, not mutations.
                scoped.capabilities = ResourceCapabilities()
                scoped.read_only = True
                label = path.parent.name or str(path.parent)
        else:
            key = location['key']
            scoped = provider
            label = getattr(provider, 'remote', 'Encrypted files')
        target = (label, key.rpartition('/')[0])
        if not await app.show_files(location=target, location_provider=scoped):
            return False
        browser = app.file_browser
    if not await _select_folder_entry(browser, key, on_selected):
        return False
    if document_origin is not None and not app.routes.apple:
        local_provider = app.file_provider if not remote else None

        async def reopen():
            from services.mobile_prompts import message
            from services.documents.mobile_storage import open_provider_document
            try:
                if document_origin != app.native_host.state.destination:
                    app.routes.return_to(document_origin)
                    if app.native_host.state.destination != document_origin:
                        return False
                if remote:
                    from features.rclone.remote.mobile.resources import remote_readers
                    return await app.open_crypt(copies=remote_readers(app.cloud_client, remote), key=key)
                return await open_provider_document(app, local_provider, key)
            except (OSError, ValueError) as error:
                await message(app.main_window, 'Could not reopen file', str(error))
                return False
        browser.document_reveal_return = browser.location, reopen
    return True


async def _select_folder_entry(browser, key, on_selected):
    entry = next((entry for entry in browser.entries if entry.payload['path'] == key), None)
    if entry is None:
        return False
    await browser.select(entry)
    if browser.selected != entry.identity:
        return False
    browser.scroll_to_entry(entry)
    return await on_selected(browser, entry) if on_selected is not None else True



def comic_file_entries(app, session, owner):
    """Resolve original-folder siblings through the document storage boundary."""
    from commonUtils.runtime.resources.local import LocalFiles
    from features.reading.comics.reader.mobile.navigation import folder_comics
    location = folder_location(app, session, owner)
    if not location or location.get('cached') or 'path' not in location:
        return None, []
    path = location['path']
    return path, folder_comics(LocalFiles(path.parent).list(''), path.name)
