"""Documents → Libraries shows cached libraries first, then what discovery finds."""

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
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import toga
from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.testing.settings import WAIT_TIMEOUT
from services import location_data as data
from services.location_cache.known_libraries import plain
from services.location_cache.sealing import Keeping, SEALED
from mobile.libraries import library_cache
from mobile.libraries.notes_discovery import populate
from mobile_build.tests.support.app import create_app


class Reversing:
    def transform(self, value, decode=False):
        return value[::-1]


def button_texts(widget):
    if isinstance(widget, toga.Button):
        yield widget.text
    for child in widget.children:
        yield from button_texts(child)


class LibraryCacheTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app(self)
        self.container = toga.Box()
        self.enterContext(patch.object(self.app, 'cloud_client', SimpleNamespace(generation=1), create=True))
        self.enterContext(patch.object(self.app, 'existing_crypt_locations', return_value={}))
        self.enterContext(patch.object(self.app, 'linked_crypt_locations', return_value={}))
        root = self.app.private_root / 'Phone'
        (root / 'Found' / '.noteslibrary').mkdir(parents=True)
        self.provider = LocalFiles(root)
        self.enterContext(patch.object(self.app, 'ordinary_file_roots', return_value={'Shared files': self.provider}))
        index = library_cache.index(self.app)
        index.replace(data.LOCAL, data.DEVICE_LABEL, 'notes',
                      [dict(source='Shared files', folder='Remembered', name='Remembered')], plain())
        # A session-only connection's libraries, sealed while it was unlocked.
        index.replace(data.LOCALCRYPT, 'Vault', 'notes',
                      [dict(source='Vault - Encrypted Copy', folder='Secret', name='Secret')],
                      Keeping(SEALED, Reversing()))

    def test_cached_libraries_show_at_once_and_discovery_replaces_them(self):
        app, started, release = self.app, Event(), Event()
        list_folder = self.provider.list

        def slow_list(*args, **kwargs):
            started.set()
            release.wait(WAIT_TIMEOUT)
            return list_folder(*args, **kwargs)

        async def exercise():
            populate(app, self.container, refresh=False, row_font=15)
            heading, rows, status, create = self.container.children
            self.assertIn('Remembered', list(button_texts(rows)))
            # A locked session-only connection never shows its libraries.
            self.assertNotIn('Secret', list(button_texts(rows)))
            self.assertIn('New Notes Library', create.text)
            self.assertTrue(await asyncio.to_thread(started.wait, WAIT_TIMEOUT))
            release.set()
            await asyncio.wait_for(app._notes_discovery_task, WAIT_TIMEOUT)
            self.assertEqual(list(button_texts(rows)), ['Found'])
            # The heading, status line and button never moved.
            self.assertEqual(list(self.container.children), [heading, rows, status, create])

        with patch.object(self.provider, 'list', side_effect=slow_list):
            app.loop.run_until_complete(exercise())
        kept = library_cache.index(app).read(data.LOCAL, data.DEVICE_LABEL, plain())
        self.assertEqual([entry['folder'] for entry in kept], ['Found'])
        sealed = library_cache.index(app).read(data.LOCALCRYPT, 'Vault', Keeping(SEALED, Reversing()))
        self.assertEqual([entry['folder'] for entry in sealed], ['Secret'])

    def test_unlocked_session_only_connection_shows_its_cached_libraries(self):
        app = self.app
        with (patch.object(library_cache, 'keeping',
                           side_effect=lambda app, kind, label: plain() if kind == data.LOCAL
                           else Keeping(SEALED, Reversing())),
              patch.object(app, 'location_visible', return_value=True),
              patch.object(app, 'feature_enabled', return_value=True)):
            places = library_cache.snapshot(app)
            names = [entry['name'] for entry in library_cache.read(app, 'notes', places)]
        self.assertEqual(names, ['Remembered', 'Secret'])

    def test_places_follow_saved_data_locations(self):
        app = self.app
        self.assertEqual(library_cache.place(app, 'Shared files', 'Notes'), (data.LOCAL, data.DEVICE_LABEL))
        self.assertEqual(library_cache.place(app, 'Local', 'Copy/Comics'), (data.LOCAL, 'Copy'))
        self.assertEqual(library_cache.place(app, 'Vault · Copy - Encrypted Copy', 'x'), (data.LOCALCRYPT, 'Vault'))
        self.assertEqual(library_cache.place(app, 'Linked - Encrypted Copy', 'x', remote='Vault'),
                         (data.LOCALCRYPT, 'Vault'))


if __name__ == '__main__':
    unittest.main()
