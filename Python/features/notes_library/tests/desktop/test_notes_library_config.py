"""Notes Library configuration names stored on devices stay unchanged."""

from pathlib import Path
from types import SimpleNamespace
import unittest

from commonUtils.testing.stages import TestStage
from features.notes_library.config import app_settings, library_folder

TEST_STAGE = TestStage.REGRESSION


class StoredNamesTests(unittest.TestCase):
    def test_library_folder_paths(self):
        library = SimpleNamespace(root='Journal')
        self.assertEqual(library_folder.LIBRARY_MARKER, '.noteslibrary')
        self.assertEqual(library_folder.settings_path(library), 'Journal/.noteslibrary/settings.json')
        self.assertEqual(library_folder.playlists_folder('Journal'), 'Journal/.noteslibrary/playlists')
        self.assertEqual(library_folder.marker_path(''), '.noteslibrary')
        self.assertEqual(library_folder.settings_path(SimpleNamespace(root=None)), '.noteslibrary/settings.json')

    def test_app_setting_keys_and_desktop_pens_file(self):
        self.assertEqual((app_settings.SEARCH_OPENING, app_settings.PEN_POINTS, app_settings.BOARD_PENS),
                         ('notes_search_open', 'canvas_pen_points', 'board_brush_presets'))
        preferences = Path('/home/someone/.config/Logistics/preferences.ini')
        self.assertEqual(app_settings.board_pens_path(preferences),
                         Path('/home/someone/.config/Logistics/Notes Library/board-pens.json'))


if __name__ == '__main__':
    unittest.main()
