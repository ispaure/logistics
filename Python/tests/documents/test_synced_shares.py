"""Desktop synced shares: a file belongs to its share however its folder was opened."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.testing.stages import TestStage
from services import location_data as data
from services.documents.progress import ProgressStatus, open_progress
from services.documents.progress_identity import progress_source
from services.documents.synced_shares import SYNCED, absolute_identity

TEST_STAGE = TestStage.REGRESSION
# Windows ignores case, so a share identity is folded there; its separators stay '/'.
FOLDED = os.name == 'nt'


class SyncedShareTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name).resolve()
        self.synced = self.base / 'Synced'
        self.share = self.synced / 'Books'
        (self.share / 'Novels').mkdir(parents=True)
        self.book = self.share / 'Novels' / 'book.epub'
        self.book.write_bytes(b'synthetic book')
        (self.synced / 'loose.pdf').write_bytes(b'pdf')
        (self.synced / '.local-connections').mkdir()
        (self.synced / '.local-connections' / 'x.json').write_text('{}')
        self.history = self.base / 'history'
        self.root = self.base / data.FOLDER
        self.synced_root = self.enterContext(
            patch('services.documents.synced_shares.synced_root', return_value=self.synced))

    def identity(self, provider, path):
        return progress_source(provider, path)[0]

    def progress(self, provider, path):
        return open_progress(provider, path, self.history, kind='epub')

    def test_a_share_file_has_one_identity_through_the_share_or_the_file_browser(self):
        through_share = self.identity(LocalFiles(self.share), 'Novels/book.epub')
        through_browser = self.identity(LocalFiles(self.base), 'Synced/Books/Novels/book.epub')
        self.assertEqual(through_share, ('local', SYNCED, 'books/novels/book.epub' if FOLDED else 'Books/Novels/book.epub'))
        self.assertEqual(through_browser, through_share)
        self.assertEqual(self.identity(LocalFiles(self.synced), 'Books')[:2], ('local', SYNCED),
                         'A library can be a whole share')
        for outside in ('loose.pdf', '.local-connections/x.json'):
            self.assertEqual(self.identity(LocalFiles(self.synced), outside)[1], 'absolute', outside)
        self.synced_root.return_value = None
        self.assertEqual(self.identity(LocalFiles(self.share), 'Novels/book.epub')[1], 'absolute')

    def test_a_position_saved_under_the_full_path_is_found_and_kept_under_the_share(self):
        self.synced_root.return_value = None  # Saved before shares were named.
        self.assertIs(self.progress(LocalFiles(self.share), 'Novels/book.epub').save({'page': 4}),
                      ProgressStatus.SAVED)
        self.synced_root.return_value = self.synced
        reader = self.progress(LocalFiles(self.base), 'Synced/Books/Novels/book.epub')
        self.assertEqual(reader.identity[1], SYNCED)
        self.assertEqual(reader.load(), {'page': 4})
        self.assertIs(reader.save({'page': 5}), ProgressStatus.SAVED)
        self.assertEqual(self.progress(LocalFiles(self.share), 'Novels/book.epub').load(), {'page': 5})

    def test_launch_moves_positions_and_neural_views_to_their_share_once(self):
        self.synced_root.return_value = None
        self.progress(LocalFiles(self.share), 'Novels/book.epub').save({'page': 9})
        self.progress(LocalFiles(self.synced), 'loose.pdf').save({'page': 1})
        old = absolute_identity(self.share)
        data.Location(data.LOCAL, self.root / data.LOCAL / data.key_of(list(old)), str(self.share)).write(
            'graph.z', b'1')
        self.synced_root.return_value = self.synced
        moved = data.sort_synced_history(self.root, self.history, self.synced)
        self.assertEqual(moved, 2, 'One position and one graph')
        self.assertTrue((self.root / data.LOCAL / data.key_of(['local', SYNCED, 'books' if FOLDED else 'Books'])).is_dir())
        self.assertFalse((self.root / data.LOCAL / data.key_of(list(old))).exists())
        self.assertEqual(self.progress(LocalFiles(self.share), 'Novels/book.epub').load(), {'page': 9})
        self.assertEqual(self.progress(LocalFiles(self.synced), 'loose.pdf').load(), {'page': 1},
                         'A file outside any share keeps its key')
        places = {(item.kind, item.label): item for item in data.summary(self.root, self.history, mobile=False)}
        self.assertEqual(places[(data.LOCAL, 'Books')].positions, 1)
        self.assertEqual(data.sort_synced_history(self.root, self.history, self.synced), 0, 'Only once')

    def test_recent_and_favourite_rows_count_under_their_share(self):
        source = dict(type='local', path=str(self.book))
        self.assertEqual(data.row_location(source, self.history, mobile=False), (data.LOCAL, 'Books'))
        loose = dict(type='local', path=str(self.synced / 'loose.pdf'))
        self.assertEqual(data.row_location(loose, self.history, mobile=False), (data.LOCAL, data.DEVICE_LABEL))


if __name__ == '__main__':
    unittest.main()
