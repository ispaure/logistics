"""Saved data & caches: review and delete what Logistics keeps, per location."""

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

from .forms import SettingsLabel

TITLE = 'Saved data & caches'
CHOICES = (('graphs', 'Saved graph'), ('positions', 'Reading positions'), ('bookmarks', 'Bookmarks'),
           ('recent', 'Recent files'), ('favourites', 'Favourites'), ('indexes', 'File name index'))
_show_older = {}


def _heading(text):
    return SettingsLabel(text, style=Pack(font_weight='bold', margin_top=16))


def _button(text, handler, *, destructive=True):
    button = toga.Button(text, on_press=handler, style=Pack(height=48, margin_top=4))
    button._settings_destructive = destructive
    return button


def _refresh_hub(app):
    for destination in ('home', 'documents'):
        try:
            app.refresh_hub(destination)
        except Exception:
            pass


async def _run(app, title, detail, work, done, *, confirm=True):
    if confirm and not await prompt_confirm(app.main_window, title, detail):
        return False
    try:
        await asyncio.to_thread(work)
    except (OSError, ValueError, RuntimeError) as error:
        await prompt_message(app.main_window, 'Some saved data was kept', str(error))
        show(app)
        return False
    _refresh_hub(app)
    show(app, status=done)
    return True


def show_location(app, item, widget=None, **kwargs):
    """Choose what to delete for one location."""
    from .titles import page_title
    root = location_data.mobile_root(app.private_root)
    box = toga.Box(style=Pack(direction=COLUMN, margin=16))
    box.add(toga.Button('Back', on_press=lambda widget, **kw: show(app), style=Pack(height=48)))
    box.add(page_title(item.label))
    box.add(SettingsLabel(location_data.describe(item).capitalize() + '.'))
    switches = {}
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
                   'Saved data deleted.')
    box.add(_button('Delete…', delete))
    app.show_view(toga.ScrollContainer(horizontal=False, content=box, style=Pack(flex=1)),
                  destination='settings', route='saved-data-location', title=item.label)


def show(app, widget=None, status='', **kwargs):
    from .titles import page_title
    root = location_data.mobile_root(app.private_root)
    history_root = app.private_root
    try:
        saved = location_data.summary(root, history_root, mobile=True)
    except (OSError, ValueError):
        saved = []
    box = toga.Box(style=Pack(direction=COLUMN, margin=16))
    box.add(toga.Button('Back to Settings', on_press=app.show_settings, style=Pack(height=48)))
    box.add(page_title(TITLE))
    box.add(SettingsLabel('Library graphs and reading history are saved so locations open faster. '
                          'Deleting them never changes your files. Locked locations can be cleared '
                          'without their password.'))

    box.add(_heading('By location'))
    kind = None
    for item in saved:
        if item.kind != kind:
            kind = item.kind
            box.add(SettingsLabel(location_data.KIND_TITLES[kind], style=Pack(margin_top=12)))
        row = toga.Box(style=Pack(direction=COLUMN, margin_top=8))
        row.add(toga.Label(item.label))
        detail = location_data.describe(item)
        if item.graph_bytes:
            detail += f' ({format_size(item.graph_bytes, binary_units=True)})'
        row.add(toga.Label(detail, style=Pack(font_size=12)))
        row.add(_button('Delete…', lambda widget, item=item, **kw: show_location(app, item), destructive=False))
        box.add(row)
    sealed = location_data.session_list_files(history_root, mobile=True)
    if sealed:
        row = toga.Box(style=Pack(direction=COLUMN, margin_top=8))
        row.add(toga.Label('Session-only recent and favourites'))
        row.add(toga.Label(f'{len(sealed)} encrypted list(s)', style=Pack(font_size=12)))

        async def delete_sealed(widget=None, **kw):
            await _run(app, 'Delete encrypted lists?',
                       'Delete recent files and favourites saved for session-only connections? '
                       'No password is needed and your files are kept.',
                       lambda: location_data.delete_session_lists(history_root, mobile=True), 'Encrypted lists deleted.')
        row.add(_button('Delete encrypted lists…', delete_sealed))
        box.add(row)
    if not saved and not sealed:
        box.add(SettingsLabel('No saved data.'))
    if any(item.graphs for item in saved):
        async def delete_graphs(widget=None, **kw):
            await _run(app, 'Delete all saved graphs?', 'Every library graph is rebuilt the next time you open it.',
                       lambda: location_data.delete_all_graphs(root), 'All saved graphs deleted.')
        box.add(_button('Delete all graphs…', delete_graphs))

    key = str(app.private_root)

    def toggle(widget, **kw):
        _show_older[key] = widget.value
        show(app)
    box.add(toga.Switch('Show older saved data', value=_show_older.get(key, False), on_change=toggle,
                        style=Pack(margin_top=12)))
    if _show_older.get(key, False):
        older = location_data.older_history(root, history_root)
        box.add(SettingsLabel(f'{len(older)} reading history file(s) saved before Logistics sorted them by location.'
                              if older else 'No older saved data.'))
        if older:
            async def delete_older(widget=None, **kw):
                await _run(app, 'Delete older reading history?',
                           'Delete saved positions and bookmarks not yet sorted by location? Open readers will '
                           'not save their old position again until reopened.',
                           lambda: location_data.delete_older_history(root, history_root), 'Older history deleted.')
            box.add(_button('Delete older saved data…', delete_older))

    box.add(_heading('Reading history for every location'))
    from .reader_history import controls as history_controls
    history_controls(app, box)
    from .playlists import controls as playlist_controls
    playlist_controls(app, box)

    box.add(_heading('Everything'))

    def everything():
        from services.documents.history_controls import clear_recent_files, clear_saved_positions
        location_data.delete_all_graphs(root)
        clear_saved_positions(app.private_root, mobile=True)
        clear_recent_files(app.private_root, mobile=True)

    async def delete_everything(widget=None, **kw):
        await _run(app, 'Delete all saved data?',
                   'Delete every saved graph, saved reading positions and recent files? '
                   'Your files, settings, bookmarks, favourites and credentials are kept.',
                   everything, 'All saved data deleted.')
    box.add(_button('Delete all saved data…', delete_everything))
    if status:
        box.add(SettingsLabel(status, style=Pack(margin_top=12)))
    app.show_view(toga.ScrollContainer(horizontal=False, content=box, style=Pack(flex=1)),
                  destination='settings', route='saved-data', title=TITLE)
