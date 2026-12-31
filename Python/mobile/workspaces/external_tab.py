"""Live removable drives in the iOS Local workspace."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = 'Marc-André Voyer'
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"


import asyncio

import toga
from toga.style import Pack
from toga.style.pack import COLUMN

from commonUtils.ui.native.forms import FittedLabel
from services.mobile_prompts import message
from ..files.apple_drives import Access, SavedFolder, connected_drives, inspect_folders, resolve
from ..files.external import locations, external_roots
from ..ui.appearance.controls import list_button
from ..ui.control_icons import button_icons
from ..ui.metrics import TOUCH_TARGET, CONTROL_TEXT


def drive_rows(connected, available, active):
    """Use identifiers to merge duplicate presentations, never labels to authorize a folder."""
    rows = []
    covered = set()
    for label, provider in active.items():
        saved = getattr(provider, 'access_id', None)
        if saved:
            covered.add(saved)
        rows.append(('open', label, provider.volume.name))
    for key, name, volume in available:
        if key not in covered:
            rows.append(('saved', key, name))
    volumes = {volume for _, _, volume in available if volume}
    for drive in connected:
        if not drive.uuid or drive.uuid not in volumes:
            rows.append(('grant', drive.uuid, drive.name))
    return tuple(rows)


async def reopen_saved_folder(app, key, valid):
    """Revalidate saved access after resolution, including Forget in another window."""
    from .external import attach_folder
    store = Access(app.private_root)
    item = next((v for v in store.items() if v['id'] == key), None)
    if item is None:
        return None
    url, stale = await asyncio.to_thread(resolve, item)
    if not valid() or item not in store.items():
        return None
    provider = attach_folder(app, url, expected_volume=item['volume'])
    provider.access_id = key
    if stale:
        store.remember(provider, replace=key)
    return provider


async def picker_drives(app, *, writable):
    """Offer connected folders without prompting for new permissions."""
    active = external_roots(app)
    try:
        items = Access(app.private_root).items()
    except (OSError, ValueError):
        items = []
    if not items and not active:
        return {}
    available, gone = await asyncio.to_thread(ExternalTab.scan, items, active, writable=writable)
    roots = {label: provider for label, provider in active.items()
             if label not in gone and not (writable and provider.read_only)}
    opened = {getattr(provider, 'access_id', None) for provider in active.values()
              if provider.label not in gone}
    for key, name, _ in available:
        if key in opened:
            continue
        base = 'External · ' + name
        label, number = base, 2
        while label in roots:
            label = f'{base} ({number})'
            number += 1
        roots[label] = SavedFolder(key)
    return roots


class ExternalTab:
    def __init__(self, app):
        self.app = app
        self.content = toga.Box(style=Pack(direction=COLUMN))
        self.status = FittedLabel('Looking for drives…', style=Pack(margin=(6, 4)))
        self.content.add(self.status)
        self.rows = None
        self.task = None
        self.opening = False

    def start(self):
        if self.task is None or self.task.done():
            self.task = self.app.loop.create_task(self.watch())

    def selected(self):
        app = self.app
        return (app.active_host and app.folder_source == 'Local' and app.folder_local_group == 'External'
                and self.content.parent is app.folder_list)

    async def watch(self):
        from rubicon.objc import ObjCClass
        from .drive_actions import Shortcuts, busy
        while self.selected():
            if (not self.opening and self.content._impl.native.window is not None
                    and ObjCClass('UIApplication').sharedApplication.applicationState == 0):
                try:
                    drives = connected_drives()
                    items = Access(self.app.private_root).items()
                    active = external_roots(self.app)
                    available, gone = await asyncio.to_thread(self.scan, items, active)
                    if not self.selected():
                        return
                    for label in gone:
                        provider = active.pop(label)
                        registry = locations(self.app)
                        if not busy(self.app) and registry.roots.get(label) is provider:
                            registry.disconnect(label)
                    rows = drive_rows(drives, available, active)
                    if Shortcuts(self.app.private_root).items:
                        rows += (('shortcuts', '', 'Folder shortcuts…'),)
                    self.render(rows)
                except (OSError, ValueError, RuntimeError) as error:
                    self.render((), error=str(error))
            await asyncio.sleep(1.5)

    @staticmethod
    def scan(items, active, *, writable=False):
        gone = []
        for label, provider in active.items():
            try:
                provider.require_connected()
            except OSError:
                gone.append(label)
        return inspect_folders(items, writable=writable), gone

    def render(self, rows, error=''):
        if self.rows == (rows, error):
            return
        self.rows = rows, error
        for child in list(self.content.children)[1:]:
            self.content.remove(child)
        self.status.text = error or ('Connected drives and folders' if rows else
            'Connect a drive or SD card. If it doesn’t appear, choose its folder in Files.')
        for kind, key, name in rows:
            async def open_row(widget, *, action=kind, value=key, **kwargs):
                await self.open(action, value)
            text = name + (' · Allow access…' if kind == 'grant' else '')
            button = list_button(toga.Button(text, on_press=open_row,
                style=Pack(height=TOUCH_TARGET, font_size=CONTROL_TEXT)))
            self.content.add(button_icons(button, [('storage_drive', '')]))

    async def open(self, kind, key):
        from .external import _apple_folder
        if self.opening:
            return
        self.opening = True
        app = self.app
        generation = app.navigation_generation

        def valid():
            return self.selected() and app.navigation_generation == generation

        try:
            if kind == 'shortcuts':
                from .external import open_external
                await open_external(app)
                return
            if kind == 'open':
                provider = external_roots(app).get(key)
                if provider is None:
                    raise OSError('That folder is no longer connected.')
            elif kind == 'grant':
                provider = await _apple_folder(app, valid)
            else:
                provider = await reopen_saved_folder(app, key, valid)
            if provider is not None and valid():
                provider.require_connected()
                await app.show_files(location=(provider.label, ''), location_provider=provider)
        except (OSError, ValueError, RuntimeError) as error:
            if valid():
                await message(app.main_window, 'Could not open external storage', str(error), valid=valid)
        finally:
            self.opening = False
