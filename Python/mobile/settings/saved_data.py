"""Saved data & caches: every location has its own page; the main page clears everything."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio

import toga
from toga.style import Pack

from commonUtils.filesystem import format_size
from services import location_data
from services.mobile_prompts import confirm as prompt_confirm, message as prompt_message

from .forms import (ConnectionSettingsPage, connection_group, connection_heading, connection_note,
                    credential_package_row)

TITLE = 'Saved data & caches'
SERVER, REMOTES = 'Server', 'Rclone Remotes'
SECTIONS = {location_data.LOCAL: 'On this device', location_data.LOCALCRYPT: 'LocalCrypt'}
HEADINGS = ('On this device', 'LocalCrypt', SERVER, REMOTES)
ROUTE, LOCATION_ROUTE = 'saved-data', 'saved-data-location'
CHOICES = (('graphs', 'Saved graphs'), ('positions', 'Reading positions'), ('bookmarks', 'Bookmarks'),
           ('recent', 'Recent files'), ('favourites', 'Favourites'), ('indexes', 'File name index'))
# Your own choices stay unless you turn them on.
KEPT_BY_DEFAULT = ('bookmarks', 'favourites')
ICONS = {location_data.LOCAL: 'storage_local', location_data.LOCALCRYPT: 'storage_crypt',
         location_data.OTHER: 'storage_remote'}
_HUB_KINDS = {'Local': location_data.LOCAL, 'LocalCrypt': location_data.LOCALCRYPT, 'Remote': location_data.OTHER}


def _sentence(text):
    return text[:1].upper() + text[1:] if text else text


def _destructive_group(actions):
    """Grouped red rows; each action is (title, handler)."""
    from ..appearance import surface
    buttons = [toga.Button(title, on_press=handler, style=Pack(height=48)) for title, handler in actions]
    group = connection_group(buttons)
    for button in buttons:
        button._settings_destructive = True
        surface(button, radius=0, background='transparent', foreground='destructive',
                outlined=False, eink_outlined=False)
    return group


def _show(app, children, *, route, title, subtitle, revealed=None):
    page = ConnectionSettingsPage(app, title, subtitle, children)
    if revealed is not None:
        # Back to this page rereads its counts (deletes, new reading).
        page._on_revealed = revealed
    app.show_view(page, destination='settings', route=route, title=title)


def _refresh_hub(app):
    for destination in ('home', 'documents'):
        try:
            app.refresh_hub(destination)
        except Exception:
            pass


def unlocked_owners(app):
    """(kind, label, open) for connections whose reader key is available now.

    Older encrypted reading history names no connection; the connection whose
    key opens a file owns it (``location_data.claim_history``).
    """
    from types import SimpleNamespace
    from services.documents.credential_state import MobileCredentialCipher
    from services.documents.progress_identity import stable_remote_name
    client = getattr(app, 'cloud_client', None)
    if client is None:
        location_data.note('cannot sort older history: no connections are loaded')
        return []
    try:
        snapshot = app.folder_controller().discovery_snapshot()
    except Exception as error:
        location_data.note(f'cannot sort older history: {type(error).__name__}: {error}')
        return []
    crypt = {remote for _, remote in snapshot.crypt_locations}
    # LocalCrypt syncs are sync jobs: their remote is the encrypted copy's.
    crypt |= {job['remote'] for job in snapshot.jobs.values() if job.get('crypt') and job.get('remote')}
    location_data.note(f'unlocked candidates: remotes {sorted(snapshot.remote_names)}, LocalCrypt {sorted(crypt)}')
    owners = []
    for remote in sorted(set(snapshot.remote_names) | crypt):
        source = SimpleNamespace(client=client, remote=remote, identity=None)
        cipher = MobileCredentialCipher(source, app)
        try:
            cipher.credentials()
        except (PermissionError, OSError, ValueError, RuntimeError) as error:
            location_data.note(f'{remote}: cannot sort older history: {type(error).__name__}: {error}')
            continue  # Locked, or its history is not sealed by this app.
        kind = location_data.LOCALCRYPT if remote in crypt else location_data.OTHER
        owners.append((kind, stable_remote_name(source) or remote,
                       lambda data, cipher=cipher: cipher.transform(data, True)))
    return owners


def _claim_older_history(app):
    """Sort older encrypted history to unlocked connections, then refresh."""
    if getattr(app, '_saved_data_claiming', False):
        return
    owners = unlocked_owners(app)
    if not owners:
        return
    root = location_data.mobile_root(app.private_root)
    app._saved_data_claiming = True

    async def run():
        try:
            moved = await asyncio.to_thread(location_data.claim_history, root, app.private_root, owners)
        except (OSError, ValueError, RuntimeError) as error:
            location_data.note(f'sorting older history failed: {type(error).__name__}: {error}')
            moved = 0
        finally:
            app._saved_data_claiming = False
        location_data.note(f'sorted {moved} older file(s) with ' + ', '.join(label for _, label, _ in owners))
        state = app.native_host.state
        if moved and state.destination == 'settings' and (state.routes.get('settings') or [''])[-1] == ROUTE:
            show(app)
    try:
        asyncio.get_running_loop().create_task(run())
    except RuntimeError:
        app._saved_data_claiming = False


def configured_locations(app):
    """(kind, label) of every location the Folders hub knows, saved data or not.

    On My Phone is one location; each rclone copy kept on the device is listed
    by its folder name, as its reading history is.
    """
    found = [(location_data.LOCAL, location_data.DEVICE_LABEL)]
    try:
        from ..folder_hub import hub_entries
        snapshot = app.folder_controller().discovery_snapshot()
        for name, _, sources in hub_entries(snapshot.private_root, snapshot.jobs, snapshot.remote_names,
                                            snapshot.crypt_locations):
            for source, reference in sources:
                kind = _HUB_KINDS.get(source)
                label = name
                if kind == location_data.LOCAL:
                    if reference[0] == 'job':
                        label = snapshot.jobs[reference[1]]['target'].split('/', 1)[0]
                    else:
                        label = reference[1]
                if kind is not None and (kind, label) not in found:
                    found.append((kind, label))
    except Exception:
        pass  # Saved data is still listed when the hub cannot be read.
    return found


def _blank(kind, label):
    return location_data.Saved(kind, label, None, 0, 0, 0, 0, 0, 0)


def locations(app):
    """Every location, merging configured ones with those that keep data."""
    root = location_data.mobile_root(app.private_root)
    try:
        saved = location_data.summary(root, app.private_root, mobile=True)
    except (OSError, ValueError):
        saved = []
    items = {}
    for item in saved:
        items.setdefault((item.kind, item.label), item)
    for kind, label in configured_locations(app):
        items.setdefault((kind, label), _blank(kind, label))
    # Legacy folders and credentials follow Settings → Workspaces → Show Legacy.
    visible = getattr(app, 'legacy_name_visible', None)
    if visible is not None:
        items = {key: item for key, item in items.items() if visible(item.label, prefix='legacy')}
    order = {kind: index for index, kind in enumerate(location_data.KINDS)}
    return sorted(items.values(), key=lambda item: (order[item.kind], item.label != location_data.DEVICE_LABEL,
                                                    item.label.casefold()))


def display_name(app, item):
    """On My Phone / Tablet for this device's own files; other names as saved."""
    if item.kind == location_data.LOCAL and item.label == location_data.DEVICE_LABEL:
        from ..local_sources import device_files_label
        try:
            return device_files_label(app)
        except Exception:
            return 'On My Phone'
    return item.label


def section(app, item):
    """Page heading: device files and copies, LocalCrypt, Server or Rclone Remotes."""
    if item.kind == location_data.OTHER:
        try:
            shares = app.network_share_remotes()
        except Exception:
            shares = set()
        return SERVER if item.label in shares else REMOTES
    return SECTIONS[item.kind]


def summary_text(item):
    detail = location_data.describe(item)
    if not detail:
        return 'Nothing saved'
    if item.graph_bytes:
        detail += f' · {format_size(item.graph_bytes, binary_units=True)}'
    return _sentence(detail)


async def _run(app, title, detail, work, done, *, after):
    if not await prompt_confirm(app.main_window, title, detail):
        return False
    try:
        await asyncio.to_thread(work)
    except (OSError, ValueError, RuntimeError) as error:
        await prompt_message(app.main_window, 'Some saved data was kept', str(error))
    else:
        _refresh_hub(app)
        after(done)
    return True


def show_location(app, item, widget=None, status='', **kwargs):
    """One location's page: what it keeps, and what to delete."""
    root = location_data.mobile_root(app.private_root)
    # Reread, so the page is current after a delete.
    item = next((current for current in locations(app) if (current.kind, current.label) == (item.kind, item.label)),
                _blank(item.kind, item.label))
    children = []
    if status:
        children.append(connection_note(status))
    switches = {}
    if item.empty:
        children.append(connection_note('Nothing is saved for this location. Reading positions, recent files and '
                                        'graphs appear here when you open its documents.'))
    else:
        children.append(connection_heading('Choose what to delete'))
        rows = []
        for key, title in CHOICES:
            count = getattr(item, key)
            if count:
                switch = toga.Switch(f'{title} · {count}', value=key not in KEPT_BY_DEFAULT)
                switches[key] = switch
                rows.append(switch)
        children.append(connection_group(rows))
        if any(key in switches for key in KEPT_BY_DEFAULT):
            children.append(connection_note('Bookmarks and favourites are your own choices, so they are kept '
                                            'unless you turn them on.'))

        async def delete(widget=None, **kw):
            chosen = {key: key in switches and switches[key].value for key, _ in CHOICES}
            names = [title.lower() for key, title in CHOICES if chosen[key]]
            if not names:
                await prompt_message(app.main_window, 'Nothing chosen', 'Turn on what you want to delete.')
                return
            listed = names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' and ' + names[-1]
            await _run(app, 'Delete saved data?',
                       f'Delete {listed} for {display_name(app, item)}? Your files are not changed.',
                       lambda: location_data.delete_saved(root, app.private_root, item, mobile=True, **chosen),
                       'Saved data deleted.', after=lambda done: show_location(app, item, status=done))
        children.append(_destructive_group([('Delete…', delete)]))
        children.append(connection_note('No password is needed, even while this location is locked.'))
    if item.kind == location_data.LOCAL and item.label == location_data.DEVICE_LABEL:
        children.append(connection_note(f'Files in {display_name(app, item)}, subfolders included. '
                                        'Each rclone copy has its own page.'))
    _show(app, children, route=LOCATION_ROUTE, title=display_name(app, item),
          subtitle=f'{section(app, item)} · {summary_text(item)}')


def show(app, widget=None, status='', **kwargs):
    root = location_data.mobile_root(app.private_root)
    history_root = app.private_root

    def after(done):
        show(app, status=done)

    children = []
    if status:
        children.append(connection_note(status))
    found = locations(app)
    _claim_older_history(app)
    for heading in HEADINGS:
        rows = [credential_package_row(display_name(app, item), summary_text(item),
                                       lambda widget=None, item=item, **kw: show_location(app, item),
                                       icon=ICONS[item.kind])
                for item in found if section(app, item) == heading]
        if rows:
            children += [connection_heading(heading), connection_group(rows)]

    # Data from earlier versions that names no location without its password,
    # shown only with Settings → Workspaces → Show Legacy.
    history, index = (location_data.unsorted(root, history_root)
                      if getattr(app, 'show_legacy_session', False) else ([], []))
    if history or index:
        async def delete_unsorted(widget=None, **kw):
            await _run(app, 'Delete data from earlier versions?',
                       'Delete reading history and file name index parts that are not sorted by location yet? '
                       'Open readers will not save their old position again until reopened.',
                       lambda: location_data.delete_unsorted(root, history_root),
                       'Data from earlier versions deleted.', after=after)
        children += [connection_heading('From earlier versions'),
                     _destructive_group([('Delete unsorted data…', delete_unsorted)]),
                     connection_note(f'{_sentence(location_data.describe_unsorted(history, index))} for connections '
                                     'not opened since this version. They are sorted by location when you open '
                                     'those documents again.')]

    from .reader_history import actions as history_actions
    def refreshing(handler):
        # Clearing history changes every location's counts.
        async def run(widget=None, **kw):
            await handler(widget)
            if app.native_host.state.destination == 'settings':
                show(app)
        return run
    actions = [(title, refreshing(handler)) for title, handler, _ in history_actions(app)]
    if any(item.graphs for item in found):
        async def delete_graphs(widget=None, **kw):
            await _run(app, 'Delete all saved graphs?', 'Every library graph is rebuilt the next time you open it.',
                       lambda: location_data.delete_all_graphs(root), 'All saved graphs deleted.', after=after)
        actions.append(('Delete all graphs…', delete_graphs))
    sealed = location_data.session_list_files(history_root, mobile=True)
    if sealed:
        async def delete_sealed(widget=None, **kw):
            await _run(app, 'Delete session-only lists?',
                       'Delete recent files and favourites saved for session-only connections? '
                       'No password is needed and your files are kept.',
                       lambda: location_data.delete_session_lists(history_root, mobile=True),
                       'Session-only lists deleted.', after=after)
        actions.append(('Delete session-only lists…', delete_sealed))
    note = ('Saved positions and recent files are cleared for every source and window, including locked ones. '
            'Graphs are rebuilt when a library next opens.')
    if sealed:
        note += f' {len(sealed)} encrypted list(s) belong to session-only connections.'
    children += [connection_heading('All locations'), _destructive_group(actions),
                 connection_note(note + ' Bookmarks, favourites and your files are kept.')]

    from .playlists import actions as playlist_actions
    children += [connection_heading('Notes Library playlists'),
                 _destructive_group([(title, handler) for title, handler, _ in playlist_actions(app)]),
                 connection_note('Deleting a playlist also removes its playback position. Unlock protected storage '
                                 'to list its playlists. Source notes are kept.')]

    def everything():
        from services.documents.history_controls import clear_recent_files, clear_saved_positions
        location_data.delete_all_graphs(root)
        clear_saved_positions(app.private_root, mobile=True)
        clear_recent_files(app.private_root, mobile=True)

    async def delete_everything(widget=None, **kw):
        await _run(app, 'Delete all saved data?',
                   'Delete every saved graph, saved reading positions and recent files? '
                   'Your files, settings, bookmarks, favourites and credentials are kept.',
                   everything, 'All saved data deleted.', after=after)
    children += [connection_heading('Everything'),
                 _destructive_group([('Delete all saved data…', delete_everything)]),
                 connection_note('Graphs, reading positions and recent files for every location. Your files, '
                                 'settings, bookmarks, favourites and credentials are kept.')]
    _show(app, children, route=ROUTE, title=TITLE, revealed=lambda: show(app),
          subtitle='Tap a location to see what Logistics keeps for it and delete it. Deleting saved data never '
                   'changes your files and needs no password.')
