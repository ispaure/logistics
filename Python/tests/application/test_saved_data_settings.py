"""Saved data & caches lists what Logistics keeps and deletes it per location."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION

from pathlib import Path
import sqlite3
from unittest.mock import patch

from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt
from services import location_data as data


class SavedDataSettingsTests(QtTestCase):
    def setUp(self):
        super().setUp()
        self.base = Path(self.enterContext(self.temporary_directory()))
        self.root = self.base / data.FOLDER
        data.Location(data.LOCAL, self.root / data.LOCAL / ('a' * 64), '/Users/me/Notes').write('graph.z', b'1' * 2048)
        crypt = self.root / data.LOCALCRYPT / ('b' * 64)
        cipher = type('Cipher', (), dict(transform=lambda self, value, decode=False: value))()
        data.Location(data.LOCALCRYPT, crypt / ('c' * 64), 'Vault', cipher=cipher, connection=crypt).write('graph.z', b'x')
        self.database = self.base / 'index.sqlite3'
        connection = sqlite3.connect(self.database)
        try:
            with connection:
                connection.execute('CREATE TABLE roots (root TEXT, recursive INTEGER, completed INTEGER, '
                                   'building INTEGER)')
                connection.executemany('INSERT INTO roots VALUES (?, 1, 1, NULL)',
                                       [('/Volumes/Photos',), ('/Users/me',)])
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

    def select(self, label):
        self.panel.wait_for_counts()
        tree = self.panel.locations
        tree.clearSelection()
        for i in range(tree.topLevelItemCount()):
            group = tree.topLevelItem(i)
            for j in range(group.childCount()):
                if group.child(j).text(0) == label:
                    group.child(j).setSelected(True)

    def choose(self, **chosen):
        from desktop.settings import saved_data
        values = {key for key, value in chosen.items() if value}
        return patch.object(saved_data.SavedDataPanel, '_choose', return_value=values)

    def test_groups_locations_and_lists_indexed_folders(self):
        # Indexed folders are locations too: one manager lists every store.
        self.assertEqual(self.rows(), [('On this device', ['/Users/me', '/Users/me/Notes', '/Volumes/Photos']),
                                       ('LocalCrypt', ['Vault'])])
        self.assertEqual(self.panel.locations.topLevelItem(0).child(0).text(1), 'file index')
        self.assertEqual(self.panel.locations.topLevelItem(0).child(1).text(1), 'graph (2.0 KiB)')
        self.assertTrue(self.panel.delete_all_index.isEnabled())
        self.assertFalse(self.panel.delete_selected.isEnabled(), 'Nothing selected')
        self.assertFalse(self.panel.locations.topLevelItem(0).flags() & qt.Qt.ItemFlag.ItemIsSelectable)

    def test_deletes_one_location_and_all_graphs_after_choosing(self):
        self.select('Vault')
        self.assertTrue(self.panel.delete_selected.isEnabled())
        with patch.object(__import__('desktop.settings.saved_data', fromlist=['x']).SavedDataPanel, '_choose',
                          return_value=None):
            self.panel.delete_selected_locations()
        self.assertEqual(len(data.entries(self.root)), 2, 'Cancelling keeps everything')
        self.select('Vault')
        with self.choose(graphs=True):
            self.panel.delete_selected_locations()
        self.assertEqual([entry.kind for entry in data.entries(self.root)], [data.LOCAL])
        self.panel.delete_every_graph()
        self.assertEqual(data.entries(self.root), [])
        self.assertEqual(self.rows(), [('On this device', ['/Users/me', '/Volumes/Photos'])], 'The file index stays')
        self.assertFalse(self.panel.delete_all_graphs.isEnabled())

    def test_choices_dialog_lists_only_what_a_location_keeps(self):
        from desktop.settings.saved_data import DeleteChoices
        item = data.Saved(data.OTHER, 'Drive', None, 0, 0, 3, 1, 2, 0)
        dialog = DeleteChoices(self.panel, [item])
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(list(dialog.boxes), ['positions', 'bookmarks', 'recent'])
        self.assertFalse(dialog.boxes['bookmarks'].isChecked(), 'Bookmarks are kept unless chosen')
        for box in dialog.boxes.values():
            box.setChecked(False)
        self.assertFalse(dialog.delete.isEnabled())
        dialog.boxes['recent'].setChecked(True)
        self.assertEqual(dialog.chosen(), {'recent'})

    def test_older_and_session_lists_show_only_when_present(self):
        (self.history / 'ReaderPositions').mkdir()
        (self.history / 'ReaderPositions' / ('d' * 64 + '.zip')).write_bytes(b'old')
        (self.history / 'DocumentCatalog').mkdir()
        (self.history / 'DocumentCatalog' / ('e' * 64 + '.zip')).write_bytes(b'sealed')
        self.panel.refresh()
        labels = [label for _, children in self.rows() for label in children]
        self.assertIn('Session-only recent and favourites', labels)
        # Encrypted history from earlier versions is legacy: shown with Show Legacy.
        self.assertNotIn('From earlier versions', labels)
        from desktop.settings.workspaces import workspace_visibility
        workspace_visibility().set_show_legacy(True)
        self.addCleanup(workspace_visibility().set_show_legacy, False)
        labels = [label for _, children in self.rows() for label in children]
        self.assertIn('From earlier versions', labels)
        self.select('From earlier versions')
        self.panel.delete_selected_locations()
        self.assertFalse((self.history / 'ReaderPositions' / ('d' * 64 + '.zip')).exists())
        self.select('Session-only recent and favourites')
        self.panel.delete_selected_locations()
        self.assertFalse(list((self.history / 'DocumentCatalog').glob('*.zip')))

    def test_reader_history_controls_live_on_this_page(self):
        from desktop.settings.reader_history import ReaderHistoryPanel
        self.assertIsInstance(self.panel.history, ReaderHistoryPanel)
        texts = [button.text() for button in self.panel.history.findChildren(qt.QPushButton)]
        self.assertIn('Clear all saved positions…', texts)
        self.assertIn('Migrate protected reader history…', texts)

    def test_index_deletes_go_through_the_index_writer(self):
        with patch('desktop.settings.saved_data.delete_index') as delete:
            self.select('/Volumes/Photos')
            with self.choose(file_index=True):
                self.panel.delete_selected_locations()
            delete.assert_called_once_with('/Volumes/Photos', self.database)
            delete.reset_mock()
            self.panel.delete_every_index()
            delete.assert_called_once_with(None, self.database)

    def test_delete_everything_clears_graphs_index_and_history(self):
        with patch('desktop.settings.saved_data.delete_index') as delete, \
                patch('services.documents.history_controls.clear_saved_positions') as positions, \
                patch('services.documents.history_controls.clear_recent_files') as recent:
            self.panel.delete_everything()
        self.assertEqual(data.entries(self.root), [])
        delete.assert_called_once_with(None, self.database)
        positions.assert_called_once_with(self.history)
        recent.assert_called_once_with(self.history)
        self.assertEqual(self.panel.status.text(), 'All saved data deleted.')

    def test_failures_are_reported_and_the_list_refreshes(self):
        with patch('services.location_data.delete_all_graphs', side_effect=OSError('busy')):
            self.panel.delete_every_graph()
        self.assertIn('busy', self.panel.status.text())
        self.assertEqual(len(data.entries(self.root)), 2)
