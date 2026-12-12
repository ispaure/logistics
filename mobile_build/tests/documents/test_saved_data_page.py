"""Mobile Saved data & caches lists graphs per location and deletes them."""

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
        data.Location(data.LOCAL, self.root / data.LOCAL / ('a' * 64), 'Phone/Notes').write('graph.z', b'1')
        data.Location(data.LOCAL, self.root / data.LOCAL / ('c' * 64), 'Phone/Work').write('graph.z', b'2')
        self.shown = []
        original = self.app.show_view

        def capture(view, **kwargs):
            if kwargs.get('route') in ('saved-data', 'saved-data-location'):
                self.shown.append((view, kwargs))
                return None
            return original(view, **kwargs)
        self.enterContext(patch.object(self.app, 'show_view', side_effect=capture))

    def texts(self):
        return [getattr(widget, 'text', '') for widget in walk(self.shown[-1][0])]

    def press(self, title, *, confirm=True, index=0):
        buttons = [widget for widget in walk(self.shown[-1][0])
                   if isinstance(getattr(widget, 'text', None), str) and widget.text == title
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
        opener = next(widget for widget in walk(reset) if getattr(widget, 'text', '') == 'Saved data & caches')
        self.assertTrue(opener._settings_opens_page)
        opener.on_press()
        self.assertEqual(self.shown[-1][1]['destination'], 'settings')
        texts = self.texts()
        self.assertIn('Phone/Notes', texts)
        self.assertIn('Phone/Work', texts)
        self.assertIn('On this device', texts)
        self.assertIn('Reading history for every location', texts, 'Reader history moved here from Reset')
        self.press('Delete…', index=0)
        self.assertEqual(self.shown[-1][1]['route'], 'saved-data-location')
        switches = [widget for widget in walk(self.shown[-1][0]) if type(widget).__name__ == 'Switch']
        self.assertEqual([switch.text for switch in switches], ['Saved graph'])
        self.press('Delete…', confirm=False)
        self.assertEqual(len(data.entries(self.root)), 2, 'Declining keeps the graph')
        self.press('Delete…')
        self.assertEqual([entry.label for entry in data.entries(self.root)], ['Phone/Work'])
        self.assertIn('Saved data deleted.', self.texts())
        self.press('Delete all graphs…')
        self.assertEqual(data.entries(self.root), [])
        self.assertIn('No saved data.', self.texts())

    def test_reset_no_longer_duplicates_reader_history(self):
        from mobile.settings.categories import SettingsCategories
        reset = SettingsCategories(self.app).reset()
        texts = [getattr(widget, 'text', '') for widget in walk(reset)]
        self.assertNotIn('Reader history', texts)

    def test_older_history_appears_only_with_the_switch(self):
        from mobile.settings import saved_data
        positions = self.app.private_root / 'ReaderPositions'
        positions.mkdir(exist_ok=True)
        (positions / ('d' * 64 + '.zip')).write_bytes(b'old')
        saved_data.show(self.app)
        self.assertNotIn('Delete older saved data…', self.texts())
        switch = next(widget for widget in walk(self.shown[-1][0])
                      if type(widget).__name__ == 'Switch' and widget.text == 'Show older saved data')
        switch.value = True
        self.assertIn('Delete older saved data…', self.texts())
        self.press('Delete older saved data…')
        self.assertFalse((positions / ('d' * 64 + '.zip')).exists())

    def test_delete_everything_clears_graphs_and_reading_history(self):
        from mobile.settings import saved_data
        saved_data.show(self.app)
        with patch('services.documents.history_controls.clear_saved_positions') as positions, \
                patch('services.documents.history_controls.clear_recent_files') as recent:
            self.press('Delete all saved data…')
        self.assertEqual(data.entries(self.root), [])
        positions.assert_called_once_with(self.app.private_root, mobile=True)
        recent.assert_called_once_with(self.app.private_root, mobile=True)


if __name__ == '__main__':
    unittest.main()
