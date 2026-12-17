"""Repository tabs retain their controls, draft, worker and state while docking."""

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
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
from unittest.mock import patch
from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt
from features.git.desktop.page import GitPage
from features.git.repository.operations import initialize


class GitRepositoryTabsTests(QtTestCase):
    def setUp(self):
        self.app = qt.QApplication.instance() or qt.QApplication([])
        self.temp = TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.first_path = initialize(self.root / 'first').resolve()
        self.second_path = initialize(self.root / 'second').resolve()
        self.page = GitPage(preferences_path=self.root / 'git.json')
        self.page.resize(1250, 800); self.page.show()
        self.addCleanup(self.cleanup_page)

    def cleanup_page(self):
        for dock in self.page.workspace.all_docks:
            dock.widget().changes.message.clear()
        self.page.prepare_close(); self.wait()
        self.page.close(); self.page.deleteLater()
        self.app.sendPostedEvents(None, qt.QEvent.Type.DeferredDelete)

    def wait(self, timeout=10):
        deadline = monotonic() + timeout
        while True:
            self.app.processEvents()
            if not any(dock.widget().busy or dock.widget().file_timer.isActive() or dock.widget()._refresh_pending
                       for dock in self.page.workspace.all_docks):
                break
            self.assertLess(monotonic(), deadline)
            sleep(.005)

    def test_repository_panes_keep_drafts_controls_and_reordered_identity(self):
        first = self.page.open_repository(self.first_path); self.wait()
        first.changes.message.setPlainText('first draft')
        second = self.page.open_repository(self.second_path); self.wait()
        second.changes.message.setPlainText('second draft')
        self.assertEqual(len(self.page.workspace.docks), 2)
        self.assertIs(self.page.open_repository(self.first_path), first)
        second._repositories()
        next(action for action in second.bookmark_menu.actions()
             if action.text() == str(self.first_path)).trigger()
        self.assertEqual(second.path, self.second_path)
        self.assertEqual(len(self.page.workspace.docks), 2)
        self.assertEqual(first.changes.message.toPlainText(), 'first draft')
        dock = next(d for d in self.page.workspace.docks if d.widget() is first)
        dock.setFloating(True); self.wait()
        self.assertIs(dock.widget(), first)
        for title in ('Commit', 'Pull…', 'Push', 'Fetch', 'Branch…', 'View Remote', 'Terminal'):
            self.assertTrue(first.isAncestorOf(first.action_buttons[title]))
        self.assertTrue(first.isAncestorOf(first.action_buttons[
            'Show in Finder' if os.sys.platform == 'darwin' else 'Open Folder']))
        with patch.object(first, '_operation') as first_action, patch.object(second, '_operation') as second_action:
            first.action_buttons['Fetch'].click()
            first_action.assert_called_once(); second_action.assert_not_called()
        self.page.workspace.adopt(dock); self.wait()
        bar = next(bar for bar in self.page.workspace.findChildren(qt.QTabBar)
                   if bar.parent() is self.page.workspace and bar.count() == 2)
        original = [self.page.workspace._tab_dock(bar, i) for i in range(2)]
        self.assertEqual(self.page.workspace.docks, original)
        bar.moveTab(0, 1); self.wait()
        self.assertEqual(self.page.workspace.docks, [original[1], original[0]])
        second_dock = next(d for d in self.page.workspace.docks if d.widget() is second)
        with patch.object(second, '_confirm', return_value=False):
            self.assertFalse(second_dock.close())
        self.assertEqual(second.changes.message.toPlainText(), 'second draft')
        self.assertEqual(first.changes.message.toPlainText(), 'first draft')

    def test_detached_repository_choices_create_in_that_window(self):
        first = self.page.open_repository(self.first_path)
        self.wait()
        dock = self.page.workspace.active_dock
        window = self.page.workspace.detach_dock(dock)
        self.wait()
        menu = window.workspace.request_new_view()
        self.assertTrue(menu.isVisible())
        menu.close()
        first.repository_opener(self.second_path)
        self.wait()
        self.assertEqual(len(window.workspace.docks), 2)
        self.assertEqual(len(self.page.workspace.docks), 0)
        self.assertEqual(window.workspace.active_view.path, self.second_path)
        self.assertIs(first, dock.widget())

    def test_saved_close_action_uses_its_repository_after_return_all(self):
        first = self.page.open_repository(self.first_path)
        self.wait()
        dock = self.page.workspace.active_dock
        window = self.page.workspace.detach_dock(dock)
        second = first.repository_opener(self.second_path)
        self.wait()
        self.assertTrue(window.dock_to_main())
        self.assertIs(self.page.workspace.active_view, second)
        action = next(action for action in first.menu_controls.menus['File'].actions()
                      if action.text() == 'Close Repository Tab')
        action.trigger()
        self.assertNotIn(dock, self.page.workspace.docks)
        self.assertIs(self.page.workspace.active_view, second)

    def test_new_tab_shows_shared_launch_menu_without_toolbar_dropdown(self):
        self.wait()
        view = self.page.workspace.active_view
        with patch.object(view, 'init_dialog') as init:
            menu = self.page.workspace.request_new_view()
            self.assertTrue(menu.isVisible())
            menu.close()
            texts = [action.text() for action in menu.actions()]
            # Same order as the IDE and Notes Library "+": Open, create, Clone, Recent, management.
            self.assertEqual(texts[:4], ['Open Repository…', 'Init Repository…', 'Clone Repository…', 'Recent'])
            self.assertEqual(texts[-3:], ['', 'Manage bookmarks…', 'Git preferences'])
            menu.actions()[1].trigger()
            init.assert_called_once_with()
        self.assertFalse(any(button.text() == '+ Repositories' for button in view.toolbar.findChildren(qt.QToolButton)))

    def test_detached_window_publishes_active_repository_menus(self):
        first = self.page.open_repository(self.first_path); self.wait()
        window = self.page.workspace.detach_dock(self.page.workspace.active_dock); self.wait()
        second = self.page.open_repository(self.second_path, window.workspace); self.wait()
        self.assertEqual(window.menuBar().actions(), second.menuBar().actions())
        first_dock = next(d for d in window.workspace.docks if d.widget() is first)
        first_dock.raise_()
        window.workspace._activate(first_dock); self.wait()
        self.assertEqual(window.menuBar().actions(), first.menuBar().actions())
        with patch.object(first, '_operation') as first_command, patch.object(second, '_operation') as second_command:
            repository = next(a for a in window.menuBar().actions() if a.text() == 'Repository').menu()
            next(a for a in repository.actions() if a.text() == 'Fetch').trigger()
            first_command.assert_called_once()
            second_command.assert_not_called()

    def test_narrow_floating_pane_keeps_actions_in_toolbar_overflow(self):
        view = self.page.open_repository(self.first_path); self.wait()
        dock = self.page.workspace.active_dock
        dock.setFloating(True); dock.resize(640, 600); self.wait()
        # Native font metrics can make the pane's content minimum wider than
        # 640px. Constrain the toolbar itself to exercise its overflow on every OS.
        view.toolbar.setMaximumWidth(min(640, view.toolbar.sizeHint().width() - 40))
        self.wait()
        self.assertLess(view.toolbar.width(), view.toolbar.sizeHint().width())
        extension = view.toolbar.findChild(qt.QToolButton, 'qt_toolbar_ext_button')
        self.assertIsNotNone(extension)
        self.assertTrue(extension.isVisible())
        for title, button in view.action_buttons.items():
            action = button.defaultAction()
            self.assertIsNotNone(action, title)
            self.assertIn(action, view.toolbar.actions())
        view._set_busy(True)
        self.assertTrue(all(not button.defaultAction().isEnabled() for button in view.action_buttons.values()))
        view._set_busy(False)

    def test_background_repository_does_not_block_another_tab_and_close_waits(self):
        first = self.page.open_repository(self.first_path); self.wait()
        started, release = Event(), Event()
        self.addCleanup(release.set)
        def work(runner):
            started.set(); release.wait(5)
        first._job('Held operation', work)
        self.assertTrue(started.wait(2))
        second = self.page.open_repository(self.second_path)
        deadline = monotonic() + 5
        while second.busy:
            self.assertLess(monotonic(), deadline)
            self.app.processEvents(); sleep(.005)
        self.assertIsNotNone(second.snapshot)
        self.assertTrue(first.busy)
        dock = next(d for d in self.page.workspace.docks if d.widget() is first)
        self.assertFalse(dock.close())
        self.assertIn(dock, self.page.workspace.docks)
        self.assertTrue(first.worker.cancel_event.is_set())
        release.set(); self.wait()
        self.app.sendPostedEvents(None, qt.QEvent.Type.DeferredDelete)
        self.assertEqual([d.widget() for d in self.page.workspace.docks], [second])
