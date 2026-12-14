"""Declared document controls become native bar buttons and one ⋯ menu."""

import asyncio
import unittest

from commonUtils.testing.stages import TestStage
from mobile.documents.chrome import DocumentChrome, RAIL_TRAILING, trailing_capacity
from services.editor_controls import Control

TEST_STAGE = TestStage.REGRESSION


class FakeButton:
    def __init__(self, icon, label, on_press=None):
        self.icon, self.label, self.on_press, self.enabled = icon, label, on_press, True


class FakeMenu:
    made = []

    def __init__(self, button, app, actions, fallback, *, groups=None):
        self.groups = groups or [actions]
        self.button, self.actions, self.disposed = button, [a for g in self.groups for a in g], False
        FakeMenu.made.append(self)

    def dispose(self):
        self.disposed = True


class View:
    pass


def controls(*, dirty, calls):
    record = lambda name: (lambda: calls.append(name))
    return [Control('close', 'Close document', run=record('close'), icon='close', in_menu=True),
            Control('pages', 'Pages Overview', run=record('pages'), icon='contents', group='document-tools'),
            Control('save', 'Save', run=record('save'), icon='save', primary=True, menu_only=not dirty, in_menu=True),
            Control('export', 'Export…', run=record('export'), menu_only=True)]


class DocumentChromeTests(unittest.TestCase):
    def setUp(self):
        FakeMenu.made.clear()

    def chrome(self, view, calls, *, dirty=False):
        return DocumentChrome(view, object(), controls(dirty=dirty, calls=calls), icon_button=FakeButton,
                              menu=FakeMenu, more_label='Notebook actions')

    def test_close_leads_save_appears_when_dirty_and_more_ends_the_bar(self):
        view, calls = View(), []
        chrome = self.chrome(view, calls)
        self.assertEqual(view._reader_close_button.label, 'Close document')
        self.assertEqual([b.label for b in view._native_reader_buttons()], ['Pages Overview', 'Notebook actions'])
        self.assertEqual(view._native_reader_buttons()[0]._toolbar_group, 'document-tools')
        self.assertEqual([label for label, _ in FakeMenu.made[-1].actions],
                         ['Close document', 'Save', 'Export…'])
        pages = view._native_reader_buttons()[0]
        self.assertTrue(chrome.update(controls(dirty=True, calls=calls)))
        buttons = view._native_reader_buttons()
        self.assertEqual([b.label for b in buttons], ['Save', 'Pages Overview', 'Notebook actions'])
        # Buttons are retained per id, and an unchanged menu is not rebuilt.
        self.assertIs(buttons[1], pages)
        self.assertEqual(len(FakeMenu.made), 1)
        self.assertFalse(chrome.update(controls(dirty=True, calls=calls)))
        asyncio.run(buttons[0].on_press(buttons[0]))
        self.assertEqual(calls, ['save'])
        chrome.dispose()
        self.assertTrue(FakeMenu.made[-1].disposed)

    def test_measured_room_moves_buttons_to_more_without_duplicates(self):
        view, calls = View(), []
        record = lambda name: (lambda: calls.append(name))
        declared = [Control('pages', 'Pages', run=record('pages'), icon='contents', group='page'),
                    Control('layers', 'Layers', run=record('layers'), group='page'),
                    Control('export', 'Export', run=record('export'), group='file'),
                    Control('delete', 'Delete…', run=record('delete'), group='remove', menu_only=True)]
        DocumentChrome(view, object(), declared, icon_button=FakeButton, menu=FakeMenu, more_label='More')
        self.assertEqual([b.label for b in view._native_reader_buttons()], ['Pages', 'Layers', 'Export', 'More'])
        self.assertEqual([[label for label, _ in g] for g in FakeMenu.made[-1].groups], [['Delete…']])
        view._native_reader_capacity = 1
        self.assertEqual([b.label for b in view._native_reader_buttons()], ['Pages', 'More'])
        # ⋯ lists only what the bar left out, divided where the group changes.
        self.assertEqual([[label for label, _ in g] for g in FakeMenu.made[-1].groups],
                         [['Layers'], ['Export'], ['Delete…']])
        self.assertEqual(view._native_reader_buttons()[-1]._toolbar_group, 'page')
        view._native_reader_capacity = RAIL_TRAILING
        self.assertEqual([b.label for b in view._native_reader_buttons()], ['Pages', 'Layers', 'Export', 'More'])

    def test_capacity_keeps_the_file_name_readable_on_an_upright_phone(self):
        self.assertEqual(trailing_capacity(390), 1)
        self.assertEqual(trailing_capacity(390, save=True), 0)
        self.assertEqual(trailing_capacity(844), 3)
        self.assertEqual(trailing_capacity(320), 0)
        self.assertEqual(trailing_capacity(390, rail=True), RAIL_TRAILING)

    def test_async_actions_are_awaited_by_the_handler(self):
        ran = []

        async def act():
            ran.append(True)

        view = View()
        DocumentChrome(view, object(), [Control('pages', 'Pages', run=act)], icon_button=FakeButton, menu=FakeMenu)
        asyncio.run(view._native_reader_buttons()[0].on_press(None))
        self.assertEqual(ran, [True])
        # Without menu entries there is no ⋯ button.
        self.assertEqual(len(view._native_reader_buttons()), 1)
        self.assertFalse(hasattr(view, '_reader_close_button'))


if __name__ == '__main__':
    unittest.main()
