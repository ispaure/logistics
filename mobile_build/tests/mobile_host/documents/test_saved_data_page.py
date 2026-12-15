"""Mobile Cache & history lists neural views per location and deletes them."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from services import location_data as data


def walk(view):
    yield view
    for child in getattr(view, 'children', ()):
        yield from walk(child)
    content = getattr(view, 'content', None)
    if content is not None:
        yield from walk(content)


class SavedDataPageTests(unittest.TestCase):
    def setUp(self):
        from mobile_build.tests.support.app import create_app
        self.app = create_app(self)
        self.root = data.mobile_root(self.app.private_root)
        # Neural views in two device folders; both belong to This device.
        for name, label in (('a', 'Notes/Library'), ('c', 'Work/Library')):
            data.Location(data.LOCAL, self.root / data.LOCAL / (name * 64), label).write('graph.z', b'1')
        self.shown = []
        # The page opens from Settings; a first visit only opens while Settings is shown.
        self.app.native_host.state.destination = 'settings'
        original = self.app.show_view

        def capture(view, **kwargs):
            if kwargs.get('route') in ('saved-data', 'saved-data-location'):
                self.shown.append((view, kwargs))
                state = self.app.native_host.state
                state.destination = 'settings'
                state.routes['settings'] = [kwargs['route']]
                return None
            return original(view, **kwargs)
        self.enterContext(patch.object(self.app, 'show_view', side_effect=capture))
        # Settings shows the last captured page, as its route stack would.
        body = self.app.routes.body
        self.enterContext(patch.object(self.app.routes, 'body', side_effect=lambda destination=None: (
            self.shown[-1][0] if destination == 'settings' and self.shown else body(destination))))

    def settle(self):
        """Let background counting finish, as a person waiting on the page would."""
        async def finish():
            while pending := [task for task in asyncio.all_tasks() if task is not asyncio.current_task()]:
                await asyncio.gather(*pending)
        self.app.loop.run_until_complete(finish())

    def texts(self):
        # Location rows read "Name\nwhat it keeps"; notes wrap to fit.
        self.settle()
        found = []
        for widget in walk(self.shown[-1][0]):
            text = getattr(widget, 'text', '')
            if isinstance(text, str) and text:
                found += [text.split('\n')[0], ' '.join(text.split())]
        return found

    def press(self, title, *, confirm=True, index=0):
        self.settle()
        buttons =[widget for widget in walk(self.shown[-1][0])
                   if isinstance(getattr(widget, 'text', None), str) and widget.text.split('\n')[0] == title
                   and hasattr(widget, 'on_press')]
        button = buttons[index]
        with patch.object(self.app.main_window, 'dialog', AsyncMock(return_value=confirm)):
            result = button.on_press()
            if asyncio.iscoroutine(result):
                self.app.loop.run_until_complete(result)
            else:
                async def finish():
                    while pending := [task for task in asyncio.all_tasks() if task is not asyncio.current_task()]:
                        await asyncio.gather(*pending)
                self.app.loop.run_until_complete(finish())

    def test_reset_page_opens_saved_data_and_deletes_per_location_and_all(self):
        from mobile.settings.categories import SettingsCategories
        reset = SettingsCategories(self.app).reset()
        opener = next(widget for widget in walk(reset) if getattr(widget, 'text', '') == 'Cache & history')
        self.assertTrue(opener._settings_opens_page)
        opener.on_press()
        self.settle()
        self.assertEqual(self.shown[-1][1]['destination'], 'settings')
        texts = self.texts()
        self.assertIn('On My Phone 2 cached neural views · 2 B', texts, 'Device folders stay within On My Phone')
        self.assertNotIn('Notes', texts)
        self.assertNotIn('Back to Settings', texts, 'The native back arrow returns')
        self.assertIn('Clear all saved positions…', texts, 'Reader history moved here from Reset')
        self.assertIn('Delete all cache and history…', texts)
        self.press('On My Phone')
        self.assertEqual(self.shown[-1][1]['route'], 'saved-data-location')
        self.assertNotIn('Back', self.texts())
        switches = [widget for widget in walk(self.shown[-1][0]) if type(widget).__name__ == 'Switch']
        self.assertEqual(len(switches), 1)
        self.assertIn('Neural view cache · 2', self.texts())
        self.press('Delete…', confirm=False)
        self.assertEqual(len(data.entries(self.root)), 2, 'Declining keeps the graphs')
        self.press('Delete…')
        self.assertEqual(data.entries(self.root), [])
        self.assertIn('Entries deleted. Your files and libraries are unchanged.', self.texts())

    def test_the_library_cache_is_one_store_per_location_and_for_all(self):
        from mobile.libraries import library_cache
        from mobile.settings import saved_data
        from services.location_cache.known_libraries import plain
        index = library_cache.index(self.app)
        for category in ('notes', 'comics'):
            index.replace(data.LOCAL, data.DEVICE_LABEL, category,
                          [dict(source='Shared files', folder=category, name=category)], plain())
        saved_data.show(self.app)
        texts = self.texts()
        self.assertTrue(any(text.startswith('On My Phone 2 cached neural views, 2 cached libraries · ')
                            for text in texts), texts)
        self.assertIn('Delete library cache…', texts)
        self.press('On My Phone')
        self.assertIn('Library cache · 2', self.texts(), 'One switch covers notes, books and comics')
        saved_data.show(self.app)
        self.press('Delete library cache…')
        self.assertEqual(index.counts(), {})
        self.assertEqual(len(data.entries(self.root)), 2, 'Neural views are kept')

    def wait_to_open(self):
        from mobile.settings import saved_data
        self.app.loop.run_until_complete(asyncio.sleep(saved_data.FIRST_COUNT_WAIT + .15))

    def test_a_slow_first_count_opens_with_progress_and_quick_ones_open_complete(self):
        import threading
        from mobile.settings import saved_data
        release = threading.Event()
        original = saved_data.locations

        def slow(*args, **kwargs):
            release.wait(5)
            return original(*args, **kwargs)
        with patch.object(saved_data, 'locations', side_effect=slow):
            saved_data.show(self.app)
            self.assertEqual(self.shown, [], 'A first visit waits briefly for its counts')
            self.wait_to_open()
            page = self.shown[-1][0]
            texts = [' '.join(getattr(widget, 'text', '').split()) for widget in walk(page)]
            self.assertIn('Counting…', texts, 'A slow count opens the page with progress')
            self.assertTrue(any(type(widget).__name__ == 'ActivityIndicator' for widget in walk(page)))
            self.assertIn('Delete all cache and history…', texts, 'Actions for every location are ready')
            release.set()
            self.assertIn('On My Phone 2 cached neural views · 2 B', self.texts())
        self.assertNotIn('Counting…', self.texts())
        # Reopening shows the last counts at once, with no progress row to flash.
        saved_data.show(self.app)
        page = self.shown[-1][0]
        texts = [' '.join(getattr(widget, 'text', '').split()) for widget in walk(page)]
        self.assertFalse(any('counts' in text.casefold() or 'counting' in text.casefold() for text in texts))
        self.assertTrue(any(text.startswith('On My Phone') for text in texts))
        rows = list(page.content.children)
        shown = len(self.shown)
        self.settle()
        self.assertEqual(list(page.content.children), rows, 'An unchanged recount leaves the page alone')
        self.assertEqual(len(self.shown), shown, 'Counting never opens another page')

    def test_a_quick_first_count_opens_the_page_complete(self):
        from mobile.settings import saved_data
        saved_data.show(self.app)
        self.settle()
        self.assertEqual(len(self.shown), 1)
        texts = self.texts()
        self.assertNotIn('Counting…', texts)
        self.assertIn('On My Phone 2 cached neural views · 2 B', texts)

    def test_leaving_settings_while_the_first_count_runs_opens_nothing(self):
        from mobile.settings import saved_data
        saved_data.show(self.app)
        self.app.native_host.state.destination = 'home'
        self.settle()
        self.assertEqual(self.shown, [])

    def test_replacing_rows_keeps_the_header_when_the_title_moved_to_the_bar(self):
        # iOS moves the page title into the top bar; counting by position then
        # kept the old "Counting…" row below the new counts.
        import toga
        from mobile.settings.forms import ConnectionSettingsPage
        old, new = toga.Label('Counting…'), toga.Label('Counts')
        page = ConnectionSettingsPage(self.app, 'Saved data', 'What each place keeps', [old])
        title, note = page.content.children[:2]
        page.content.remove(title)
        page.replace([new])
        self.assertEqual(list(page.content.children), [note, new])

    def test_counts_that_finish_after_leaving_the_page_do_not_navigate(self):
        """A second tap on Settings pops to its first page while counts are still running."""
        import threading
        from mobile.settings import saved_data
        release = threading.Event()
        original = saved_data.locations

        def slow(*args, **kwargs):
            release.wait(5)
            return original(*args, **kwargs)
        with patch.object(saved_data, 'locations', side_effect=slow):
            saved_data.show(self.app)
            self.wait_to_open()
            page = self.shown[-1][0]
            # UIKit is popping to Settings' first page; the route list has not caught up yet.
            first_page = object()
            with patch.object(self.app.routes, 'body', return_value=first_page):
                release.set()
                self.settle()
        self.assertEqual([view for view, _ in self.shown], [page], 'No page is pushed into the pop')
        texts = [' '.join(getattr(widget, 'text', '').split()) for widget in walk(page)]
        self.assertIn('Counting…', texts, 'The page that left is not redrawn')

    def test_configured_locations_are_listed_without_saved_data(self):
        from mobile.settings import saved_data
        with patch.object(saved_data, 'configured_locations', return_value=[
                (data.LOCAL, data.DEVICE_LABEL), (data.LOCALCRYPT, 'Vault'), (data.OTHER, 'Drive'),
                (data.LOCALCRYPT, 'Legacy Vault')]), \
                patch.object(self.app, 'legacy_name_visible',
                             lambda name, prefix='legacy-': not name.casefold().startswith(prefix), create=True):
            saved_data.show(self.app)
            texts = self.texts()
            self.assertIn('Vault', texts)
            self.assertIn('Drive', texts)
            self.assertNotIn('Legacy Vault', texts, 'Legacy credentials follow Show Legacy')
            self.press('Vault')
            self.assertIn('Nothing kept for this location yet. Its cache and reading history appear '
                          'here once you open its documents.', self.texts())

    def test_copies_join_on_this_device_and_server_shares_are_apart_from_remotes(self):
        from types import SimpleNamespace
        from mobile.settings import saved_data
        jobs = {'j1': dict(target='Server-Lib-Calibre', remote='Server-Lib-Calibre', crypt=False)}
        snapshot = SimpleNamespace(private_root=self.app.private_root, jobs=jobs, remote_names=(), crypt_locations=())
        controller = SimpleNamespace(discovery_snapshot=lambda: snapshot)
        with patch.object(self.app, 'folder_controller', lambda: controller, create=True), \
                patch.object(self.app, 'network_share_remotes', lambda: {'Computer'}, create=True), \
                patch('mobile.workspaces.folder_choices.hub_entries', return_value=[
                    ('Server-Lib-Calibre', (), [('Local', ('job', 'j1'))]),
                    ('Vault', (), [('LocalCrypt', ('crypt', 'Vault'))]),
                    ('Computer', (), [('Remote', ('remote', 'Computer'))]),
                    ('Drive', (), [('Remote', ('remote', 'Drive'))])]):
            self.assertEqual(saved_data.configured_locations(self.app), [
                (data.LOCAL, data.DEVICE_LABEL), (data.LOCAL, 'Server-Lib-Calibre'), (data.LOCALCRYPT, 'Vault'),
                (data.OTHER, 'Computer'), (data.OTHER, 'Drive')])
            saved_data.show(self.app)
            texts = self.texts()
            order = [text for text in texts if text in ('On this device', 'LocalCrypt', 'Server', 'Rclone Remotes',
                                                         'On My Phone', 'Server-Lib-Calibre', 'Vault', 'Computer',
                                                         'Drive')]
            self.assertEqual(list(dict.fromkeys(order)), [
                'On this device', 'On My Phone', 'Server-Lib-Calibre', 'LocalCrypt', 'Vault',
                'Server', 'Computer', 'Rclone Remotes', 'Drive'])
            self.press('On My Phone')
            self.assertIn('Files in On My Phone, subfolders included. Each rclone copy has its own page.',
                          self.texts())

    def test_copy_reading_history_is_listed_under_its_copy(self):
        from mobile.settings import saved_data
        from services.documents.phone_storage_paths import COPIES_ALIAS
        positions = self.app.private_root / 'ReaderPositions' / 'Local' / ('d' * 64)
        positions.mkdir(parents=True)
        (positions / ('e' * 64 + '.json')).write_text('{}')
        location = data.history_location(('local', COPIES_ALIAS, 'Server-Lib-Calibre/Sputnik Sweetheart.epub'),
                                          None, self.root)
        data.remember_history(location, self.app.private_root, positions / ('e' * 64 + '.json'))
        saved_data.show(self.app)
        texts = self.texts()
        self.assertIn('Server-Lib-Calibre 1 reading position', texts)
        self.assertIn('On My Phone 2 cached neural views · 2 B', texts)

    def test_back_to_the_list_rereads_its_counts(self):
        from mobile.settings import saved_data
        saved_data.show(self.app)
        self.settle()
        page = self.shown[-1][0]
        self.assertIn('On My Phone 2 cached neural views · 2 B', self.texts())
        data.delete_all_graphs(self.root)
        page._on_revealed()
        self.assertIs(self.shown[-1][0], page, 'Back updates the revealed page; it opens no other')
        self.assertNotIn('On My Phone 2 cached neural views · 2 B', self.texts())
        self.assertIn('On My Phone Nothing saved', self.texts())

    def test_unlocked_session_connections_claim_older_history_on_open(self):
        import base64
        import json as jsonlib
        from types import SimpleNamespace
        from mobile.settings import saved_data
        sealed = self.app.private_root / 'ReaderPositions' / ('a' * 64 + '.zip')
        sealed.parent.mkdir(parents=True)
        sealed.write_bytes(b'pkg:' + jsonlib.dumps(dict(authority='id-1')).encode())

        class Client:
            package_records = [dict(remotes=['Vault'], saved=False, document_cache_id='pkg',
                                    identities={'Vault': 'id-1'})]

            def connection_identity(self, remote):
                return 'id-1' if remote == 'Vault' else None

            def request(self, name, *, id, data):
                raw = base64.b64decode(data)
                if name != 'document_lists_open' or not raw.startswith(id.encode() + b':'):
                    raise ValueError('Wrong key')
                return base64.b64encode(raw[len(id) + 1:]).decode()
        snapshot = SimpleNamespace(private_root=self.app.private_root, jobs={}, remote_names=(),
                                   crypt_locations=(('Vault', 'Vault'),))
        self.app.native_host.state.destination = 'settings'
        with patch.object(self.app, 'cloud_client', Client(), create=True), \
                patch.object(self.app, 'folder_controller', lambda: SimpleNamespace(discovery_snapshot=lambda: snapshot),
                             create=True), \
                patch('mobile.workspaces.folder_choices.hub_entries', return_value=[('Vault', (), [('LocalCrypt', ('crypt', 'Vault'))])]), \
                patch.dict(self.app.native_host.state.routes, {'settings': ['saved-data']}):
            async def open_and_wait():
                saved_data.show(self.app)
                while getattr(self.app, '_saved_data_claiming', False):
                    await asyncio.sleep(.01)
            self.app.loop.run_until_complete(open_and_wait())
            self.assertIn('Vault 1 reading position', self.texts(), 'The list refreshes once claimed')

    def test_reset_no_longer_duplicates_reader_history(self):
        from mobile.settings.categories import SettingsCategories
        reset = SettingsCategories(self.app).reset()
        texts = [getattr(widget, 'text', '') for widget in walk(reset)]
        self.assertNotIn('Reader history', texts)

    def test_older_history_is_sorted_at_launch_and_only_locked_leftovers_are_offered(self):
        from mobile.settings import saved_data
        positions = self.app.private_root / 'ReaderPositions'
        (positions / 'Local' / ('e' * 64)).mkdir(parents=True)
        (positions / 'Local' / ('e' * 64) / ('f' * 64 + '.json')).write_text('{}')
        (positions / ('d' * 64 + '.zip')).write_bytes(b'old')
        data.run_migration(cache_directory=self.app.private_root / 'Cache', root=self.root,
                           history_root=self.app.private_root)
        saved_data.show(self.app)
        self.assertNotIn('Delete unsorted data…', self.texts(), 'Earlier-version data is legacy')
        self.app.show_legacy_session = True
        saved_data.show(self.app)
        texts = self.texts()
        self.assertNotIn('Show older saved data', texts, 'No switch: older data is migrated')
        self.assertIn('On My Phone', texts)
        self.assertIn('On My Phone 2 cached neural views, 1 reading position · 2 B', texts,
                      'Plain older history moved to On My Phone')
        self.assertIn('Delete unsorted data…', texts, 'Encrypted history of locked connections stays deletable')
        self.press('Delete unsorted data…')
        self.assertFalse((positions / ('d' * 64 + '.zip')).exists())
        self.assertTrue((positions / 'Local' / ('e' * 64) / ('f' * 64 + '.json')).exists())
        self.assertNotIn('Delete unsorted data…', self.texts())

    def test_folder_listings_are_counted_and_deleted_per_location(self):
        import sqlite3
        from mobile.files.location_stores import FolderListings
        from mobile.settings import saved_data
        copies = '/var/Collection'
        self.assertEqual(FolderListings.place('/var/Collection/Server-Lib-Calibre/Books', {copies}),
                         (data.LOCAL, 'Server-Lib-Calibre'))
        self.assertEqual(FolderListings.place('phone:/var/Documents', {copies}), (data.LOCAL, data.DEVICE_LABEL))
        database = self.app.private_root / 'Cache' / 'device-filenames.sqlite3'
        database.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(database) as connection:
            connection.execute('CREATE TABLE folders (path TEXT PRIMARY KEY, stamp TEXT NOT NULL, rows TEXT NOT NULL)')
            connection.executemany('INSERT INTO folders VALUES (?, ?, ?)',
                                   [('phone:/var/Documents', 's', '[]'), ('/var/Documents/Notes', 's', '[1]'),
                                    ('/var/Collection/Server-Lib-Calibre', 's', '[2]')])
        connection.close()
        # Without a known collection path, the reserved folder name still places a copy.
        self.assertEqual(FolderListings.place('/private/var/x/Documents/Rclone Copies/Server-Lib-ComicRack/Mangas'),
                         (data.LOCAL, 'Server-Lib-ComicRack'))
        self.assertEqual(FolderListings.place('/var/x/Documents/PersonalVault/Rclone Copies/Notes'),
                         (data.LOCAL, data.DEVICE_LABEL), 'A library folder of that name is not a copy')
        with patch.object(FolderListings, '_copies', return_value={copies}):
            saved_data.show(self.app)
            texts = self.texts()
            # Sizes are each location's share of the database file, by listings.
            self.assertTrue(any(text.startswith('On My Phone 2 cached neural views, 2 cached folder listings · ') for text in texts))
            self.assertTrue(any(text.startswith('Server-Lib-Calibre 1 cached folder listing · ') for text in texts))
            self.press('Server-Lib-Calibre')
            self.assertIn('Folder listing cache · 1', self.texts())
            self.press('Delete…')
        with sqlite3.connect(database) as connection:
            left = [row[0] for row in connection.execute('SELECT path FROM folders ORDER BY path')]
        connection.close()
        self.assertEqual(left, ['/var/Documents/Notes', 'phone:/var/Documents'], 'Only that copy is forgotten')

    def test_delete_everything_clears_neural_views_and_reading_history(self):
        from mobile.settings import saved_data
        saved_data.show(self.app)
        with patch('services.documents.history_controls.clear_saved_positions') as positions, \
                patch('services.documents.history_controls.clear_recent_files') as recent:
            self.press('Delete all cache and history…')
        self.assertEqual(data.entries(self.root), [])
        positions.assert_called_once_with(self.app.private_root, mobile=True)
        recent.assert_called_once_with(self.app.private_root, mobile=True)


if __name__ == '__main__':
    unittest.main()
