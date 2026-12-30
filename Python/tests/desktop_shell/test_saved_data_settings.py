"""Cache & history lists what Logistics keeps and deletes it per location."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION

import os
from pathlib import Path
import sqlite3
from unittest.mock import patch

from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt
from services import location_data as data


def disconnected_drive():
    """A folder on a drive that is not connected, where this system mounts drives."""
    if os.name == 'nt':
        letter = next(letter for letter in 'ZYXWVUTSRQPONMLKJIHG' if not os.path.exists(letter + ':\\'))
        return letter + ':\\Photos'
    # macOS mounts drives in /Volumes; Linux distributions use /media, /mnt or /run/media.
    folder = next(folder for folder in ('/Volumes', '/media', '/mnt', '/run/media') if os.path.isdir(folder))
    return folder + '/Photos'


class SavedDataSettingsTests(QtTestCase):
    def setUp(self):
        super().setUp()
        self.base = Path(self.enterContext(self.temporary_directory())).resolve()
        self.home = self.base / 'home'
        self.shares = self.base / 'Server' / 'Local'
        notes = self.home / 'Notes'
        comics = self.shares / 'Books' / 'Comics'
        for folder in (notes, comics, self.base / 'scratch' / 'other'):
            folder.mkdir(parents=True)
        self.enterContext(patch.object(Path, 'home', return_value=self.home))
        self.enterContext(patch('services.location_cache.file_index.synced_root', return_value=self.shares))
        self.root = self.base / data.FOLDER
        data.Location(data.LOCAL, self.root / data.LOCAL / ('a' * 64), str(notes)).write('graph.z', b'1' * 2048)
        data.Location(data.LOCAL, self.root / data.LOCAL / ('f' * 64), str(comics)).write('graph.z', b'2')
        crypt = self.root / data.LOCALCRYPT / ('b' * 64)
        cipher = type('Cipher', (), dict(transform=lambda self, value, decode=False: value))()
        data.Location(data.LOCALCRYPT, crypt / ('c' * 64), 'Vault', cipher=cipher, connection=crypt).write('graph.z', b'x')
        self.gone = self.base / 'scratch' / 'tmp-gone'
        self.drive = disconnected_drive()
        self.roots = ['/', str(self.home), str(notes), str(comics), self.drive, str(self.gone)]
        self.database = self.base / 'index.sqlite3'
        connection = sqlite3.connect(self.database)
        try:
            with connection:
                connection.execute('CREATE TABLE roots (root TEXT, recursive INTEGER, completed INTEGER, '
                                   'building INTEGER)')
                connection.executemany('INSERT INTO roots VALUES (?, 1, 1, NULL)', [(root,) for root in self.roots])
        finally:
            connection.close()
        self.history = self.base / 'history'
        self.history.mkdir()
        from desktop.settings.saved_data import SavedDataPanel
        self.panel = SavedDataPanel(root=self.root, database=self.database, history_root=self.history)
        self.addCleanup(self.panel.deleteLater)
        # A count still reading the index would keep it open on Windows.
        self.addCleanup(self.panel.wait_for_counts)
        self.answer = self.enterContext(patch.object(qt.QMessageBox, 'question',
                                                     return_value=qt.QMessageBox.StandardButton.Yes))

    def rows(self):
        self.panel.wait_for_counts()
        tree = self.panel.locations
        return [(tree.topLevelItem(i).text(0), [tree.topLevelItem(i).child(j).text(0)
                                                for j in range(tree.topLevelItem(i).childCount())])
                for i in range(tree.topLevelItemCount())]

    def detail(self):
        tree = self.panel.detail
        return {tree.topLevelItem(i).text(0): [tree.topLevelItem(i).child(j).text(0)
                                               for j in range(tree.topLevelItem(i).childCount())]
                for i in range(tree.topLevelItemCount())}

    def tick(self, labels, group=None):
        """Tick only these rows (top-level titles or child names) in the detail list."""
        tree = self.panel.detail
        for i in range(tree.topLevelItemCount()):
            row = tree.topLevelItem(i)
            if row.childCount():
                for j in range(row.childCount()):
                    child = row.child(j)
                    wanted = child.text(0) in labels or f'{row.text(0)}/{child.text(0)}' in labels
                    if group is not None and row.text(0) != group:
                        wanted = False
                    child.setCheckState(0, qt.Qt.CheckState.Checked if wanted else qt.Qt.CheckState.Unchecked)
            else:
                row.setCheckState(0, qt.Qt.CheckState.Checked if row.text(0) in labels else qt.Qt.CheckState.Unchecked)

    def indexed(self):
        connection = sqlite3.connect(self.database)
        try:
            return sorted(row[0] for row in connection.execute('SELECT root FROM roots'))
        finally:
            connection.close()

    def test_locations_are_grouped_like_mobile_and_named_in_plain_words(self):
        # One row per location, not one per folder: shares and connections
        # each hold their own neural views and indexed folders.
        self.assertEqual(self.rows(), [('On this computer', ['This computer', 'Books']), ('LocalCrypt', ['Vault'])])
        self.assertEqual(self.panel.detail_title.text(), 'This computer', 'The first location is shown')
        # Folders are listed by name: '/Volumes/Photos' comes before 'Notes', 'Z:\\Photos' after it.
        self.assertEqual(self.detail(), {'Neural view cache': ['Notes'],
                                         'File index': sorted([self.drive, 'Notes'], key=str.casefold),
                                         'Kept file index': []})
        self.panel.select_place('Books')
        self.assertEqual(self.detail(), {'Neural view cache': ['Comics'], 'File index': ['Comics']})
        self.assertTrue(self.panel.delete_all_index.isEnabled())

    def test_refresh_keeps_only_the_same_folder_in_the_same_place(self):
        self.rows()
        self.tick({'Notes'}, group='File index')
        self.panel._lists_changed()
        self.assertFalse(self.panel.delete_button.isEnabled())
        self.panel.delete_checked()
        self.answer.assert_not_called()
        self.panel.refresh()
        self.rows()
        self.assertEqual(self.panel._chosen()[2], [str(self.home / 'Notes')])
        self.assertTrue(self.panel.review.isHidden())
        self.panel.refresh()
        tree = self.panel.locations
        tree.setCurrentItem(tree.topLevelItem(0).child(1))
        self.rows()
        self.assertEqual(self.panel.detail_title.text(), 'Books')
        self.assertIsNone(self.panel._chosen())
        self.assertTrue(self.panel.review.isHidden())

    def test_recount_clears_changed_and_same_size_lists_with_an_explanation(self):
        from services.location_cache.sealing import record_lists
        folder = self.history / 'DocumentCatalog'
        folder.mkdir()
        path = folder / ('d' * 64 + '.zip')
        path.write_bytes(b'sealed')
        for names in (['a'], ['a', 'b'], ['a', 'c']):
            record_lists(path, dict(recent=[], favourites=[
                dict(source=dict(type='crypt', remote='Vault', path=name)) for name in names]), self.history)
            self.panel.refresh()
            self.rows()
            if len(names) > 1:
                self.assertIsNone(self.panel._chosen())
                self.assertIn('Review', self.panel.review.text())
                self.assertFalse(self.panel.review.isHidden())
                self.panel.refresh()
                self.rows()
                self.assertFalse(self.panel.review.isHidden())
                self.assertFalse(self.panel.delete_button.isEnabled())
            else:
                self.panel.select_place('Vault')
            self.tick({'Favourites'})
            self.assertTrue(self.panel.review.isHidden())
            self.assertTrue(self.panel.delete_button.isEnabled())

    def test_folders_that_no_longer_exist_are_hidden_and_pruned_at_launch(self):
        names = [name for names in self.detail().values() for name in names]
        self.assertNotIn('scratch/tmp-gone', ' '.join(names))
        from services.location_cache import LocationCache
        LocationCache(self.root, self.history, mobile=False, database=self.database).migrate()
        self.assertNotIn(str(self.gone), self.indexed())
        # A drive that is only disconnected keeps its index, and so do the
        # disk and home folders that held the deleted folder.
        for kept in ('/', str(self.home), self.drive):
            self.assertIn(kept, self.indexed())

    def test_ticking_the_whole_file_index_keeps_the_disk_and_home_indexes(self):
        self.panel.select_place('This computer')
        tree = self.panel.detail
        group = next(tree.topLevelItem(i) for i in range(tree.topLevelItemCount())
                     if tree.topLevelItem(i).text(0) == 'File index')
        kept = next(tree.topLevelItem(i) for i in range(tree.topLevelItemCount())
                    if tree.topLevelItem(i).text(0) == 'Kept file index')
        self.assertEqual(kept.text(1), 'Entire disk, Home folder')
        self.assertFalse(kept.flags() & qt.Qt.ItemFlag.ItemIsUserCheckable)
        group.setCheckState(0, qt.Qt.CheckState.Checked)
        self.panel.delete_checked()
        self.assertIn('file index of 2 folders', self.answer.call_args.args[2])
        self.panel.wait_for_counts()
        roots = self.indexed()
        for gone in (self.drive, str(self.home / 'Notes')):
            self.assertNotIn(gone, roots)
        for still in ('/', str(self.home)):
            self.assertIn(still, roots, 'Only Delete entire file index removes these')
        from services.location_cache.file_index import FileIndex
        from services.location_cache import LocationCache
        cache = LocationCache(self.root, self.history, mobile=False, database=self.database)
        cache.store(FileIndex.key).delete_folders(cache, ['/', str(self.home)])
        self.assertIn('/', self.indexed())

    def test_a_link_to_a_drive_that_is_away_keeps_its_index(self):
        from services.location_cache.file_index import dead
        link = self.home / 'Projects'
        link.symlink_to(self.base / 'drive-away' / 'Projects')
        self.assertFalse(dead(str(link)))
        self.assertFalse(dead(str(link / 'Deeper')))
        self.assertFalse(dead('/run/user/1000/gvfs/smb-share:server=nas/Media'))
        self.assertTrue(dead(str(self.gone)))

    def test_deleting_one_indexed_folder_keeps_the_folders_around_it(self):
        self.panel.select_place('This computer')
        self.tick({'Notes'}, group='File index')
        self.panel.delete_checked()
        self.panel.wait_for_counts()
        roots = self.indexed()
        self.assertNotIn(str(self.home / 'Notes'), roots)
        for kept in ('/', str(self.home)):
            self.assertIn(kept, roots, 'Forgetting one folder never clears the disk or home index')
        self.assertEqual(len(data.entries(self.root)), 3, 'The neural view cache is untouched')

    def test_deletes_one_saved_neural_view_and_a_whole_connection(self):
        self.panel.select_place('This computer')
        self.tick({'Notes'}, group='Neural view cache')
        self.panel.delete_checked()
        self.panel.wait_for_counts()
        self.assertEqual(sorted(entry.label for entry in data.entries(self.root)),
                         sorted([str(self.shares / 'Books' / 'Comics'), 'Vault']))
        self.assertIn(str(self.home / 'Notes'), self.indexed())
        self.panel.select_place('Vault')
        self.tick({'Neural view cache'})
        self.panel.delete_checked()
        self.panel.wait_for_counts()
        self.assertEqual([entry.kind for entry in data.entries(self.root)], [data.LOCAL])
        self.assertNotIn('LocalCrypt', [title for title, _ in self.rows()])

    def test_cancelling_keeps_everything(self):
        self.answer.return_value = qt.QMessageBox.StandardButton.No
        self.panel.select_place('Vault')
        self.tick({'Neural view cache'})
        self.panel.delete_checked()
        self.assertEqual(len(data.entries(self.root)), 3)

    def test_a_neural_view_from_an_earlier_version_is_named_plainly(self):
        folder = self.root / data.LOCAL / ('d' * 64)
        folder.mkdir(parents=True)
        (folder / 'graph.z').write_bytes(b'old')
        self.panel.refresh()
        self.rows()
        self.panel.select_place('This computer')
        self.assertIn('Library from an earlier version', self.detail()['Neural view cache'])

    def test_nothing_starts_ticked_so_one_click_cannot_clear_a_location(self):
        item = data.Saved(data.OTHER, 'Drive', None, 0, 0, 3, 1, 2, 4)
        from desktop.settings.saved_data import places
        place = places([item], [], shares=self.shares)[0]
        self.panel._show_place(place)
        tree = self.panel.detail
        states = {tree.topLevelItem(i).text(0): tree.topLevelItem(i).checkState(0)
                  for i in range(tree.topLevelItemCount())}
        self.assertEqual(set(states), {'Reading positions', 'Bookmarks', 'Recent files', 'Favourites'})
        self.assertEqual(set(states.values()), {qt.Qt.CheckState.Unchecked})
        self.assertFalse(self.panel.delete_button.isEnabled())

    def test_session_only_lists_belong_to_their_connection_and_older_ones_wait_for_unlock(self):
        from services.location_cache.sealing import record_lists
        (self.history / 'ReaderPositions').mkdir()
        (self.history / 'ReaderPositions' / ('d' * 64 + '.zip')).write_bytes(b'old')
        catalog = self.history / 'DocumentCatalog'
        catalog.mkdir()
        counted = catalog / ('e' * 64 + '.zip')
        counted.write_bytes(b'sealed')
        record_lists(counted, dict(recent=[], favourites=[
            dict(source=dict(type='crypt', remote='Vault', path='a.md')),
            dict(source=dict(type='crypt', remote='Vault', path='b.md'))]), self.history)
        older = catalog / ('9' * 64 + '.zip')
        older.write_bytes(b'sealed by an earlier version')
        self.panel.refresh()
        rows = self.rows()
        labels = [label for _, children in rows for label in children]
        self.assertNotIn('Session-only recent and favourites', labels, 'No separate session-only row')
        self.panel.select_place('Vault')
        self.assertIn('Favourites', self.detail())
        # Encrypted data from earlier versions is legacy: shown with Show Legacy.
        self.assertNotIn('From earlier versions', labels)
        from ui_toolkit.qt.workspace_visibility import workspace_visibility
        workspace_visibility().set_show_legacy(True)
        self.addCleanup(workspace_visibility().set_show_legacy, False)
        labels = [label for _, children in self.rows() for label in children]
        self.assertIn('From earlier versions', labels)
        self.panel.select_place('From earlier versions')
        self.tick({'From earlier versions'})
        self.panel.delete_checked()
        self.panel.wait_for_counts()
        self.assertFalse((self.history / 'ReaderPositions' / ('d' * 64 + '.zip')).exists())
        self.assertFalse(older.exists())
        self.assertTrue(counted.exists(), 'A counted list belongs to its connection, not earlier versions')
        self.panel.select_place('Vault')
        self.tick({'Favourites'})
        self.panel.delete_checked()
        self.panel.wait_for_counts()
        self.assertFalse(list(catalog.glob('*.zip')))
        self.assertFalse(list(catalog.glob('*.counts.json')))

    def test_reader_history_controls_live_on_this_page(self):
        from desktop.settings.reader_history import ReaderHistoryPanel
        self.assertIsInstance(self.panel.history, ReaderHistoryPanel)
        texts = [button.text() for button in self.panel.history.findChildren(qt.QPushButton)]
        self.assertIn('Clear all saved positions…', texts)
        self.assertIn('Clear all favourites…', texts)
        self.assertEqual(self.panel.history.migrate_button.text(), 'Migrate protected reader history…')
        self.assertTrue(self.panel.global_controls.isHidden())
        self.panel.all_locations.click()
        self.assertFalse(self.panel.global_controls.isHidden())
        self.assertGreater(self.panel.detail.minimumHeight(), self.panel.detail.fontMetrics().lineSpacing() * 3)

    def test_delete_everything_clears_neural_views_index_and_history(self):
        with patch('services.documents.history_controls.clear_saved_positions') as positions, \
                patch('services.documents.history_controls.clear_recent_files') as recent, \
                patch('services.directory_index.cache_for') as index:
            self.panel.delete_everything()
            self.panel.wait_for_counts()  # It runs off the UI thread.
        self.assertEqual(data.entries(self.root), [])
        index.return_value.__enter__.return_value.clear_all.assert_called_once_with()
        positions.assert_called_once_with(self.history)
        recent.assert_called_once_with(self.history)
        self.assertEqual(self.panel.status.text(), 'Cache and history deleted.')

    def test_deleting_the_entire_file_index_runs_off_the_ui_thread(self):
        import threading
        threads = []
        with patch('services.directory_index.cache_for') as index:
            index.return_value.__enter__.return_value.clear_all.side_effect = (
                lambda: threads.append(threading.current_thread()))
            self.panel.delete_every_index()
            self.panel.wait_for_counts()
        self.assertEqual(len(threads), 1)
        self.assertIsNot(threads[0], threading.main_thread())
        self.assertEqual(self.panel.status.text(), 'File index deleted.')

    def test_failures_are_reported_and_the_list_refreshes(self):
        with patch('services.location_data.delete_all_graphs', side_effect=OSError('busy')):
            self.panel.delete_every_neural_view()
        self.assertIn('busy', self.panel.status.text())
        self.assertEqual(len(data.entries(self.root)), 3)
