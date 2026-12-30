"""Folder-source snapshots, contextual selections and startup refresh counts."""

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
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
import unittest
from commonUtils.tests.qt_test_case import QtTestCase

from commonUtils.ui import pyside as qt
from feature_registry.contributions import (
    LocalFolderSource, LocalFolderSourceContribution, RemoteFolderSource,
    RemoteFolderSourceContribution, RegisteredContribution,
)
from services.folders.managed_folders import FolderEntry
from services.folders.managed_folders import LocalFolder
from desktop.shell.main_window import MainWindow
from desktop.pages.workspaces.page import WorkspacesPage
from desktop.pages.workspaces.sources import discover_folder_sources
from ui_toolkit.qt.workspace_visibility import WorkspaceVisibility, workspace_visibility


class FolderSourceTests(QtTestCase):
    def make_package(self, path):
        from commonUtils.archives.zip_access import open_archive
        with open_archive(path, 'w', password='synthetic password') as archive:
            archive.writestr('Fixture.txt', '[Fixture]\ntype=local\n')

    def until(self, condition):
        from time import monotonic, sleep
        deadline = monotonic() + 10
        while not condition():
            self.assertLess(monotonic(), deadline)
            self.app.processEvents(); sleep(.005)

    def test_slow_source_does_not_block_gui_and_stale_refresh_is_discarded(self):
        from threading import Event
        entered, release = Event(), Event()
        reads = []
        def names():
            reads.append(qt.QThread.currentThread())
            if len(reads) == 1:
                entered.set(); release.wait(5)
                return ['Old']
            return ['New']
        self.remote([], 'profile').side_effect = names
        page = WorkspacesPage()
        self.addCleanup(self.close_page, page)
        self.addCleanup(release.set)
        self.until(entered.is_set)
        tick = []
        qt.QTimer.singleShot(0, lambda: tick.append(True))
        self.until(lambda: bool(tick))
        self.assertTrue(page.discovery.busy)
        page.refresh()
        release.set(); self.wait(page)
        page.source_tabs.setCurrentIndex(self.tab(page, 'Cloud'))
        self.wait(page)
        self.assertEqual([entry.name for entry in self.entries(page)], ['New'])
        self.assertTrue(all(thread != self.app.thread() for thread in reads))

    def test_feature_detection_runs_off_gui_thread_and_close_waits_for_it(self):
        from threading import Event
        from feature_registry.contributions import FolderFeatureContribution
        entered, release = Event(), Event()
        threads = []
        def available(entry):
            threads.append(qt.QThread.currentThread())
            entered.set(); release.wait(5)
            return True
        self.local_folders = [self.folder('Local')]
        contribution = FolderFeatureContribution('Slow', available, get_actions=lambda entry: [])
        with patch('feature_registry.application.registry.get_folder_features', return_value=[RegisteredContribution('slow', 'Slow', contribution)]):
            page = WorkspacesPage()
            self.addCleanup(self.close_page, page); self.addCleanup(release.set)
            self.until(lambda: not page.discovery.busy)
            self.select_first(page)
            self.until(entered.is_set)
            self.assertNotEqual(threads[0], self.app.thread())
            self.assertFalse(page.prepare_close())
            release.set(); self.wait(page)
            self.assertTrue(page.prepare_close())

    def setUp(self):
        self.app = qt.QApplication.instance() or qt.QApplication([])
        workspace_visibility().set_show_legacy(False)
        self.addCleanup(workspace_visibility().set_show_legacy, False)
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.local_folders = []
        self.locals = []
        self.remotes = []
        self.settings = {}

        from services.folders.policy import read_exclusions

        def read_fixture_exclusions(_path):
            # Each read gets its own file because a refresh can run in a worker.
            lines = ['[Folders]']
            lines.extend(f'{key} = {", ".join(values)}' for key, values in self.settings.items())
            with TemporaryDirectory(dir=self.root) as directory:
                path = Path(directory) / 'config.ini'
                path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
                return read_exclusions(path)

        class BrowserStub(qt.QWidget):
            idle = qt.Signal()
            def prepare_close(self):
                return True
        # Dragged pane widths go to a fixture file, never the person's state folder.
        from commonUtils.ui.pyside.side_pane import PaneWidthStore
        widths = PaneWidthStore(self.root / 'pane-widths.json')
        patcher = patch('ui_toolkit.qt.pane_widths.pane_width_store', return_value=widths)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch('desktop.pages.workspaces.page.WorkspacesPage._create_browser', side_effect=lambda *args, **kwargs: BrowserStub())
        self.browser_factory = patcher.start()
        self.browser_patcher = patcher
        self.addCleanup(patcher.stop)
        for target, options in (
            ('services.folders.entries.get_local_folders', {'side_effect': lambda: self.local_folders}),
            ('services.folders.entries.read_exclusions', {'side_effect': read_fixture_exclusions}),
            ('feature_registry.application.registry.get_local_folder_sources', {'side_effect': lambda: self.locals}),
            ('feature_registry.application.registry.get_remote_folder_sources', {'side_effect': lambda: self.remotes}),
            ('feature_registry.application.registry.get_folder_features', {'return_value': []}),
        ):
            patcher = patch(target, **options)
            patcher.start()
            self.addCleanup(patcher.stop)

    def folder(self, name, parent='managed'):
        path = self.root / parent / name
        path.mkdir(parents=True)
        return LocalFolder(path)

    def remote(self, names, context, feature='remote', label='Remote'):
        read_names = Mock(return_value=names)
        source = RemoteFolderSource(context, read_names, context=Path(context))
        provider = RemoteFolderSourceContribution(label, Mock(return_value=[source]))
        self.remotes.append(RegisteredContribution(feature, feature.title(), provider))
        return read_names

    def page(self):
        page = WorkspacesPage()
        self.addCleanup(self.close_page, page)
        self.wait(page)
        return page

    def close_page(self, page):
        # Selection changes can start detail work after wait() returns. Cancel
        # and drain it before scheduling QObject destruction.
        self.until(page.prepare_close)
        self.wait(page)
        page.close()
        page.deleteLater()

    def wait(self, page):
        from time import monotonic, sleep
        deadline = monotonic() + 10
        while page.discovery.busy or page.details.busy:
            self.assertLess(monotonic(), deadline, 'Folder discovery did not finish')
            self.app.processEvents(); sleep(.005)
        self.app.processEvents()

    def tab(self, page, name):
        names = [page.source_tabs.tabText(index) for index in range(page.source_tabs.count())]
        self.assertIn(name, names)
        return names.index(name)

    def select_first(self, page):
        page.folder_tree.setCurrentItem(next(iter(page._entry_items.values())))

    def entries(self, page):
        return [item.data(0, qt.Qt.ItemDataRole.UserRole) for item in page._entry_items.values()]

    def test_workspace_reveal_targets_right_clicked_local_rclone_copy(self):
        first, second = self.folder('Books'), self.folder('Notes')
        self.local_folders = [first, second]
        self.remote(['Books', 'Notes'], 'keys.conf', feature='rclone')
        page = self.page()
        page.show()
        self.app.processEvents()
        items = list(page._entry_items.values())
        self.assertEqual(len(items), 2)
        page.folder_tree.setCurrentItem(items[0])
        self.wait(page)
        target = items[1].data(0, qt.Qt.ItemDataRole.UserRole).local.path
        position = page.folder_tree.visualItemRect(items[1]).center()
        menus = []

        menu = qt.QMenu(page)

        def choose(_position):
            menus.append([action.text() for action in menu.actions()])
            menu.actions()[0].trigger()

        menu.exec = Mock(side_effect=choose)
        from commonUtils.ui import desktop_actions
        with patch('desktop.pages.workspaces.page.pyside.QMenu', return_value=menu), patch.object(
                desktop_actions, 'reveal') as reveal:
            page.folder_tree.customContextMenuRequested.emit(position)
            reveal.assert_called_once_with(target)
        self.assertEqual(menus, [[desktop_actions.reveal_label()]])
        self.assertIs(page.folder_tree.currentItem(), items[0])

    def test_workspace_reveal_ignores_groups_empty_space_and_cloud(self):
        self.local_folders = [self.folder('Books')]
        self.remote(['Books', 'RemoteOnly'], 'keys.conf', feature='rclone')
        page = self.page()
        page.show()
        self.app.processEvents()
        group = qt.QTreeWidgetItem(['Group'])
        page.folder_tree.addTopLevelItem(group)
        with patch.object(qt.QMenu, 'exec') as menu:
            page._folder_context_menu(page.folder_tree.visualItemRect(group).center())
            page._folder_context_menu(qt.QPoint(-1, -1))
            page.source_tabs.setCurrentIndex(self.tab(page, 'Cloud'))
            self.wait(page)
            self.app.processEvents()
            for item in page._entry_items.values():
                page._folder_context_menu(page.folder_tree.visualItemRect(item).center())
            menu.assert_not_called()

    def test_workspace_reveal_reports_launch_failure(self):
        page = self.page()
        with patch('desktop.pages.workspaces.page.desktop_actions.reveal', side_effect=OSError('No file manager')), patch.object(
                qt.QMessageBox, 'warning') as warning:
            page._reveal_folder(self.root)
        warning.assert_called_once_with(page, 'Reveal folder', 'No file manager')

    def test_workspace_action_scope_keeps_both_transfer_endpoints(self):
        from feature_registry.contributions import FolderFeatureContribution
        self.local_folders = [self.folder('Notes')]
        self.remote(['Notes'], 'keys.conf', feature='rclone')
        seen = []
        contribution = FolderFeatureContribution('Probe', lambda entry: True,
            get_actions=lambda entry: seen.append(entry) or [], supports_private_folders=True)
        with patch('feature_registry.application.registry.get_folder_features', return_value=[
                RegisteredContribution('probe', 'Probe', contribution)]):
            page = self.page()
            self.select_first(page)
            self.wait(page)
            self.assertEqual(seen[-1].storage_scope, 'local')
            self.assertTrue(seen[-1].has_local)
            self.assertTrue(seen[-1].has_remote)
            page.source_tabs.setCurrentIndex(self.tab(page, 'Cloud'))
            self.wait(page)
            self.select_first(page)
            self.wait(page)
            self.assertEqual(seen[-1].storage_scope, 'remote')
            self.assertTrue(seen[-1].has_local)
            self.assertTrue(seen[-1].has_remote)

    def test_empty_local_offers_another_source_and_selection_survives_tab_labels(self):
        page = self.page()
        self.assertTrue(page.panes.docks[1].isHidden())
        self.assertIn('On This Computer', page.browser_notice.text())
        page.browser_notice.linkActivated.emit('local')
        self.assertEqual(page.local_source_tabs.tabData(page.local_source_tabs.currentIndex()), 'Others')
        page.source_tabs.setCurrentIndex(self.tab(page, 'Cloud'))
        self.wait(page)
        index = page.source_tabs.currentIndex()
        page.source_tabs.setTabText(index, 'Renamed')
        page.source_tabs.moveTab(index, 0)
        page._show_empty_state()
        self.assertEqual(page._source_key(0), 'Cloud')
        self.assertIs(page.browser_stack.currentWidget(), page.cloud_setup)

    def test_empty_cloud_offers_rclone_setup_without_opening_a_connection(self):
        from types import SimpleNamespace
        page = self.page()
        page.source_tabs.setCurrentIndex(self.tab(page, 'Cloud'))
        self.wait(page)
        self.assertIs(page.browser_stack.currentWidget(), page.cloud_setup)
        scope = qt.QComboBox()
        scope.addItem('Personal Settings', 'personal')
        settings = SimpleNamespace(scope_selector=scope, panels={})
        with patch('desktop.settings.window.open_settings', return_value=settings) as open_settings:
            page.add_rclone_button.click()
        self.assertEqual(open_settings.call_args.kwargs, {'category': 'accounts:cloud'})
        self.browser_factory.assert_not_called()

    def test_remembered_names_remain_discoverable_while_credentials_are_locked(self):
        from features.rclone.remote import desktop_catalog
        from features.rclone.credentials import application_session as session
        from features.rclone.config import rclone_conf
        from features.rclone.declaration import _get_remote_sources
        context, package = self.root / 'Account.session', self.root / 'Account.zip'
        package.touch()
        desktop_catalog.remember(context, package, ['Books', 'Legacy-Books'])
        self.enterContext(patch.object(rclone_conf, 'get_rclone_config_dir', return_value=self.root))
        self.enterContext(patch('services.folders.entries.get_local_folders', return_value=[]))
        self.enterContext(patch('features.rclone.localcrypt.mapping.connections', return_value=[]))
        self.enterContext(patch('features.rclone.localcrypt.connections.connections', return_value=[]))
        provider = RemoteFolderSourceContribution('rclone', _get_remote_sources)
        self.remotes = [RegisteredContribution('rclone', 'rclone', provider)]
        self.addCleanup(session.forget, context)
        page = self.page()
        page.source_tabs.setCurrentIndex(self.tab(page, 'Cloud'))
        self.wait(page)
        self.assertEqual([entry.name for entry in self.entries(page)], ['Books'])
        self.assertEqual(self.entries(page)[0].remote_context, context)
        session.remember(context, {'Books': {'type': 'drive'}, 'Legacy-Books': {'type': 'drive'}}, package_path=package)
        page.refresh()
        self.wait(page)
        self.assertEqual([entry.name for entry in self.entries(page)], ['Books'])
        page.visibility.set_show_legacy(True)
        self.wait(page)
        self.assertEqual([entry.name for entry in self.entries(page)], ['Books', 'Legacy-Books'])
        session.forget(context)
        page.refresh()
        self.wait(page)
        self.assertEqual([entry.name for entry in self.entries(page)], ['Books', 'Legacy-Books'])

    def test_rclone_discovery_keeps_encrypted_names_on_live_sources_only(self):
        from features.rclone.credentials import packages as credentials, application_session as session
        from features.rclone.localcrypt.connections import LocalConnection
        from features.rclone.localcrypt.mapping import Connection
        from features.rclone.declaration import _get_remote_sources

        saved = self.root / 'Saved.conf'
        saved.write_text('[SavedPrivate]\ntype=crypt\n[Public]\ntype=drive\n', encoding='utf-8')
        package, active = self.root / 'Active.zip', self.root / 'Active.session'
        self.make_package(package)
        session.remember(active, {'SessionPrivate': {'type': 'crypt'}}, package_path=package)
        self.addCleanup(session.forget, active)
        retained_package = self.root / 'Retained.zip'
        local = LocalConnection(retained_package, 'Public', self.root / 'local')
        private = Connection(retained_package, 'SavedPrivate', self.root / 'private')
        self.enterContext(patch.object(credentials, 'get_loaded_credential_config_paths', return_value=[saved, active]))
        self.enterContext(patch('features.rclone.localcrypt.connections.connections', return_value=[local]))
        self.enterContext(patch('features.rclone.localcrypt.mapping.connections', return_value=[private]))
        provider = RemoteFolderSourceContribution('rclone', _get_remote_sources)
        sources = discover_folder_sources(
            remote_providers=[RegisteredContribution('rclone', 'rclone', provider)], local_providers=(),
        ).remote_sources
        self.assertEqual(
            {snapshot.source.name: snapshot.encrypted_remote_names for snapshot in sources},
            {
                'Saved': frozenset({'SavedPrivate'}),
                'Active (session)': frozenset({'SessionPrivate'}),
                'Retained — Local': frozenset(),
                'Retained — Encrypted Copy': frozenset(),
            },
        )
        for snapshot in sources[2:]:
            self.assertIsNone(snapshot.source.get_encrypted_remote_names)

    def test_discovery_reads_optional_encrypted_names_from_non_rclone_sources(self):
        read_encrypted = Mock(return_value=['Private', 'Private'])
        private = RemoteFolderSource(
            'Private', lambda: ['Private'], get_encrypted_remote_names=read_encrypted,
        )
        public = RemoteFolderSource('Public', lambda: ['Public'], object(), lambda: [])
        provider = RemoteFolderSourceContribution('Synthetic', lambda: [private, public])
        first, second = discover_folder_sources(
            remote_providers=[RegisteredContribution('synthetic', 'Synthetic', provider)], local_providers=(),
        ).remote_sources
        self.assertEqual(first.encrypted_remote_names, frozenset({'Private'}))
        self.assertEqual(second.encrypted_remote_names, frozenset())
        read_encrypted.assert_called_once_with()

    def test_explicit_providers_do_not_require_application_registry(self):
        import subprocess
        import sys
        from textwrap import dedent

        result = subprocess.run(
            [sys.executable, '-c', dedent("""
                import sys
                from unittest.mock import patch

                sys.modules['feature_registry.application'] = None
                from desktop.pages.workspaces.sources import discover_folder_sources

                with patch('desktop.pages.workspaces.sources.get_folder_entries', return_value=()):
                    discover_folder_sources(remote_providers=(), local_providers=())
            """)],
            cwd=Path(__file__).resolve().parents[3], capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_legacy_visibility_defaults_off_and_is_shared_for_the_session(self):
        self.local_folders = [self.folder('Books'), self.folder('Legacy-Books'),
                              self.folder('lEgAcY-Notes')]
        self.remote(['Books', 'Legacy-Books', 'legacy-Notes'], 'cloud')
        self.remote(['Books', 'LEGACY-Server'], 'Network shares.conf', feature='rclone')
        page = self.page()
        self.assertFalse(page.visibility.show_legacy)
        self.assertEqual([entry.name for entry in self.entries(page)], ['Books'])
        page.visibility.set_show_legacy(True)
        self.assertEqual(len(self.entries(page)), 3)
        page.refresh()
        self.wait(page)
        self.assertTrue(page.visibility.show_legacy)
        self.assertEqual(len(self.entries(page)), 3)
        for source, count in [('Cloud', 3), ('Server', 2), ('Local', 3)]:
            page.source_tabs.setCurrentIndex(self.tab(page, source))
            self.wait(page)
            self.assertEqual(len(self.entries(page)), count)
            legacy = next(item for item in page._entry_items.values()
                          if item.data(0, qt.Qt.ItemDataRole.UserRole).name.casefold().startswith('legacy-'))
            page.folder_tree.setCurrentItem(legacy)
            page.visibility.set_show_legacy(False)
            self.assertEqual({entry.name for entry in self.entries(page)}, {'Books'})
            self.assertIsNone(page.selected_entry_name)
            page.visibility.set_show_legacy(True)
        fresh_page = self.page()
        self.assertTrue(fresh_page.visibility.show_legacy)
        self.assertEqual(len(self.entries(fresh_page)), 3)
        page.visibility.set_show_legacy(False)
        self.assertEqual([entry.name for entry in self.entries(fresh_page)], ['Books'])
        self.assertFalse(WorkspaceVisibility().show_legacy)

    def test_hiding_only_legacy_workspace_clears_browser_and_actions(self):
        self.local_folders = [self.folder('Legacy-Books')]
        page = self.page()
        self.assertFalse(self.entries(page))
        page.visibility.set_show_legacy(True)
        self.select_first(page)
        page.show()
        self.app.processEvents()
        self.assertIsNotNone(page._browser_view)
        page.visibility.set_show_legacy(False)
        self.assertFalse(self.entries(page))
        self.assertIsNone(page.selected_entry_name)
        self.assertIsNone(page._browser_view)
        self.assertIs(page.browser_stack.currentWidget(), page.browser_notice)
        self.assertFalse(page.detail_scroll.widget().findChildren(qt.QPushButton))

    def test_legacy_credential_choices_follow_workspace_visibility(self):
        self.local_folders = [self.folder('Books'), self.folder('Legacy-Books')]
        self.remote(['Books'], 'Current', feature='rclone')
        self.remote(['Legacy-Books'], 'lEgAcY', feature='rclone')
        page = self.page()
        combo = page.credential_combo
        for source in ('Local', 'Cloud'):
            with self.subTest(source=source):
                page.source_tabs.setCurrentIndex(self.tab(page, source))
                self.wait(page)
                self.assertEqual([combo.itemText(i) for i in range(combo.count())], ['All', 'Current'])

                combo.setCurrentIndex(combo.findText('Current'))
                page.visibility.set_show_legacy(True)
                self.assertEqual(combo.currentText(), 'Current')
                self.assertNotEqual(combo.findText('lEgAcY'), -1)
                combo.setCurrentIndex(combo.findText('lEgAcY'))
                self.assertEqual([entry.name for entry in self.entries(page)], ['Legacy-Books'])

                page.visibility.set_show_legacy(False)
                self.assertEqual(combo.currentText(), 'All')
                self.assertEqual([combo.itemText(i) for i in range(combo.count())], ['All', 'Current'])
                self.assertEqual([entry.name for entry in self.entries(page)], ['Books'])

    def test_all_hides_workspaces_only_a_legacy_credential_provides(self):
        self.local_folders = [self.folder('Books'), self.folder('Archive')]
        self.remote(['Books'], 'Current', feature='rclone')
        self.remote(['Archive', 'Books'], 'Legacy keys', feature='rclone')
        page = self.page()
        for source in ('Local', 'Cloud'):
            with self.subTest(source=source):
                page.source_tabs.setCurrentIndex(self.tab(page, source))
                self.wait(page)
                self.assertEqual(page.credential_combo.currentText(), 'All')
                self.assertEqual({entry.name for entry in self.entries(page)}, {'Books'})
                page.visibility.set_show_legacy(True)
                self.assertIn('Archive', {entry.name for entry in self.entries(page)})
                page.visibility.set_show_legacy(False)
                self.assertEqual({entry.name for entry in self.entries(page)}, {'Books'})

    def test_all_local_copies_and_loaded_cloud_remotes_use_separate_browser_targets(self):
        from types import SimpleNamespace
        from features.rclone.localcrypt.backend import LocalCryptFolder
        from features.rclone.declaration import CopyContext
        local = self.folder('Shared')
        dropbox = self.folder('Dropbox', 'dropbox')
        cipher = self.root / 'cipher'
        cipher.mkdir()
        connection = SimpleNamespace(data=cipher, remote='Shared', package=self.root / 'keys.zip',
                                     context=self.root / 'keys.session')
        crypt = LocalCryptFolder(connection)
        sources = [RemoteFolderSource('keys', lambda: ['Shared'], context=self.root / 'keys.conf',
                                      get_local_folders=lambda: [local]),
                   RemoteFolderSource('offline', lambda: ['Shared'], context=CopyContext(connection),
                                      get_local_folders=lambda: [crypt])]
        contribution = RemoteFolderSourceContribution('rclone', lambda: sources)
        self.remotes.append(RegisteredContribution('rclone', 'rclone', contribution))
        self.local_folders = [local]
        self.locals.append(RegisteredContribution('dropbox', 'Dropbox',
            LocalFolderSourceContribution('Dropbox', lambda: [LocalFolderSource('Dropbox', lambda: [dropbox])])))
        page = self.page()
        page.show()
        self.app.processEvents()
        self.assertEqual(page.local_source_tabs.tabText(page.local_source_tabs.currentIndex()), 'Rclone Copies')
        self.assertEqual({entry.local.path for entry in self.entries(page)}, {local.path, cipher})
        page.local_source_tabs.setCurrentIndex(0)
        page.refresh()
        self.wait(page)
        self.assertEqual(page.local_source_tabs.tabText(page.local_source_tabs.currentIndex()), 'Dropbox')
        self.assertEqual({entry.local.path for entry in self.entries(page)}, {dropbox.path})
        page.local_source_tabs.setCurrentIndex(1)
        entry = next(entry for entry in self.entries(page) if entry.local.path == local.path)
        self.assertEqual(entry.remote_context, self.root / 'keys.conf')
        page.folder_tree.setCurrentItem(page._entry_items[page._entry_key(entry)])
        self.assertEqual(self.browser_factory.call_args.args, (local.path,))
        crypt_entry = next(entry for entry in self.entries(page) if entry.local.path == cipher)
        icon_item = page._entry_items[page._entry_key(crypt_entry)]
        self.assertFalse(icon_item.icon(0).isNull())
        self.assertEqual(icon_item.data(0, qt.Qt.ItemDataRole.AccessibleDescriptionRole), 'Encrypted Copy, locked')
        page.folder_tree.setCurrentItem(icon_item)
        from desktop.browser.file_browser import _PrivateBrowserLocation
        self.assertEqual(self.browser_factory.call_args.args, (_PrivateBrowserLocation(connection, cipher),))
        page.source_tabs.setCurrentIndex(self.tab(page, 'Cloud'))
        self.wait(page)
        self.assertEqual(len(self.entries(page)), 1)
        loaded = next(entry for entry in self.entries(page) if entry.remote_context == self.root / 'keys.conf')
        page.folder_tree.setCurrentItem(page._entry_items[page._entry_key(loaded)])
        from features.rclone.remote.desktop.browser import RemoteLocation
        self.assertEqual(self.browser_factory.call_args.args,
                         (RemoteLocation(self.root / 'keys.conf', 'Shared'),))

    def test_provider_tabs_and_refresh_visibility_follow_selected_source(self):
        page = self.page()
        page.show()
        self.app.processEvents()
        self.assertTrue(page.local_source_tabs.isVisible())
        self.assertFalse(page.cloud_source_tabs.isVisible())
        self.assertTrue(page.refresh_button.isVisible())
        for index in (0, 2):
            page.local_source_tabs.setCurrentIndex(index)
            self.assertFalse(page.refresh_button.isVisible())
        page.source_tabs.setCurrentIndex(self.tab(page, 'Cloud'))
        self.wait(page)
        self.assertFalse(page.local_source_tabs.isVisible())
        self.assertTrue(page.cloud_source_tabs.isVisible())
        self.assertGreater(page.cloud_source_tabs.height(), 0)
        self.assertEqual([page.cloud_source_tabs.tabText(i) for i in range(page.cloud_source_tabs.count())],
                         ['Rclone Remotes'])
        self.assertTrue(page.refresh_button.isVisible())
        page.refresh()
        self.wait(page)
        self.assertTrue(page.cloud_source_tabs.isVisible())
        page.source_tabs.setCurrentIndex(self.tab(page, 'Server'))
        self.wait(page)
        self.assertFalse(page.cloud_source_tabs.isVisible())
        self.assertFalse(page.local_source_tabs.isVisible())
        self.assertTrue(page.refresh_button.isVisible())
        self.assertTrue(page.add_server_button.isVisible())
        self.assertFalse(page.add_server_button.isEnabled())
        page.source_tabs.setCurrentIndex(self.tab(page, 'Local'))
        self.wait(page)
        self.assertFalse(page.refresh_button.isVisible())
        page.local_source_tabs.setCurrentIndex(1)
        self.assertTrue(page.refresh_button.isVisible())

    def test_local_provider_filter_preserves_selection_and_others_is_remainder(self):
        self.local_folders = [self.folder('Server-Books'), self.folder('Server-Notes')]
        dropbox = self.folder('Books', 'dropbox')
        other = self.folder('Books', 'custom')
        for feature, folder in [('dropbox', dropbox), ('custom', other)]:
            self.locals.append(RegisteredContribution(feature, feature.title(),
                LocalFolderSourceContribution(feature, lambda folder=folder: [
                    LocalFolderSource('Files', lambda: [folder])])))
        page = self.page()
        page.show()
        self.app.processEvents()
        self.assertEqual(page.credential_label.text(), 'Credential')
        self.assertIsNone(page.credential_combo.currentData())
        self.assertEqual([page.local_source_tabs.tabText(i) for i in range(page.local_source_tabs.count())],
                         ['Dropbox', 'Rclone Copies', 'On This Computer'])
        page.local_source_tabs.setCurrentIndex(2)
        self.assertEqual({entry.local.path for entry in self.entries(page)}, {other.path})
        self.select_first(page)
        self.wait(page)
        selected = page._selected_entry_key
        self.assertIsNotNone(selected)
        self.assertEqual(page.selected_entry_name, other.name)
        page.refresh()
        self.wait(page)
        self.assertEqual(page.local_source_tabs.tabText(page.local_source_tabs.currentIndex()), 'On This Computer')
        self.assertEqual(page._selected_entry_key, selected)
        current = page.folder_tree.currentItem()
        self.assertIsNotNone(current)
        self.assertTrue(current.isSelected())
        self.assertEqual(current.data(0, qt.Qt.ItemDataRole.UserRole).local.path, other.path)
        page.local_source_tabs.setCurrentIndex(1)
        self.assertEqual({entry.local.path for entry in self.entries(page)},
                         {folder.path for folder in self.local_folders})
        tree = page.folder_tree
        root = tree.topLevelItem(0)
        child = root.child(0)
        self.assertIsNotNone(child)
        root_rect, child_rect = tree.visualItemRect(root), tree.visualItemRect(child)
        self.assertGreater(child_rect.left(), root_rect.left())
        self.assertFalse(child_rect.isEmpty())
        page.source_tabs.setCurrentIndex(self.tab(page, 'Cloud'))
        self.wait(page)
        self.assertEqual(page.credential_label.text(), 'Credential')
        page.source_tabs.setCurrentIndex(self.tab(page, 'Local'))
        self.wait(page)
        self.assertEqual(page.local_source_tabs.tabText(page.local_source_tabs.currentIndex()), 'Rclone Copies')

    def test_folder_refresh_only_changes_affected_rows(self):
        self.local_folders = [self.folder(f'Area{group:02d}-Folder{folder:02d}')
                              for group in range(20) for folder in range(12)]
        page = self.page()
        tree = page.folder_tree
        model = tree.model()
        rows = Counter()
        model.rowsInserted.connect(lambda _parent, first, last: rows.update(inserted=last - first + 1))
        model.rowsRemoved.connect(lambda _parent, first, last: rows.update(removed=last - first + 1))
        model.modelReset.connect(lambda: rows.update(reset=1))
        model.dataChanged.connect(lambda *_args: rows.update(changed=1))
        original = dict(page._entry_items)
        groups = [tree.topLevelItem(index) for index in range(tree.topLevelItemCount())]
        self.assertEqual((len(original), len(groups)), (240, 20))
        self.select_first(page)
        selected = tree.currentItem()
        groups[2].setExpanded(False)
        self.wait(page)
        rows.clear()

        # Discovery returns fresh model objects even when the files have stayed put.
        self.local_folders = [LocalFolder(folder.path) for folder in self.local_folders]
        page.refresh()
        self.wait(page)
        self.assertEqual(rows, {})
        self.assertEqual(page._entry_items, original)

        removed = self.local_folders.pop(2)
        added = self.folder('Area00-Folder02a')
        self.local_folders.append(added)
        page.refresh()
        self.wait(page)
        self.assertEqual(rows, {'inserted': 1, 'removed': 1})
        self.assertEqual([tree.topLevelItem(index) for index in range(tree.topLevelItemCount())], groups)
        self.assertTrue(groups[0].isExpanded())
        self.assertFalse(groups[2].isExpanded())
        self.assertIs(tree.currentItem(), selected)
        self.assertTrue(selected.isSelected())
        self.assertEqual([groups[0].child(index).text(0) for index in range(4)],
                         ['Folder00', 'Folder01', 'Folder02a', 'Folder03'])
        self.assertEqual(original.keys() ^ page._entry_items.keys(),
                         {page._entry_key(FolderEntry(folder.name, local=folder)) for folder in (added, removed)})
        self.assertTrue(all(item is original[key] for key, item in page._entry_items.items() if key in original))

    def test_folder_refresh_keeps_copies_and_descendants_when_a_group_splits(self):
        one = self.folder('Shared', 'one')
        child_folder = self.folder('Shared-Deep-Child')
        other = self.folder('After')
        self.local_folders = [one, child_folder, other]
        self.remote(['Shared-Deep-Child'], 'profile')
        page = self.page()
        tree = page.folder_tree
        role = qt.Qt.ItemDataRole.UserRole
        shared = tree.topLevelItem(1)
        deep = shared.child(0)
        child = deep.child(0)
        tree.setCurrentItem(shared)
        shared.setExpanded(False)
        deep.setExpanded(False)

        two = self.folder('Shared', 'two')
        self.local_folders.append(two)
        page.refresh()
        self.wait(page)
        self.assertEqual([tree.topLevelItem(index).text(0) for index in range(tree.topLevelItemCount())],
                         ['After', 'Shared', 'Shared', 'Shared'])
        self.assertIs(tree.topLevelItem(1), shared)
        self.assertEqual(tree.topLevelItem(2).data(0, role).local.path, two.path)
        group = tree.topLevelItem(3)
        self.assertIsNone(group.data(0, role))
        self.assertFalse(group.flags() & qt.Qt.ItemFlag.ItemIsSelectable)
        self.assertTrue(group.font(0).bold())
        self.assertIs(group.child(0), deep)
        self.assertIs(deep.child(0), child)
        self.assertFalse(group.isExpanded())
        self.assertFalse(deep.isExpanded())
        self.assertIs(tree.currentItem(), shared)
        self.assertTrue(shared.isSelected())

        tree.setCurrentItem(child)
        self.local_folders.remove(two)
        page.refresh()
        self.wait(page)
        self.assertIs(tree.topLevelItem(1), shared)
        self.assertIs(shared.child(0), deep)
        self.assertIs(deep.child(0), child)
        self.assertFalse(shared.isExpanded())
        self.assertFalse(deep.isExpanded())
        self.assertIs(tree.currentItem(), child)
        self.assertTrue(child.isSelected())

        page.source_tabs.setCurrentIndex(self.tab(page, 'Cloud'))
        self.wait(page)
        cloud_group = tree.topLevelItem(0)
        self.assertEqual(cloud_group.text(0), 'Shared')
        self.assertTrue(cloud_group.isExpanded())
        self.assertIsNot(cloud_group.child(0), deep)
        self.assertIsNone(tree.currentItem())

    def test_folder_refresh_updates_lock_icon_on_retained_row(self):
        from features.rclone.credentials import application_session as session

        config, package = self.root / 'keys.session', self.root / 'keys.zip'
        self.remote(['Private'], str(config), feature='rclone')
        self.addCleanup(session.forget, config)
        page = self.page()
        page.source_tabs.setCurrentIndex(self.tab(page, 'Cloud'))
        self.wait(page)
        tree = page.folder_tree
        item = tree.topLevelItem(0)
        role = qt.Qt.ItemDataRole.AccessibleDescriptionRole
        self.assertEqual(item.data(0, role), 'Remote, locked')
        locked_icon = item.icon(0).cacheKey()

        session.remember(config, {'Private': {'type': 'crypt'}}, package_path=package)
        page.refresh()
        self.wait(page)
        self.assertIs(tree.topLevelItem(0), item)
        self.assertEqual(item.data(0, role), 'Remote, unlocked')
        self.assertNotEqual(item.icon(0).cacheKey(), locked_icon)

        session.forget(config)
        page.refresh()
        self.wait(page)
        self.assertIs(tree.topLevelItem(0), item)
        self.assertEqual(item.data(0, role), 'Remote, locked')
        self.assertEqual(item.icon(0).cacheKey(), locked_icon)

    def test_sources_open_without_selecting_or_browsing_a_folder(self):
        self.local_folders = [self.folder('Workspace')]
        self.remote(['Online'], 'profile')
        page = self.page()
        page.show()
        self.app.processEvents()
        for source in ('Local', 'Cloud', 'Local'):
            page.source_tabs.setCurrentIndex(self.tab(page, source))
            self.wait(page)
            self.assertIsNone(page.folder_tree.currentItem())
            self.assertIsNone(page.selected_entry_name)
            self.assertIsNone(page._browser_view)
            self.assertIn('Select a folder', page.browser_notice.text())
            self.browser_factory.assert_not_called()
            # Selecting a folder is the only step that starts a browser.
            self.select_first(page)
            self.assertIsNotNone(page._browser_view)
            self.browser_factory.reset_mock()
        for dock in page.panes.docks:
            header = dock.titleBarWidget()
            self.assertEqual(header.height(), 0)
            self.assertIn(dock.windowTitle(), header.accessibleName())

    def test_locked_workspace_unlocks_in_files_and_retries_inline(self):
        from types import SimpleNamespace
        from features.rclone.credentials import application_session as session
        from features.rclone.localcrypt.backend import LocalCryptFolder
        from features.rclone.credentials.desktop.workspace_unlock import WorkspaceUnlockView
        self.browser_patcher.stop()
        cipher = self.root / 'cipher'
        cipher.mkdir()
        config, package = self.root / 'keys.session', self.root / 'keys.zip'
        self.make_package(package)
        connection = SimpleNamespace(data=cipher, remote='Private', context=config, package=package)
        self.addCleanup(session.forget, config)
        second = SimpleNamespace(data=cipher, remote='Second', context=config, package=package)
        second.data = self.root / 'second-cipher'
        second.data.mkdir()
        self.locals.append(RegisteredContribution('rclone', 'Rclone',
            LocalFolderSourceContribution('LocalCrypt', lambda: [
                LocalFolderSource('Private', lambda: [LocalCryptFolder(connection), LocalCryptFolder(second)])])))
        page = self.page()
        page.show()
        self.app.processEvents()
        class OpenedBrowser(qt.QWidget):
            idle = qt.Signal()
            def prepare_close(self):
                return True
        opened = OpenedBrowser()
        from feature_registry.contributions import FolderFeatureContribution
        available = Mock(return_value=True)
        page._folder_features = [RegisteredContribution('test', 'Test', FolderFeatureContribution(
            'Test', available, get_actions=lambda entry: [], supports_private_folders=True))]
        with patch('feature_registry.application.registry.get_folder_features', return_value=page._folder_features), patch(
                'desktop.browser.file_browser._browser_view', return_value=opened) as factory, patch(
                'features.rclone.localcrypt.desktop.views.ensure_session', side_effect=AssertionError('Popup requested')), patch(
                'features.rclone.credentials.application_session.read_package', side_effect=[ValueError('bad password'), {'Private': {'type': 'crypt'}}]):
            self.select_first(page)
            view = page._browser_view
            self.assertIsInstance(view, WorkspaceUnlockView)
            self.assertIs(page.browser_stack.currentWidget(), view)
            self.assertTrue(page.panes.docks[1].isHidden())
            self.assertIn('Private', [label.text() for label in view.findChildren(qt.QLabel)
                                     if label.accessibleName() == 'Selected workspace'])
            factory.assert_not_called()
            available.assert_not_called()
            view.password.setText('wrong')
            view.submit()
            self.assertEqual(view.password.text(), '')
            self.until(lambda: not view.operation.busy)
            self.assertIn('Check the password', view.error.text())
            self.assertIsNone(session.credentials(config))
            available.assert_not_called()
            self.assertIs(page._browser_view, view)
            self.assertTrue(page.panes.docks[1].isHidden())
            view.password.setText('correct')
            view.submit()
            self.until(lambda: page._browser_view is opened)
            self.assertEqual(session.package_path(config), package)
            self.assertEqual(session.credentials(config), {'Private': {'type': 'crypt'}})
            self.assertEqual(page.selected_entry_name, 'Private')
            self.wait(page)
            self.assertFalse(page.panes.docks[1].isHidden())
            available.assert_called()
            factory.assert_called_once()
            self.assertEqual(len(page._entry_items), 2)
            for item in page._entry_items.values():
                self.assertEqual(item.data(0, qt.Qt.ItemDataRole.AccessibleDescriptionRole), 'Encrypted Copy, unlocked')

    def test_unlock_refreshes_icons_and_actions_even_if_browser_cannot_open(self):
        from types import SimpleNamespace
        from feature_registry.contributions import FolderFeatureContribution, UIAction
        from features.rclone.credentials import application_session as session
        from features.rclone.localcrypt.backend import LocalCryptFolder
        self.browser_patcher.stop()
        config, package = self.root / 'keys.session', self.root / 'keys.zip'
        self.make_package(package)
        self.addCleanup(session.forget, config)
        copies = []
        for name in ('One', 'Two'):
            data = self.root / name
            data.mkdir()
            copies.append(LocalCryptFolder(SimpleNamespace(
                data=data, remote=name, context=config, package=package)))
        self.locals.append(RegisteredContribution('rclone', 'Rclone', LocalFolderSourceContribution(
            'LocalCrypt', lambda: [LocalFolderSource('Copies', lambda: copies)])))
        tool = FolderFeatureContribution('Fixture', lambda entry: True,
            get_actions=lambda entry: [UIAction('Fixture action', callback=lambda: None)],
            supports_private_folders=True)
        with patch('feature_registry.application.registry.get_folder_features', return_value=[RegisteredContribution('test', 'Test', tool)]), patch(
                'desktop.browser.file_browser._browser_view', side_effect=OSError('synthetic browser failure')), patch(
                'features.rclone.credentials.application_session.read_package', return_value={name: {'type': 'crypt'} for name in ('One', 'Two')}):
            page = self.page()
            page.show()
            self.select_first(page)
            view = page._browser_view
            view.password.setText('synthetic password')
            view.submit()
            self.until(lambda: session.credentials(config) is not None and not view.operation.busy)
            self.wait(page)
            self.assertIn('synthetic browser failure', page.browser_notice.text())
            self.assertFalse(page.panes.docks[1].isHidden())
            for item in page._entry_items.values():
                self.assertEqual(item.data(0, qt.Qt.ItemDataRole.AccessibleDescriptionRole), 'Encrypted Copy, unlocked')
            buttons = {button.text() for button in page.detail_scroll.widget().findChildren(qt.QPushButton)}
            self.assertIn('Fixture action', buttons)

    def test_credentials_locked_during_action_detection_do_not_publish_actions(self):
        from threading import Event
        from types import SimpleNamespace
        from feature_registry.contributions import FolderFeatureContribution, UIAction
        from features.rclone.credentials import application_session as session
        from features.rclone.declaration import CopyContext
        from services.folders.managed_folders import FolderEntry
        config, package = self.root / 'local.session', self.root / 'local.zip'
        self.make_package(package)
        session.remember(config, {'Plain': {'type': 'local'}}, package_path=package)
        self.addCleanup(session.forget, config)
        local = self.folder('Plain')
        context = CopyContext(SimpleNamespace(context=config, package=package, data=local.path))
        entry = FolderEntry('Plain', local=local, remote_name='Plain', remote_source='rclone', remote_context=context)
        entered, release = Event(), Event()
        self.addCleanup(release.set)
        def available(entry):
            entered.set()
            release.wait(5)
            return True
        tool = FolderFeatureContribution('Fixture', available,
            get_actions=lambda entry: [UIAction('Fixture action', callback=lambda: None)])
        page = self.page()
        page._folder_features = [RegisteredContribution('test', 'Test', tool)]
        page._show_entry(entry)
        self.until(entered.is_set)
        session.forget(config)
        release.set()
        self.wait(page)
        buttons = {button.text() for button in page.detail_scroll.widget().findChildren(qt.QPushButton)}
        self.assertNotIn('Fixture action', buttons)
        self.assertIsNotNone(page._actions_unlock_view)

    def test_replaced_credentials_redetect_actions_instead_of_publishing_stale_result(self):
        from threading import Event
        from feature_registry.contributions import FolderFeatureContribution, UIAction
        from features.rclone.credentials import application_session as session
        from services.folders.managed_folders import FolderEntry
        config = self.root / 'account.session'
        session.remember(config, {'Plain': {'type': 'local', 'label': 'Old'}})
        self.addCleanup(session.forget, config)
        entry = FolderEntry('Plain', local=self.folder('Plain'), remote_name='Plain',
                            remote_source='rclone', remote_context=config)
        entered, release = Event(), Event()
        self.addCleanup(release.set)
        def actions(entry):
            label = session.credentials(config)['Plain']['label']
            if label == 'Old':
                entered.set()
                release.wait(5)
            return [UIAction(label + ' action', callback=lambda: None)]
        tool = FolderFeatureContribution('Fixture', lambda entry: True, get_actions=actions)
        page = self.page()
        page._folder_features = [RegisteredContribution('test', 'Test', tool)]
        page._show_entry(entry)
        self.until(entered.is_set)
        session.remember(config, {'Plain': {'type': 'local', 'label': 'New'}})
        release.set()
        self.wait(page)
        buttons = {button.text() for button in page.detail_scroll.widget().findChildren(qt.QPushButton)}
        self.assertIn('New action', buttons)
        self.assertNotIn('Old action', buttons)

    def test_detector_failure_after_lock_returns_actions_to_unlock(self):
        from threading import Event
        from feature_registry.contributions import FolderFeatureContribution
        from features.rclone.credentials import application_session as session
        from services.folders.managed_folders import FolderEntry
        config = self.root / 'account.session'
        session.remember(config, {'Plain': {'type': 'local'}})
        self.addCleanup(session.forget, config)
        entry = FolderEntry('Plain', local=self.folder('Plain'), remote_name='Plain',
                            remote_source='rclone', remote_context=config)
        entered, release = Event(), Event()

        def available(_entry):
            entered.set()
            release.wait(5)
            raise ValueError('Credential is no longer available')

        tool = FolderFeatureContribution('Fixture', available, get_actions=lambda entry: [])
        page = self.page()
        self.addCleanup(release.set)
        page._folder_features = [RegisteredContribution('test', 'Test', tool)]
        page._show_entry(entry)
        self.until(entered.is_set)
        session.forget(config)
        release.set()
        self.wait(page)
        self.assertIsNotNone(page._actions_unlock_view)

    def test_latest_queued_selection_recaptures_replaced_credentials(self):
        from threading import Event
        from feature_registry.contributions import FolderFeatureContribution, UIAction
        from features.rclone.credentials import application_session as session
        from services.folders.managed_folders import FolderEntry
        config = self.root / 'account.session'
        session.remember(config, {'Latest': {'type': 'local', 'label': 'Old'}})
        self.addCleanup(session.forget, config)
        first = FolderEntry('First', local=self.folder('First'))
        skipped = FolderEntry('Skipped', local=self.folder('Skipped'))
        latest = FolderEntry('Latest', local=self.folder('Latest'), remote_name='Latest',
                             remote_source='rclone', remote_context=config)
        entered, release = Event(), Event()
        checked = []

        def available(entry):
            checked.append(entry.name)
            if entry.name == 'First':
                entered.set()
                release.wait(5)
                raise ValueError('Superseded detector failed')
            return True

        def actions(_entry):
            label = session.credentials(config)['Latest']['label']
            return [UIAction(label + ' action', callback=lambda: None)]

        tool = FolderFeatureContribution('Fixture', available, get_actions=actions)
        page = self.page()
        self.addCleanup(release.set)
        page._folder_features = [RegisteredContribution('test', 'Test', tool)]
        with patch.object(page, '_refresh_lock_icons', wraps=page._refresh_lock_icons) as refresh_icons:
            page._show_entry(first)
            self.until(entered.is_set)
            page._show_entry(skipped)
            page._show_entry(latest)
            session.remember(config, {'Latest': {'type': 'local', 'label': 'New'}})
            release.set()
            self.wait(page)
        refresh_icons.assert_called_once_with()
        self.assertEqual(checked, ['First', 'Latest'])
        buttons = {button.text() for button in page.detail_scroll.widget().findChildren(qt.QPushButton)}
        self.assertEqual(buttons, {'New action'})

    def test_plain_local_actions_require_unlock_and_discard_late_password_results(self):
        from threading import Event
        from types import SimpleNamespace
        from feature_registry.contributions import FolderFeatureContribution
        from features.rclone.credentials import application_session as session
        from features.rclone.declaration import CopyContext
        from services.folders.managed_folders import FolderEntry
        config, package = self.root / 'local.session', self.root / 'local.zip'
        self.make_package(package)
        self.addCleanup(session.forget, config)
        local = self.folder('Plain')
        context = CopyContext(SimpleNamespace(context=config, package=package, data=local.path))
        entry = FolderEntry('Plain', local=local, remote_name='Plain', remote_source='rclone', remote_context=context)
        page = self.page()
        available = Mock(return_value=False)
        page._folder_features = [RegisteredContribution('test', 'Test', FolderFeatureContribution(
            'Test', available, get_actions=lambda entry: []))]
        page._show_entry(entry)
        view = page._actions_unlock_view
        self.assertIsNotNone(view)
        self.assertFalse(page.panes.docks[1].isHidden())
        self.assertTrue(any('load this workspace’s actions' in label.text() for label in view.findChildren(qt.QLabel)))
        available.assert_not_called()
        with patch('features.rclone.credentials.application_session.read_package', return_value={'Plain': {'type': 'local'}}):
            view.password.setText('correct')
            view.submit()
            self.until(lambda: not view.operation.busy and not page.details.busy)
        available.assert_called_once()
        self.assertIsNone(page._actions_unlock_view)
        session.forget(config)
        page._show_entry(entry)
        old_view = page._actions_unlock_view
        entered, release = Event(), Event()
        self.addCleanup(release.set)
        def delayed(*args):
            entered.set()
            release.wait(5)
            return {'Plain': {'type': 'local'}}
        with patch('features.rclone.credentials.application_session.read_package', side_effect=delayed):
            old_view.password.setText('correct')
            old_view.submit()
            self.until(entered.is_set)
            page._show_empty_state()
            release.set()
            self.until(lambda: not old_view.operation.busy)
        self.assertIsNone(session.credentials(config))
        self.assertIsNone(page._actions_unlock_view)

    def test_cloud_browser_keeps_associated_package_for_inline_unlock(self):
        from types import SimpleNamespace
        from features.rclone.declaration import CopyContext
        from features.rclone.remote.desktop.browser import RemoteLocation
        from services.folders.managed_folders import FolderEntry
        config, package = self.root / 'cloud.session', self.root / 'cloud.zip'
        association = SimpleNamespace(context=config, package=package, data=self.root / 'copy')
        page = self.page()
        page.source_tabs.setCurrentIndex(self.tab(page, 'Cloud'))
        self.wait(page)
        entry = FolderEntry(name='Cloud', remote_name='Cloud', remote_source='rclone',
                            remote_context=CopyContext(association))
        page._browse_entry(entry)
        self.assertEqual(self.browser_factory.call_args.args, (RemoteLocation(config, 'Cloud'),))
        self.assertEqual(self.browser_factory.call_args.kwargs, {'package': package})

    def test_leaving_unlock_discards_late_credentials(self):
        from threading import Event
        from features.rclone.credentials import application_session as session
        from features.rclone.remote.desktop.browser import RemoteLocation
        from features.rclone.credentials.desktop.workspace_unlock import WorkspaceUnlockView
        self.browser_patcher.stop()
        config, package = self.root / 'remote.session', self.root / 'remote.zip'
        self.make_package(package)
        session.remember(config, {'Remote': {'type': 'alias'}}, package_path=package)
        session.forget(config)
        self.addCleanup(session.forget, config)
        entered, release = Event(), Event()
        self.addCleanup(release.set)
        def read(*args):
            entered.set()
            release.wait(5)
            return {'Remote': {'type': 'alias'}}
        page = self.page()
        page.show()
        with patch('features.rclone.credentials.application_session.read_package', side_effect=read), patch(
                'features.rclone.localcrypt.desktop.views.ensure_session', side_effect=AssertionError('Popup requested')):
            from features.rclone.remote.desktop.browser import open_remote
            view = open_remote(config, 'Remote', page, package=package)
            self.assertIsInstance(view, WorkspaceUnlockView)
            self.assertTrue(page.panes.docks[1].isHidden())
            view.password.setText('password')
            view.submit()
            self.until(entered.is_set)
            page._clear_browser('Select a folder')
            self.assertFalse(page.panes.docks[1].isHidden())
            self.assertIn(view, page._retired_browsers)
            self.assertIsNone(page._browser_view)
            release.set()
            self.until(lambda: not page._retired_browsers)
        self.assertIsNone(session.credentials(config))
        self.assertIs(page.browser_stack.currentWidget(), page.browser_notice)

    def test_hidden_page_does_not_open_or_unlock_a_browser(self):
        self.local_folders = [self.folder('Workspace')]
        page = self.page()
        self.select_first(page)
        self.browser_factory.assert_not_called()
        page.show()
        self.app.processEvents()
        self.browser_factory.assert_called_once_with(self.local_folders[0].path)

    def test_remote_browse_failure_keeps_action_scope_without_local_fallback(self):
        local = self.folder('Shared')
        self.local_folders = [local]
        self.remote(['Shared'], 'profile')
        page = self.page()
        page.show()
        self.app.processEvents()
        self.browser_factory.reset_mock()
        self.browser_factory.side_effect = OSError('Connection unavailable')
        page.source_tabs.setCurrentIndex(self.tab(page, 'Cloud'))
        self.wait(page)
        entry = next(entry for entry in self.entries(page) if entry.remote_context == Path('profile'))
        page.folder_tree.setCurrentItem(page._entry_items[page._entry_key(entry)])
        from features.rclone.remote.desktop.browser import RemoteLocation
        self.assertTrue(all(isinstance(call.args[0], RemoteLocation)
                            for call in self.browser_factory.call_args_list))
        self.assertIn('Connection unavailable', page.browser_notice.text())
        self.assertIsNone(page._browser_view)
        self.assertEqual(page.selected_entry_name, 'Shared')
        self.assertEqual(page._selected_entry_key[2], 'profile')

    def test_local_rclone_credentials_filter_copies_and_panel_controls(self):
        one = self.folder('One')
        two = self.folder('Two')
        self.local_folders = [one, two]
        self.remote(['One'], 'one', feature='rclone')
        self.remote(['Two'], 'two', feature='rclone')
        page = self.page()
        page.show()
        self.app.processEvents()
        self.assertEqual(page.credential_combo.currentText(), 'All')
        self.assertEqual({entry.name for entry in self.entries(page)}, {'One', 'Two'})
        page.credential_combo.setCurrentIndex(1)
        self.assertEqual([entry.name for entry in self.entries(page)], ['One'])
        page.refresh()
        self.wait(page)
        self.assertEqual(page.credential_combo.currentData(), Path('one'))
        self.assertEqual([entry.name for entry in self.entries(page)], ['One'])
        self.assertIs(page.rclone_credentials_button.parentWidget(), page.credential_combo.parentWidget())
        self.assertTrue(page.rclone_credentials_button.isVisible())
        with patch('desktop.settings.window.open_settings') as opened:
            page.rclone_credentials_button.click()
            opened.assert_called_once()
        page.local_source_tabs.setCurrentIndex(0)
        self.assertTrue(page.credential_combo.isHidden())
        self.assertTrue(page.rclone_credentials_button.isHidden())
        page.source_tabs.setCurrentIndex(self.tab(page, 'Cloud'))
        self.wait(page)
        self.assertTrue(page.local_source_tabs.isHidden())
        self.assertTrue(page.rclone_credentials_button.isVisible())
        self.assertEqual(page.credential_combo.currentText(), 'All')
        page.source_tabs.setCurrentIndex(self.tab(page, 'Server'))
        self.wait(page)
        self.assertTrue(page.credential_combo.isHidden())
        self.assertTrue(page.rclone_credentials_button.isHidden())
        self.assertTrue(page.add_server_button.isVisible())
        self.assertTrue(page.add_server_button.isEnabled())
        self.assertTrue(page.refresh_button.isVisible())
        self.assertFalse(page.server_actions_button.isEnabled())
        self.assertIn('Add server', page.browser_notice.text())

    def test_home_server_uses_explicit_package_identity(self):
        self.remote(['CloudFolder'], 'ordinary')
        self.remote(['Share'], 'Network shares.session', feature='rclone')
        page = self.page()
        self.assertEqual([page.source_tabs.tabText(i) for i in range(3)], ['Local', 'Cloud', 'Server'])
        page.source_tabs.setCurrentIndex(self.tab(page, 'Server'))
        self.wait(page)
        self.assertEqual([entry.name for entry in self.entries(page)], ['Share'])
        page.source_tabs.setCurrentIndex(self.tab(page, 'Cloud'))
        self.wait(page)
        self.assertEqual([entry.name for entry in self.entries(page)], ['CloudFolder'])

    def test_managed_server_stays_visible_when_locked_and_never_matches_a_local_copy(self):
        import json
        from features.rclone.smb import desktop_servers as desktop_smb
        from features.rclone.smb.desktop.connection import ServerReconnectView

        self.enterContext(patch.object(desktop_smb, 'application_root', return_value=self.root))
        self.browser_patcher.stop()
        record = desktop_smb.ServerRecord.new('Legacy-Fixture')
        record.path.parent.mkdir(parents=True)
        record.path.write_text(json.dumps({'schema': 1, 'name': record.name, 'encrypted': ''}))
        self.local_folders = [self.folder(record.name)]
        self.remote([record.name], str(record.context), feature='rclone')
        page = self.page()
        page.show()
        page.source_tabs.setCurrentIndex(self.tab(page, 'Server'))
        self.wait(page)
        entry, = self.entries(page)
        self.assertEqual(entry.remote_context, record.context)
        self.assertIsNone(entry.local)
        self.select_first(page)
        self.assertIsInstance(page._browser_view, ServerReconnectView)
        page._populate_server_menu()
        self.assertEqual([action.text() for action in page.server_menu.actions()],
                         ['Reconnect…', 'Forget connection…'])

    def test_local_account_copies_become_cloud_destinations_only_after_loading(self):
        from types import SimpleNamespace
        from features.rclone.credentials import application_session as session
        from features.rclone.declaration import CopyContext
        from features.rclone.localcrypt.backend import LocalCryptFolder
        local = self.folder('Shared')
        private_path = self.root / 'private-copy'
        private_path.mkdir()
        config, package = self.root / 'keys.session', self.root / 'keys.zip'
        self.make_package(package)
        self.addCleanup(session.forget, config)
        plain = SimpleNamespace(data=local.path, remote='Shared', context=config, package=package)
        private = SimpleNamespace(data=private_path, remote='Shared', context=config, package=package)
        crypt = LocalCryptFolder(private)
        def sources():
            rows = [RemoteFolderSource('keys — Local', lambda: ['Shared'], context=CopyContext(plain),
                                       get_local_folders=lambda: [local]),
                    RemoteFolderSource('keys — LocalCrypt', lambda: ['Shared'], context=CopyContext(private),
                                       get_local_folders=lambda: [crypt])]
            if session.names(config) is not None:
                rows.insert(0, RemoteFolderSource('keys (session)', lambda: session.names(config),
                                                  context=config, get_local_folders=lambda: [local]))
            return rows
        self.remotes.append(RegisteredContribution('rclone', 'rclone',
            RemoteFolderSourceContribution('rclone', sources)))
        page = self.page()
        page.source_tabs.setCurrentIndex(self.tab(page, 'Cloud'))
        self.wait(page)
        self.assertEqual(self.entries(page), [])
        session.remember(config, {'Shared': {'type': 'crypt'}, 'Additional': {'type': 'drive'}}, package_path=package)
        page.refresh()
        self.wait(page)
        self.assertEqual([entry.name for entry in self.entries(page)], ['Additional', 'Shared'])
        session.forget(config)
        page.refresh()
        self.wait(page)
        self.assertEqual(self.entries(page), [])
        page.source_tabs.setCurrentIndex(self.tab(page, 'Local'))
        self.wait(page)
        self.assertEqual({entry.local.path for entry in self.entries(page)}, {local.path, private_path})

    def test_unassociated_local_folder_does_not_create_a_cloud_placeholder(self):
        local = self.folder('Unassociated')
        self.local_folders = [local]
        config = self.root / 'loaded.conf'
        config.write_text('[Other]\ntype=local\n')
        self.remotes.append(RegisteredContribution('rclone', 'rclone', RemoteFolderSourceContribution(
            'rclone', lambda: [RemoteFolderSource('loaded', lambda: ['Other'], context=config,
                                                get_local_folders=lambda: [local])])))
        page = self.page()
        page.source_tabs.setCurrentIndex(self.tab(page, 'Cloud'))
        self.wait(page)
        self.assertEqual([entry.name for entry in self.entries(page)], ['Other'])
        self.assertNotIn('Credentials required', [page.credential_combo.itemText(i)
                                                for i in range(page.credential_combo.count())])
        page.source_tabs.setCurrentIndex(self.tab(page, 'Local'))
        self.wait(page)
        self.assertIn(local.path, {entry.local.path for entry in self.entries(page)})

    def test_remote_with_default_local_matching_has_no_duplicate_placeholder(self):
        self.local_folders = [self.folder('Shared')]
        self.remote(['Shared'], 'account.conf', feature='rclone')
        page = self.page()
        page.source_tabs.setCurrentIndex(self.tab(page, 'Cloud'))
        self.wait(page)
        self.assertEqual([entry.name for entry in self.entries(page)], ['Shared'])
        self.assertEqual(page.credential_combo.count(), 2)

    def test_real_credential_zip_unlock_browses_remote_contents_in_workspaces(self):
        from types import SimpleNamespace
        from commonUtils.archives.zip_access import open_archive
        from features.rclone.remote import executable
        from features.rclone.credentials import application_session as session
        from features.rclone.declaration import CopyContext
        binary = executable.get_rclone_path()
        if not binary.is_file():
            self.skipTest('Pinned rclone is not installed')
        self.browser_patcher.stop()
        local = self.folder('Workspace')
        cloud = self.root / 'remote' / 'Workspace'
        cloud.mkdir(parents=True)
        (cloud / 'remote-note.txt').write_text('Synthetic remote data')
        (local.path / 'local-note.txt').write_text('Local copy must not be browsed as Cloud')
        config, package = self.root / 'account.session', self.root / 'account.zip'
        self.addCleanup(session.forget, config)
        with open_archive(package, 'w', password='synthetic-password') as archive:
            archive.writestr('Workspace.txt', f'[Workspace]\ntype=alias\nremote={cloud}\n')
            archive.writestr('Additional.txt', f'[Additional]\ntype=alias\nremote={cloud}\n')
        association = SimpleNamespace(data=local.path, remote='Workspace', context=config, package=package)
        def sources():
            if session.names(config) is not None:
                return [RemoteFolderSource('account (session)', lambda: session.names(config),
                    context=config, get_local_folders=lambda: [local])]
            return [RemoteFolderSource('account — Local', lambda: ['Workspace'],
                context=CopyContext(association), get_local_folders=lambda: [local])]
        self.remotes.append(RegisteredContribution('rclone', 'rclone', RemoteFolderSourceContribution('rclone', sources)))
        values = session.read_package(package, 'synthetic-password')
        session.remember(config, values, package_path=package)
        with patch.object(executable, 'ensure_rclone', return_value=binary):
            page = self.page()
            page.resize(1100, 800)
            page.show()
            page.source_tabs.setCurrentIndex(self.tab(page, 'Cloud'))
            self.wait(page)
            entry = next(entry for entry in self.entries(page) if entry.name == 'Workspace')
            page.folder_tree.setCurrentItem(page._entry_items[page._entry_key(entry)])
            self.wait(page)
            view = page._browser_view
            self.assertIsNotNone(view)
            browser = view.file_browser
            self.until(lambda: not browser.busy)
            tree = browser.model.tree
            labels = {tree.entries[key].label for key in tree.children[tree.root]}
            self.assertEqual(labels, {'remote-note.txt'})
            self.assertEqual(view.provider.config_path, config)
            self.assertEqual(view.provider.remote, 'Workspace')
            self.assertEqual(page.selected_entry_name, 'Workspace')
            self.assertEqual([entry.name for entry in self.entries(page)], ['Additional', 'Workspace'])
            self.assertFalse(config.exists())
            self.assertEqual(sorted(cloud.iterdir()), [cloud / 'remote-note.txt'])

    def test_actions_are_below_sources_and_files_uses_full_height(self):
        self.local_folders = [self.folder('Project')]
        page = self.page()
        self.select_first(page)
        self.wait(page)
        page.resize(1100, 800)
        page.show()
        self.app.processEvents()
        files, actions, sources = page.panes.docks
        self.assertLess(sources.geometry().bottom(), actions.geometry().top())
        self.assertLess(actions.geometry().right(), files.geometry().left())
        self.assertLessEqual(files.geometry().top(), sources.geometry().top())
        self.assertGreaterEqual(files.geometry().bottom(), actions.geometry().bottom())
        before = sources.height()
        page.panes.resizeDocks([sources, actions], [250, 450], qt.Qt.Orientation.Vertical)
        self.app.processEvents()
        self.assertLess(sources.height(), before)
        self.assertGreater(page.folder_tree.height(), 0)
        self.assertGreater(actions.height(), 0)

    def test_info_and_actions_are_separate_and_controls_are_beside_credentials(self):
        self.local_folders = [self.folder('One'), self.folder('Two')]
        page = self.page()
        page.resize(1100, 800)
        page.show()
        self.app.processEvents()
        files, actions, sources = page.panes.docks
        self.assertIs(page.details_tabs.currentWidget(), page.detail_scroll)
        self.assertEqual([page.details_tabs.tabText(i) for i in range(2)], ['Info', 'Actions'])
        self.assertEqual(page.refresh_button.text(), '')
        self.assertFalse(page.refresh_button.icon().isNull())
        self.assertEqual(page.refresh_button.accessibleName(), 'Refresh folders')
        button_position = page.refresh_button.mapTo(sources.widget(), qt.QPoint(0, 0))
        self.assertIs(page.refresh_button.parentWidget(), page.credential_combo.parentWidget())
        self.assertIs(page.folder_tree.parentWidget(), page.folder_list_panel)
        combo_position = page.credential_combo.mapTo(sources.widget(), qt.QPoint(0, 0))
        plus_position = page.rclone_credentials_button.mapTo(sources.widget(), qt.QPoint(0, 0))
        self.assertGreaterEqual(plus_position.x(), combo_position.x() + page.credential_combo.width())
        self.assertGreaterEqual(button_position.x(), plus_position.x() + page.rclone_credentials_button.width())
        self.assertLess(abs(button_position.y() - combo_position.y()), page.credential_combo.height())
        for entry in self.entries(page):
            page.folder_tree.setCurrentItem(page._entry_items[page._entry_key(entry)])
            self.wait(page)
            self.assertIn(str(entry.local.path), [label.text() for label in
                          page.info_scroll.widget().findChildren(qt.QLabel)] + [field.text() for field in page.info_scroll.widget().findChildren(qt.QLineEdit)])
            self.assertFalse(page.info_scroll.widget().findChildren(qt.QPushButton))
            self.assertNotIn('General', [group.title() for group in
                             page.detail_scroll.widget().findChildren(qt.QGroupBox)])
            page.details_tabs.setCurrentWidget(page.info_scroll)
        page._show_empty_state('Select a folder')
        self.assertNotIn(str(entry.local.path), [label.text() for label in
                         page.info_scroll.widget().findChildren(qt.QLabel)])

    def test_busy_browser_is_retained_until_idle_and_panes_can_unlock(self):
        self.local_folders = [self.folder('One'), self.folder('Two')]
        page = self.page()
        page.show()
        self.app.processEvents()
        self.select_first(page)
        old = page._browser_view
        old.prepare_close = Mock(return_value=False)
        second = next(entry for entry in self.entries(page) if entry.name == 'Two')
        page.folder_tree.setCurrentItem(page._entry_items[page._entry_key(second)])
        self.assertIn(old, page._retired_browsers)
        self.assertIsNot(old, page._browser_view)
        old.prepare_close.return_value = True
        old.idle.emit()
        self.assertNotIn(old, page._retired_browsers)
        self.assertTrue(page.panes.locked)
        for dock in page.panes.docks:
            self.assertEqual(dock.features(), qt.QDockWidget.DockWidgetFeature.NoDockWidgetFeatures)
        page.panes.set_locked(False)
        for dock in page.panes.docks:
            self.assertTrue(dock.features() & qt.QDockWidget.DockWidgetFeature.DockWidgetFloatable)
            self.assertFalse(dock.features() & qt.QDockWidget.DockWidgetFeature.DockWidgetClosable)

    def test_real_embedded_browser_navigation_does_not_change_actions_root(self):
        self.browser_patcher.stop()
        root = self.folder('Workspace')
        child = root.path / 'child'
        child.mkdir()
        (child / 'note.txt').write_text('hello')
        self.local_folders = [root]
        page = self.page()
        page.resize(1250, 750)
        page.show()
        self.select_first(page)
        browser = page._browser_view.file_browser
        self.assertFalse(browser.preview_toggle.isChecked())
        self.assertTrue(browser.preview_panel.isHidden())
        browser.preview_toggle.setChecked(True)
        browser.navigate(child)
        self.until(lambda: browser.navigation.directory == child)
        self.assertEqual(page.selected_entry_name, 'Workspace')
        self.assertEqual(page._selected_entry_key[-1], str(root.path))
        self.assertIn(str(root.path), [label.text() for label in page.info_scroll.widget().findChildren(qt.QLabel)] + [field.text() for field in page.info_scroll.widget().findChildren(qt.QLineEdit)])
        self.assertIs(page.browser_stack.currentWidget(), page._browser_view)
        self.assertTrue(all(dock.width() >= dock.minimumWidth() for dock in page.panes.docks))
        # Refresh keeps the browsed child and retained view for the same workspace.
        view = page._browser_view
        page.refresh()
        self.wait(page)
        self.assertIs(page._browser_view, view)
        self.assertEqual(browser.navigation.directory, child)

    def test_private_folder_keeps_rclone_tools_without_local_detectors(self):
        from types import SimpleNamespace
        from feature_registry.contributions import FolderFeatureContribution
        from features.rclone.localcrypt.backend import LocalCryptFolder
        from features.rclone.declaration import declare as rclone_declaration
        from services.folders.managed_folders import FolderEntry
        from features.reading.subfeatures.calibre import declaration as calibre
        from features.notes_library.subfeatures.obsidian_compat.vaults import folder_actions as vault_actions
        from features.minecraft import declaration as minecraft
        local_detector = Mock(side_effect=AssertionError('Private copy reached local-only detector'))
        local_only = FolderFeatureContribution('Local only', local_detector, lambda entry: [])
        tools = [RegisteredContribution('local', 'Local', local_only)]
        for module in (calibre, minecraft):
            feature = module.declare()
            tools.extend(RegisteredContribution(feature.id, feature.label, tool) for tool in feature.folder_features)
        tools.append(RegisteredContribution('notes_library', 'Notes Library', vault_actions.folder_feature()))
        rclone_tool = rclone_declaration().folder_features[0]
        tools.append(RegisteredContribution('rclone', 'rclone', rclone_tool))
        from features.rclone.credentials import application_session as session
        config, package = self.root / 'keys.session', self.root / 'keys.zip'
        self.make_package(package)
        session.remember(config, {'Legacy': {'type': 'crypt'}}, package_path=package)
        self.addCleanup(session.forget, config)
        connection = SimpleNamespace(data=self.root / 'ciphertext', remote='Legacy', package=package, context=config)
        entry = FolderEntry('Legacy', local=LocalCryptFolder(connection), remote_name='Legacy',
                            remote_source='rclone', remote_context=self.root / 'keys.session')
        with patch('feature_registry.application.registry.get_folder_features', return_value=tools):
            page = self.page()
            page._show_entry(entry)
            self.wait(page)
        local_detector.assert_not_called()
        self.assertTrue(page._tools_status.isHidden())
        labels = {button.text() for button in page.detail_scroll.widget().findChildren(qt.QPushButton)}
        self.assertTrue({'Push…', 'Pull'}.issubset(labels), labels)
        for removed in ('Browse encrypted copy', 'Browse in Logistics', 'Open Folder', 'Browse'):
            self.assertNotIn(removed, labels)
        # Ordinary local entries still go through availability detection.
        local_detector.side_effect = None
        local_detector.return_value = False
        page._show_entry(FolderEntry('Local', local=self.folder('Local')))
        self.wait(page)
        local_detector.assert_called_once()

    def test_source_switch_refreshes_but_show_and_credential_selection_do_not(self):
        read_names = self.remote(['Shared', 'Remote-Only'], 'profile')
        self.local_folders = [self.folder('Local'), self.folder('Shared')]
        page = self.page()
        page.show()
        self.app.processEvents()
        self.assertTrue(page.source_tabs.isVisible())
        self.assertGreater(page.source_tabs.height(), 0)
        read_names.assert_called_once_with()
        page.source_tabs.setCurrentIndex(self.tab(page, 'Cloud'))
        self.wait(page)
        self.assertEqual(read_names.call_count, 2)
        page.credential_combo.setCurrentIndex(1)
        page.credential_combo.setCurrentIndex(0)
        self.assertEqual(read_names.call_count, 2)
        page.refresh()
        self.wait(page)
        self.assertEqual(read_names.call_count, 3)
        self.assertEqual({entry.name for entry in self.entries(page)}, {'Shared', 'Remote-Only'})
        page.close()

    def test_remote_tab_recovers_empty_snapshot_and_retries_failed_refresh(self):
        from threading import Event
        self.local_folders = [self.folder('Local')]
        read_names = self.remote([], 'profile')
        page = self.page()
        entered, release = Event(), Event()
        def names():
            entered.set()
            release.wait(5)
            return ['Restored']
        read_names.side_effect = names
        self.addCleanup(release.set)
        page.resize(1250, 750)
        page.show()
        self.app.processEvents()
        panes_geometry = page.panes.geometry()
        page.source_tabs.setCurrentIndex(self.tab(page, 'Cloud'))
        self.until(entered.is_set)
        self.assertTrue(page.discovery.busy)
        self.assertEqual(page.panes.geometry(), panes_geometry)
        release.set()
        self.wait(page)
        self.assertEqual(page.panes.geometry(), panes_geometry)
        self.assertEqual([entry.name for entry in self.entries(page)], ['Restored'])
        read_names.side_effect = OSError('temporarily unavailable')
        page.refresh_button.click()
        self.wait(page)
        self.assertEqual([entry.name for entry in self.entries(page)], ['Restored'])
        self.assertIn('temporarily unavailable', page.discovery.message.text())
        read_names.side_effect = None
        read_names.return_value = ['Recovered']
        page.refresh_button.click()
        self.wait(page)
        self.assertEqual([entry.name for entry in self.entries(page)], ['Recovered'])

    def test_main_window_first_display_reads_sources_once_and_returning_refreshes(self):
        read_names = self.remote(['Remote'], 'profile')
        with patch('feature_registry.application.registry.get_pages', return_value=[]), patch(
                'feature_registry.application.registry.get_debug_actions', return_value=[]):
            window = MainWindow()
            self.addCleanup(window.dlg.deleteLater)
            self.addCleanup(window.tabs.widget(0).file_browser.shutdown)
            window.dlg.show()
            self.wait(window._core_pages[1][2])
            read_names.assert_called_once_with()
            known_index = next(index for index in range(window.tabs.count())
                               if window.tabs.tabText(index) == 'Workspaces')
            self.assertEqual(window.tabs.tabText(0), 'File Browser')
            window.launch_stack.setCurrentWidget(window.hub)
            window.tabs.setCurrentIndex(known_index)
            page = window.tabs.widget(known_index)
            self.wait(page)
            self.assertGreater(page.source_tabs.height(), 0)
            self.assertEqual(read_names.call_count, 2)
            window.tabs.setCurrentIndex(0)
            window.tabs.setCurrentIndex(known_index)
            self.wait(page)
            self.assertEqual(read_names.call_count, 3)
            window.dlg.close()

    def test_returning_from_open_notes_library_refreshes_workspaces_once(self):
        from PySide6.QtTest import QTest
        from features.notes_library import register

        vault = self.folder('Vault')
        (vault.path / '.obsidian').mkdir()
        (vault.path / 'Welcome.md').write_text('# Welcome')
        self.local_folders = [vault]
        feature = register()
        notes = RegisteredContribution(feature.id, feature.label, feature.pages[0])
        tool = RegisteredContribution(feature.id, feature.label, feature.folder_features[0])
        with (patch('feature_registry.application.registry.get_pages', return_value=[notes]),
              patch('feature_registry.application.registry.get_folder_features', return_value=[tool]),
              patch('feature_registry.application.registry.is_feature_enabled', return_value=True)):
            window = MainWindow()
            self.addCleanup(window.dlg.deleteLater)
            self.addCleanup(window.tabs.widget(0).file_browser.shutdown)
            window.dlg.show()
            page = window.sidebar.pages['hub']
            self.wait(page)
            window._destination_changed(page)
            self.wait(page)
            self.select_first(page)
            self.wait(page)
            button = next(button for button in page.detail_scroll.findChildren(qt.QPushButton)
                          if button.text() == 'Open as Notes Library')
            QTest.mouseClick(button, qt.Qt.MouseButton.LeftButton)
            notes_page = window._feature_pages[feature.id, feature.pages[0].page_id]
            self.assertIs(window.tabs.currentWidget(), notes_page)
            library = next(iter(notes_page.records))
            self.until(lambda: library.library is not None and not library.progress.busy)

            with patch.object(page, 'refresh', wraps=page.refresh) as refresh:
                QTest.mouseClick(window.sidebar.buttons['hub'], qt.Qt.MouseButton.LeftButton)
                self.until(lambda: not page.discovery.busy or refresh.call_count > 1)
                self.app.processEvents()
                refresh.assert_called_once_with()
                self.assertFalse(page.discovery.busy)
                self.assertTrue(page.discovery.isHidden())
                self.assertEqual(page.selected_entry_name, vault.name)
                QTest.mouseClick(window.sidebar.buttons['browser'], qt.Qt.MouseButton.LeftButton)
                self.assertIs(window.tabs.currentWidget(), window.sidebar.pages['browser'])
            window.dlg.close()

    def test_excluded_remote_does_not_hide_its_local_folder(self):
        self.local_folders = [self.folder('Hidden')]
        self.settings['excluded_remote_names'] = ['Hidden']
        self.remote(['Hidden'], 'profile')
        page = self.page()
        page.source_tabs.setCurrentIndex(self.tab(page, 'Local'))
        self.assertEqual([entry.name for entry in self.entries(page)], ['Hidden'])
        self.assertTrue(self.entries(page)[0].has_local)
        self.assertFalse(self.entries(page)[0].has_remote)

    def test_shared_remote_name_appears_once_and_credential_filter_still_selects_it(self):
        self.remote(['Shared'], 'one')
        self.remote(['Shared'], 'two')
        page = self.page()
        page.source_tabs.setCurrentIndex(self.tab(page, 'Cloud'))
        self.wait(page)
        self.assertEqual(len(page._entry_items), 1)
        item = next(iter(page._entry_items.values()))
        self.assertEqual(item.text(0), 'Shared')
        page.credential_combo.setCurrentIndex(2)
        self.assertEqual(len(page._entry_items), 1)
        self.assertEqual(self.entries(page)[0].remote_context, Path('two'))

    def test_equal_source_labels_keep_credentials_and_selection_distinct(self):
        self.remote(['One'], 'one', feature='one', label='Same')
        self.remote(['Two'], 'two', feature='two', label='Same')
        page = self.page()
        page.source_tabs.setCurrentIndex(self.tab(page, 'Cloud'))
        self.wait(page)
        page.credential_combo.setCurrentIndex(2)
        page.refresh()
        self.wait(page)
        self.assertEqual(page.credential_combo.currentData(), Path('two'))
        self.assertEqual([entry.name for entry in self.entries(page)], ['Two'])

    def test_removed_credential_returns_to_all_in_the_same_category(self):
        self.remote(['One'], 'one', feature='one', label='One')
        self.remote(['Two'], 'two', feature='two', label='Two')
        page = self.page()
        page.source_tabs.setCurrentIndex(self.tab(page, 'Cloud'))
        self.wait(page)
        page.credential_combo.setCurrentIndex(1)
        self.remotes.pop(0)
        page.refresh()
        self.wait(page)
        self.assertEqual(page.source_tabs.tabText(page.source_tabs.currentIndex()), 'Cloud')
        self.assertIsNone(page.credential_combo.currentData())
        self.assertEqual([entry.name for entry in self.entries(page)], ['Two'])

    def test_dedicated_local_sources_keep_same_named_paths_separate(self):
        one = self.folder('Shared', 'one')
        two = self.folder('Shared', 'two')
        for folder in (one, two):
            source = LocalFolderSource(folder.path.parent.name, Mock(return_value=[folder]))
            contribution = LocalFolderSourceContribution('Dedicated', Mock(return_value=[source]))
            self.locals.append(RegisteredContribution('local', 'Local', contribution))
        page = self.page()
        page.local_source_tabs.setCurrentIndex(2)
        self.assertEqual({entry.local.path for entry in self.entries(page)}, {one.path, two.path})
        self.assertEqual(len(page._entry_items), 2)

    def test_refresh_without_sources_shows_empty_state(self):
        page = self.page()
        self.assertFalse(page._entry_items)
        self.assertIsNone(page.selected_entry_name)
        self.assertIsNotNone(page.detail_scroll.widget())

    def test_sources_added_after_first_display_become_visible_on_refresh(self):
        page = self.page()
        page.show()
        self.app.processEvents()
        self.assertTrue(page.source_tabs.isVisible())
        self.remote(['New'], 'profile')
        page.refresh()
        self.wait(page)
        self.app.processEvents()
        self.assertTrue(page.source_tabs.isVisible())
        self.assertGreater(page.source_tabs.height(), 0)
        page.source_tabs.setCurrentIndex(self.tab(page, 'Cloud'))
        self.wait(page)
        self.assertEqual([entry.name for entry in self.entries(page)], ['New'])
        page.close()

    def test_refresh_restores_signal_state_even_if_tab_rebuild_fails(self):
        self.local_folders = [self.folder('Local')]
        page = self.page()
        for originally_blocked in (False, True):
            with self.subTest(originally_blocked=originally_blocked):
                page.source_tabs.blockSignals(originally_blocked)
                with patch.object(page, '_rebuild_source_tabs', side_effect=ValueError('bad source')):
                    with self.assertRaisesRegex(ValueError, 'bad source'):
                        page._apply_sources(discover_folder_sources())
                self.assertEqual(page.source_tabs.signalsBlocked(), originally_blocked)
        page.source_tabs.blockSignals(False)

    def test_credential_refresh_preserves_existing_signal_block(self):
        self.remote(['Remote'], 'profile')
        page = self.page()
        page.credential_combo.blockSignals(True)
        page._refresh_credentials()
        self.assertTrue(page.credential_combo.signalsBlocked())
        page.credential_combo.blockSignals(False)

    def test_folder_names_are_plain_text_in_the_details(self):
        name = '<b>Folder</b>'.replace('/', '_')
        if os.name == 'nt':
            name = name.replace('<', '&lt;').replace('>', '&gt;')
        self.local_folders = [self.folder(name)]
        page = self.page()
        self.select_first(page)
        titles = [label for label in page.detail_scroll.widget().findChildren(qt.QLabel)
                  if label.text() == self.local_folders[0].name]
        self.assertTrue(titles)
        self.assertTrue(all(label.textFormat() == qt.Qt.TextFormat.PlainText for label in titles))


    def test_source_column_opens_at_the_local_source_row_width(self):
        from ui_toolkit.qt.pane_widths import pane_width_store
        pane_width_store().save('workspaces.sources', None)
        self.addCleanup(lambda: pane_width_store().save('workspaces.sources', None))
        page = self.page()
        page.resize(1200, 800)
        page.show()
        dock = page.panes.docks[2]
        row = page.local_source_tabs.sizeHint().width()
        self.until(lambda: dock.width() == page.sources_width.natural())
        self.assertGreaterEqual(dock.width(), row)
        self.assertLessEqual(dock.width(), row + 40)
        for width in (1900, 1300):
            page.resize(width, 800)
            self.until(lambda: dock.width() == page.sources_width.natural())
        page.source_tabs.setCurrentIndex(self.tab(page, 'Cloud'))
        self.wait(page)
        self.app.processEvents()
        self.assertEqual(dock.width(), page.sources_width.natural(), 'The same width for every source')
        # A dragged width stays in pixels as the window changes, and is remembered.
        page.sources_width.set_user_width(row + 120)
        for width in (1900, 1250):
            page.resize(width, 800)
            self.until(lambda: dock.width() == row + 120)
        self.assertEqual(pane_width_store().load('workspaces.sources'), row + 120)

    def test_server_remarkable_tab_shows_the_tablet_browser(self):
        from unittest.mock import patch
        from feature_registry.application import registry
        with patch.object(registry, 'is_feature_enabled', side_effect=lambda name: name == 'notebooks'):
            page = self.page()
        page.show()
        page.source_tabs.setCurrentIndex(self.tab(page, 'Server'))
        self.wait(page)
        tabs = page.server_source_tabs
        self.assertTrue(tabs.isVisible())
        self.assertEqual([tabs.tabText(i) for i in range(tabs.count())], ['Computer', 'reMarkable'])
        self.assertTrue(page.add_server_button.isVisible())
        page.resize(1200, 900)
        tabs.setCurrentIndex(1)
        self.app.processEvents()
        self.assertIs(page.browser_stack.currentWidget(), page.tablet_panel)
        # With the folder list hidden, the source tabs keep their natural height
        # and stay at the top rather than spreading over the freed column.
        for bar in (page.source_tabs, tabs):
            self.assertLessEqual(bar.height(), bar.sizeHint().height() + 2)
        self.assertLess(tabs.mapTo(page, qt.QPoint(0, 0)).y(), page.source_tabs.height() * 3)
        self.assertFalse(page.add_server_button.isVisible())
        self.assertFalse(page.folder_list_panel.isVisible())
        self.assertFalse(page.tablet_panel.close_button.isVisible())
        tabs.setCurrentIndex(0)
        self.app.processEvents()
        self.assertIsNot(page.browser_stack.currentWidget(), page.tablet_panel)
        self.assertTrue(page.folder_list_panel.isVisible())
        page.source_tabs.setCurrentIndex(self.tab(page, 'Local'))
        self.wait(page)
        self.assertFalse(tabs.isVisible())
