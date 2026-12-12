"""Notes Library start view: recent libraries and relative times."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from features.notes_library.ui import landing
from commonUtils.testing.stages import TestStage
TEST_STAGE = TestStage.REGRESSION


def row(root, note, updated, kind='local'):
    return dict(id=f'{root}/{note}', title=note, updated=updated,
                source=dict(type=kind, path=str(Path(root) / note)), opener=dict(editor='notes', root=str(root)))


class RecentLibrariesTest(unittest.TestCase):
    def libraries(self, rows):
        store = SimpleNamespace(entries=lambda *args, **kwargs: rows)
        with mock.patch('desktop.document_catalog.catalog', return_value=store), \
                mock.patch('desktop.document_catalog.unlocked_ciphers', return_value=[]):
            return landing.recent_libraries()

    def test_one_newest_entry_per_library_and_missing_folders_skipped(self):
        with tempfile.TemporaryDirectory() as folder:
            first, second = Path(folder, 'Research'), Path(folder, 'Journal')
            first.mkdir(); second.mkdir()
            rows = [row(first, 'b.md', 3), row(second, 'today.md', 2), row(first, 'a.md', 1),
                    row(Path(folder, 'Gone'), 'x.md', 1),
                    dict(row(first, 'plain.md', 4), opener=dict(editor='text'))]
            result = self.libraries(rows)
        self.assertEqual([(item['opener']['root'], item['title']) for item in result],
                         [(str(first), 'b.md'), (str(second), 'today.md')])

    def test_list_is_capped(self):
        with tempfile.TemporaryDirectory() as folder:
            roots = [Path(folder, str(index)) for index in range(8)]
            for root in roots:
                root.mkdir()
            self.assertEqual(len(self.libraries([row(root, 'n.md', 1) for root in roots])), landing.RECENT_LIMIT)

    def test_unreadable_catalog_shows_no_recents(self):
        with mock.patch('desktop.document_catalog.catalog', side_effect=PermissionError):
            self.assertEqual(landing.recent_libraries(), [])

    def test_relative_time(self):
        now = 1_000_000_000
        self.assertEqual(landing.relative_time((now - 30) * 10**9, now), 'Just now')
        self.assertEqual(landing.relative_time((now - 120) * 10**9, now), '2 minutes ago')
        self.assertEqual(landing.relative_time((now - 3600) * 10**9, now), '1 hour ago')
        self.assertEqual(landing.relative_time((now - 86400 * 3) * 10**9, now), '3 days ago')


if __name__ == '__main__':
    unittest.main()
