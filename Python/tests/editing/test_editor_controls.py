"""One set of placement rules for editor controls on touch and desktop hosts."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import unittest

from commonUtils.testing.stages import TestStage
from services.editor_controls import Control, Kind, place

TEST_STAGE = TestStage.REGRESSION


def ids(controls):
    return [control.id for control in controls]


def editor(*, dirty=False):
    run = lambda: None
    return [
        Control('close', 'Close', run=run),
        Control('save', 'Save', run=run, primary=True, menu_only=not dirty, in_menu=True),
        Control('mode', 'Edit', run=run),
        Control('find', 'Find', run=run),
        Control('share', 'Share…', run=run),
        Control('export', 'Export…', run=run),
        Control('delete', 'Delete…', run=run, menu_only=True),
        Control('undo', 'Undo', Kind.HISTORY, run=run),
        Control('bold', 'Bold', Kind.TOOL, run=run),
        Control('zoom-in', 'Zoom in', Kind.VIEW, run=run),
        Control('back', 'Back', Kind.NAVIGATION, run=run),
        Control('hidden', 'Hidden', run=run, visible=False),
    ]


class TouchPlacementTests(unittest.TestCase):
    def test_document_actions_become_native_bubbles_and_the_rest_go_to_the_menu(self):
        placed = place(editor(dirty=True), touch=True)
        self.assertEqual(ids(placed.leading), ['close'])
        # Save leads (iOS pins it as the checkmark); at most three others follow.
        self.assertEqual(ids(placed.trailing), ['save', 'mode', 'find', 'share'])
        self.assertEqual(ids(placed.overflow), ['save', 'export', 'delete'])

    def test_save_without_changes_stays_in_the_menu_only(self):
        placed = place(editor(), touch=True)
        self.assertEqual(ids(placed.trailing), ['mode', 'find', 'share'])
        self.assertIn('save', ids(placed.overflow))

    def test_history_stays_with_the_tools_and_typing_moves_them_above_the_keyboard(self):
        placed = place(editor(), touch=True)
        self.assertEqual(ids(placed.tools), ['undo', 'bold'])
        self.assertEqual(placed.tools_at, 'top')
        self.assertEqual(place(editor(), touch=True, typing=True).tools_at, 'bottom')
        self.assertEqual(ids(placed.view), ['zoom-in'])
        self.assertEqual(ids(placed.navigation), ['back'])

    def test_hidden_controls_are_nowhere_and_ids_are_unique(self):
        placed = place(editor(), touch=True)
        everywhere = {*ids(placed.leading), *ids(placed.trailing), *ids(placed.overflow), *ids(placed.tools),
                      *ids(placed.view), *ids(placed.navigation)}
        self.assertNotIn('hidden', everywhere)
        with self.assertRaises(ValueError):
            place([Control('a', 'A'), Control('a', 'B')], touch=True)


class DesktopPlacementTests(unittest.TestCase):
    def test_save_shows_once_on_screen_and_everything_else_is_in_the_menus(self):
        placed = place(editor(dirty=True), touch=False)
        self.assertEqual(placed.leading, ())
        self.assertEqual(ids(placed.trailing), ['save'])
        self.assertEqual(ids(placed.overflow), ['close', 'mode', 'find', 'share', 'export', 'delete'])
        # Desktop tools always sit in the top row, whatever the input.
        self.assertEqual(place(editor(), touch=False, typing=True).tools_at, 'top')

    def test_controls_become_menu_commands(self):
        from services.documents.ui.commands import commands_from

        commands = {command.id: command for command in commands_from(editor(dirty=True))}
        self.assertNotIn('hidden', commands)
        self.assertEqual(commands['save'].menu, 'File')
        self.assertEqual(commands['undo'].menu, 'Edit')
        self.assertEqual(commands['zoom-in'].menu, 'View')
        self.assertEqual(commands['bold'].menu, 'Insert')
        self.assertTrue(commands['save'].enabled())
        disabled = commands_from([Control('x', 'X', run=lambda: None, enabled=False, menu='Edit')])[0]
        self.assertEqual(disabled.menu, 'Edit')
        self.assertFalse(disabled.enabled())


if __name__ == '__main__':
    unittest.main()
