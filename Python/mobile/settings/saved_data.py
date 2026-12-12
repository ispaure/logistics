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
from toga.style.pack import COLUMN

from commonUtils.filesystem import format_size
from services import location_data
from services.mobile_prompts import confirm as prompt_confirm, message as prompt_message

from .forms import SettingsLabel, page_button

TITLE = 'Saved data & caches'
ROUTE, LOCATION_ROUTE = 'saved-data', 'saved-data-location'
CHOICES = (('graphs', 'Saved graphs'), ('positions', 'Reading positions'), ('bookmarks', 'Bookmarks'),
           ('recent', 'Recent files'), ('favourites', 'Favourites'), ('indexes', 'File name index'))
_HUB_KINDS = {'Local': location_data.LOCAL, 'LocalCrypt': location_data.LOCALCRYPT, 'Remote': location_data.OTHER}
_show_older = {}


def _heading(text):
    return SettingsLabel(text, style=Pack(font_weight='bold', margin_top=16))


def _button(text, handler, *, destructive=True):
    button = toga.Button(text, on_press=handler, style=Pack(height=48, margin_top=4))
    button._settings_destructive = destructive
    return button


def _page(app, box, route, title):
    app.show_view(toga.ScrollContainer(horizontal=False, content=box, style=Pack(flex=1)),
                  destination='settings', route=route, title=title)


def _refresh_hub(app):
    for destination in ('home', 'documents'):
        try:
            app.refresh_hub(destination)
        except Exception:
            pass


def configured_locations(app):
    """(kind, label) of every location the Folders hub knows, saved data or not."""
    found = [(location_data.LOCAL, location_data.DEVICE_LABEL)]
    try:
        from ..folder_hub import hub_entries
        snapshot = app.folder_controller().discovery_snapshot()
        for name, _, sources in hub_entries(snapshot.private_root, snapshot.jobs, snapshot.remote_names,
                                            snapshot.crypt_locations):
            for source, _ in sources:
                kind = _HUB_KINDS.get(source)
                if kind is not None and (kind, name) not in found:
                    found.append((kind, name))
    except Exception:
        pass  # Saved data is still listed when the hub cannot be read.
    return found


def locations(app):
    """Every location, merging configured ones with those that keep data."""
    root = location_data.mobile_root(app.private_root)
    try:
        saved = location_data.summary(root, app.private_root, mobile=True)
    except (OSError, ValueError):
        saved = []
    items = {}
    for item in saved:
        key = item.kind, item.label
        items.setdefault(key, item)
    for kind, label in configured_locations(app):
        items.setdefault((kind, label), location_data.Saved(kind, label, None, 0, 0, 0, 0, 0, 0))
    order = {kind: index for index, kind in enumerate(location_data.KINDS)}
    return sorted(items.values(), key=lambda item: (order[item.kind], item.label != location_data.DEVICE_LABEL,
                                                    item.label.casefold()))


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
    from .titles import page_title
    root = location_data.mobile_root(app.private_root)
    # Reread, so the page is current after a delete.
    item = next((current for current in locations(app) if (current.kind, current.label) == (item.kind, item.label)),
                location_data.Saved(item.kind, item.label, None, 0, 0, 0, 0, 0, 0))
    box = toga.Box(style=Pack(direction=COLUMN, margin=16))
    box.add(page_title(item.label))
    box.add(SettingsLabel(location_data.KIND_TITLES[item.kind]))
    switches = {}
    if item.empty:
        box.add(SettingsLabel('Nothing is saved for this location yet. Reading positions, recent files and graphs '
                              'appear here once you open documents from it.', style=Pack(margin_top=12)))
    else:
        detail = location_data.describe(item)
        if item.graph_bytes:
            detail += f' ({format_size(item.graph_bytes, binary_units=True)})'
        box.add(SettingsLabel(detail[:1].upper() + detail[1:] + '.', style=Pack(margin_top=12)))
        box.add(_heading('Delete'))
        for key, title in CHOICES:
            if getattr(item, key):
                # Bookmarks and favourites are your own choices: kept unless turned on.
                switch = toga.Switch(title, value=key not in ('bookmarks', 'favourites'), style=Pack(margin_top=8))
                switches[key] = switch
                box.add(switch)

        async def delete(widget=None, **kw):
            chosen = {key: key in switches and switches[key].value for key, _ in CHOICES}
            if not any(chosen.values()):
                return
            await _run(app, 'Delete saved data?',
                       f'Delete the chosen data for {item.label}? Your files are not changed, '
                       'and no password is needed.',
                       lambda: location_data.delete_saved(root, app.private_root, item, mobile=True, **chosen),
                       'Saved data deleted.', after=lambda done: show_location(app, item, status=done))
        box.add(_button('Delete…', delete))
    if status:
        box.add(SettingsLabel(status, style=Pack(margin_top=12)))
    _page(app, box, LOCATION_ROUTE, item.label)


def show(app, widget=None, status='', **kwargs):
    from .titles import page_title
    root = location_data.mobile_root(app.private_root)
    history_root = app.private_root
    box = toga.Box(style=Pack(direction=COLUMN, margin=16))
    box.add(page_title(TITLE))
    box.add(SettingsLabel('Choose a location to see what Logistics keeps for it and delete it, even while it is '
                          'locked. Deleting saved data never changes your files.'))

    def after(done):
        show(app, status=done)

    found = locations(app)
    kind = None
    for item in found:
        if item.kind != kind:
            kind = item.kind
            box.add(_heading(location_data.KIND_TITLES[kind]))
        detail = location_data.describe(item) or 'Nothing saved'
        box.add(page_button(item.label, on_press=lambda widget, item=item, **kw: show_location(app, item),
                            style=Pack(height=48, margin_top=4)))
        box.add(SettingsLabel(detail[:1].upper() + detail[1:], style=Pack(font_size=12)))

    box.add(_heading('All locations'))
    from .reader_history import controls as history_controls
    history_controls(app, box)
    if any(item.graphs for item in found):
        async def delete_graphs(widget=None, **kw):
            await _run(app, 'Delete all saved graphs?', 'Every library graph is rebuilt the next time you open it.',
                       lambda: location_data.delete_all_graphs(root), 'All saved graphs deleted.', after=after)
        box.add(_button('Delete all graphs…', delete_graphs))
    sealed = location_data.session_list_files(history_root, mobile=True)
    if sealed:
        async def delete_sealed(widget=None, **kw):
            await _run(app, 'Delete encrypted lists?',
                       'Delete recent files and favourites saved for session-only connections? '
                       'No password is needed and your files are kept.',
                       lambda: location_data.delete_session_lists(history_root, mobile=True),
                       'Encrypted lists deleted.', after=after)
        box.add(_button('Delete session-only lists…', delete_sealed))
        box.add(SettingsLabel(f'{len(sealed)} encrypted recent and favourites list(s) for session-only connections.',
                              style=Pack(font_size=12)))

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
    box.add(_button('Delete all saved data…', delete_everything))

    key = str(app.private_root)

    def toggle(widget, **kw):
        _show_older[key] = widget.value
        show(app)
    box.add(toga.Switch('Show older saved data', value=_show_older.get(key, False), on_change=toggle,
                        style=Pack(margin_top=16)))
    if _show_older.get(key, False):
        older = location_data.older_history(root, history_root)
        box.add(SettingsLabel(f'{len(older)} reading history file(s) saved before Logistics sorted them by location. '
                              'Opening a document sorts its history.' if older else 'No older saved data.'))
        if older:
            async def delete_older(widget=None, **kw):
                await _run(app, 'Delete older reading history?',
                           'Delete saved positions and bookmarks not yet sorted by location? Open readers will '
                           'not save their old position again until reopened.',
                           lambda: location_data.delete_older_history(root, history_root),
                           'Older history deleted.', after=after)
            box.add(_button('Delete older saved data…', delete_older))

    from .playlists import controls as playlist_controls
    playlist_controls(app, box)
    if status:
        box.add(SettingsLabel(status, style=Pack(margin_top=12)))
    _page(app, box, ROUTE, TITLE)
