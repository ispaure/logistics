"""Project ownership, compact menus, tab geometry and confined editor gestures."""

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
from unittest.mock import patch
from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt
from features.ide.desktop.page import IDEPage
from features.ide.projects.registrations import Project
from features.ide.desktop.workspace import ProjectWorkspace


class IDELayoutTests(QtTestCase):
    def setUp(self):
        self.app = qt.QApplication.instance() or qt.QApplication([])
        self.directory = self.temporary_directory()
        self.root = Path(self.directory.name).resolve()

    def settle(self):
        self.app.processEvents()

    def wait(self, view):
        self.wait_until(lambda: not view.worker and not view.queue, timeout=8,
                        message='IDE layout worker did not finish')

    def wait_closable(self, view):
        # Window activation can queue a debounced disk read before the worker starts.
        self.wait_until(lambda: not (view.disk_pending or view.disk_timer.isActive() or view.close_blockers()),
                        timeout=20,
                        message=lambda: f'IDE project still busy before closing: {view.close_blockers()} '
                                        f'disk_pending={len(view.disk_pending)} disk_timer={view.disk_timer.isActive()} '
                                        f'status={view.status.text()!r}')

    def page(self):
        page = IDEPage(store_path=self.root / 'state.json')
        page.resize(1200, 700)
        page.show()
        return page

    def project(self, page, number, destination=None):
        project = Project(f'Project {number}', str(self.root), autosave='off')
        page.store.projects[project.id] = project
        view = page.open_project(project, destination)
        self.wait(view)
        self.settle()
        return view

    def test_empty_one_two_three_projects_and_local_detached_plus(self):
        page = self.page()
        self.settle()
        self.assertTrue(page.workspace.empty_new_button.isVisible())
        self.assertEqual(page.views, [])
        first = self.project(page, 1)
        dock = page.dock_for(first)
        self.assertGreater(dock.tab_header.height(), 0)
        for number in (2, 3):
            self.project(page, number)
            page.workspace.header_presentation.refresh()
            self.settle()
            bar = next(b for b in page.workspace.findChildren(qt.QTabBar)
                       if b.parent() is page.workspace and b.count() == number)
            widths = [bar.tabRect(i).width() for i in range(number)]
            self.assertTrue(all(76 <= width <= 280 for width in widths))
            self.assertTrue(bar.workspace_plus.isVisible())
            self.assertLess(bar.tabRect(number - 1).right(), bar.workspace_plus.x())
        window = page.workspace.detach_dock(dock)
        self.settle()
        self.assertEqual(dock.tab_header.height(), 0)
        self.assertTrue(dock.local_new_button.isVisible())
        with patch.object(page, 'project_menu', wraps=page.project_menu):
            menu = window.workspace.request_new_view()
            with patch.object(page, 'register_project') as register:
                menu.actions()[0].trigger()
                register.assert_called_once_with(window.workspace)
            menu.close()
        self.project(page, 4, window.workspace)
        self.assertEqual(len(window.workspace.docks), 2)
        self.assertEqual(len(page.workspace.docks), 2)
        elsewhere = page.workspace.active_view
        self.assertIs(page.open_project(elsewhere.project, window.workspace), elsewhere)
        self.assertIs(page.dock_for(elsewhere).workspace, window.workspace)
        self.assertEqual(len(page.views), 4)
        self.assertTrue(page.can_close())
        self.assertTrue(page.prepare_close())

    def test_detached_keyboard_commands_target_file_project_and_origin_window(self):
        from PySide6.QtTest import QTest
        page = self.page()
        attached = self.project(page, 1)
        project = self.project(page, 2)
        first, second = self.root / 'first.py', self.root / 'second.py'
        first.write_text('first')
        second.write_text('second')
        project.open_path(first)
        self.wait(project)
        project.open_path(second)
        self.wait(project)
        dock = page.dock_for(project)
        window = page.workspace.detach_dock(dock)
        window.show()
        window.activateWindow()
        self.app.setActiveWindow(window)
        self.settle()
        editor = project.current
        editor.setFocus()
        self.settle()
        self.assertIs(self.app.focusWidget(), editor)

        with patch.object(window.workspace, 'new_view') as launch:
            binding = window.workspace.new_action.shortcut()[0]
            QTest.keyClick(editor, binding.key(), binding.keyboardModifiers())
            launch.assert_called_once_with(window.workspace)

        binding = qt.QKeySequence(qt.QKeySequence.StandardKey.Close)[0]
        QTest.keyClick(editor, binding.key(), binding.keyboardModifiers())
        self.settle()
        self.assertEqual(project.current.path, first)
        self.assertIs(dock.workspace, window.workspace)

        editor = project.current
        editor.setFocus()
        self.wait_closable(project)
        binding = qt.QKeySequence('Ctrl+Shift+W')[0]
        results, real_close = [], page.close_project
        def recorded_close(*args, **kwargs):
            results.append(real_close(*args, **kwargs))
            return results[-1]
        with patch.object(page, 'close_project', side_effect=recorded_close) as close_project:
            QTest.keyClick(editor, binding.key(), binding.keyboardModifiers())

            def state():
                dock = page.dock_for(project)
                active, focus = self.app.activeWindow(), self.app.focusWidget()
                route = 'none'
                if dock is not None:
                    host = dock.workspace
                    route = (f'phase={getattr(dock, "_close_phase", None)} pending={dock.close_pending} '
                             f'in_close={host._in_close} closing={host._closing} '
                             f'target={type(host._close_target).__name__} '
                             f'can_close_tab={host.can_close_tab(dock)} docks={len(host.docks)} '
                             f'retiring={len(host._retiring)}')
                return (f'Project still docked: close_project calls={close_project.call_count} '
                        f'results={results} route=({route}) '
                        f'dock_visible={dock is not None and dock.isVisible()} '
                        f'active_window_is_detached={active is window} active={type(active).__name__} '
                        f'focus_is_editor={focus is editor} worker={bool(project.worker)} queue={len(project.queue)}')

            self.wait_until(lambda: page.dock_for(project) is None, timeout=20, message=state)
        self.assertIs(page.workspace.active_view, attached)

    def test_project_menu_resolves_dock_each_time_it_runs(self):
        page = self.page()
        project = self.project(page, 1)
        dock = page.dock_for(project)
        action = next(action for action in project.menus['File'].actions() if action.text() == 'Open Project…')
        with patch.object(page, 'register_project') as register:
            for _ in range(2):
                window = page.workspace.detach_dock(dock)
                action.trigger()
                register.assert_called_with(window.workspace)
                self.assertTrue(window.dock_to_main())
                action.trigger()
                register.assert_called_with(page.workspace)
        self.assertIs(page.workspace.active_view, project)
        self.assertTrue(page.prepare_close())

    def test_registered_file_reopens_deepest_project_and_reuses_unsaved_view(self):
        page = self.page()
        nested = self.root / 'nested'
        nested.mkdir()
        path = nested / 'file.py'
        path.write_text('original\n')
        broad = Project('Parent', str(self.root), autosave='off')
        specific = Project('Nested', str(nested), autosave='off')
        page.store.projects = {broad.id: broad, specific.id: specific}
        self.assertFalse(page.open_registered_file(self.root.parent / 'outside.py'))
        self.assertEqual(page.views, [])
        self.assertTrue(page.open_registered_file(path))
        view = page.views[0]
        self.wait(view)
        self.assertIs(view.project, specific)
        document = view.current
        document.setPlainText('unsaved\n')
        self.assertTrue(page.open_registered_file(path))
        self.assertIs(view.current, document)
        self.assertEqual(document.toPlainText(), 'unsaved\n')
        self.assertEqual(len(page.views), 1)
        document.document().setModified(False)
        self.assertTrue(page.close_project(view))
        self.assertTrue(page.open_registered_file(path))
        self.wait(page.views[0])
        self.assertEqual(page.views[0].current.toPlainText(), 'original\n')
        self.assertTrue(page.prepare_close())

    def test_splitter_menus_and_project_close_veto(self):
        page = self.page()
        view = self.project(page, 1)
        path = self.root / 'a.py'
        path.write_text('text\n')
        view.open_path(path)
        self.wait(view)
        view.splitter.setSizes([0, 10000])
        self.settle()
        self.assertGreaterEqual(view.splitter.sizes()[0], view.browser.minimumWidth())
        self.assertFalse(view.splitter.childrenCollapsible())
        self.assertFalse(view.findChildren(qt.QToolBar))
        self.assertEqual([a.text() for a in view.menuBar().actions()], ['File', 'Edit', 'View', 'Navigate', 'Project'])
        # Opening a buffer schedules a debounced disk reread. This fixture is
        # exercising the save prompt rather than the deliberate worker veto.
        self.wait_until(lambda: not (view.disk_pending or view.disk_timer.isActive() or view.worker or view.queue),
                        message='The initial editor disk check did not finish')
        editor = view.current
        from shiboken6 import isValid
        self.addCleanup(lambda: editor.document().setModified(False) if isValid(editor) else None)
        editor.insertPlainText('edited')
        with patch.object(qt.QMessageBox, 'question', return_value=qt.QMessageBox.StandardButton.Cancel) as prompt:
            self.assertFalse(page.close_project(view))
            prompt.assert_called_once()
        self.assertIn(view, page.views)
        self.assertTrue(editor.document().isModified())
        with patch.object(qt.QMessageBox, 'question', return_value=qt.QMessageBox.StandardButton.Discard) as prompt:
            self.assertTrue(page.close_project(view))
            prompt.assert_called_once()
        self.settle()
        self.assertEqual(page.views, [])
        self.assertEqual(path.read_text(), 'text\n')
        self.assertTrue(page.workspace.empty_new_button.isVisible())

    def test_disk_check_vetoes_close_until_idle_then_preserves_the_save_decision(self):
        from threading import Event
        from shiboken6 import isValid
        from features.ide.desktop import disk_changes

        page = self.page()
        view = self.project(page, 1)
        path = self.root / 'a.py'
        path.write_text('original\n')
        view.open_path(path)
        self.wait_until(lambda: not (view.disk_pending or view.disk_timer.isActive() or view.worker or view.queue),
                        message='The initial editor disk check did not finish')
        editor = view.current
        self.addCleanup(lambda: editor.document().setModified(False) if isValid(editor) else None)
        entered, release = Event(), Event()
        read = disk_changes._read_disk_change

        def gated_read(snapshot):
            entered.set()
            if not release.wait(8):
                raise TimeoutError('The disk check was not released')
            return read(snapshot)

        idle = []
        view.idle.connect(lambda: idle.append(view.worker is None and not view.queue))
        with patch.object(disk_changes, '_read_disk_change', gated_read):
            view.external_change(str(editor.path))
            view.disk_timer.stop()
            view.check_external_changes()
            try:
                self.wait_until(entered.is_set)
                editor.insertPlainText('draft')
                with patch.object(qt.QMessageBox, 'question') as prompt:
                    self.assertFalse(page.close_project(view))
                    prompt.assert_not_called()
                self.assertIn(view, page.views)
                self.assertTrue(editor.document().isModified())
            finally:
                release.set()
            self.wait_until(lambda: any(idle), message='The disk worker did not publish idle')

        with patch.object(qt.QMessageBox, 'question', return_value=qt.QMessageBox.StandardButton.Discard) as prompt:
            self.assertTrue(page.close_project(view))
            prompt.assert_called_once()
        self.assertEqual(page.views, [])
        self.assertEqual(path.read_text(), 'original\n')

    def test_group_boundaries_tab_insertion_and_close_preserve_buffers(self):
        view = ProjectWorkspace(Project('test', str(self.root), autosave='off'))
        view.resize(1200, 700)
        view.show()
        for name in ('a.py', 'b.py', 'c.py'):
            path = self.root / name
            path.write_text(name)
            view.open_path(path)
        self.wait(view)
        first = view.groups[0]
        a, b, c = [first.widget(i) for i in range(3)]
        b.insertPlainText('unsaved')
        buffer = b.document()
        view.drop_editor(b, first, 'right')
        view.drop_editor(c, view.groups[-1], 'right')
        self.assertEqual(len(view.groups), 3)
        self.assertFalse(view.drop_editor(a, first, 'left'))
        self.assertIs(b.document(), buffer)
        self.assertTrue(buffer.isModified())
        self.settle()
        bar = view.group_for(b).tabBar()
        self.assertIsNone(bar.target(view.editors.mapToGlobal(qt.QPoint(-20, 100))))
        foreign = qt.QTabWidget()
        self.assertFalse(view.drop_editor(b, foreign))
        self.assertTrue(view.drop_editor(b, first, 'tabs'))
        self.assertEqual(len(view.groups), 2)
        self.assertIs(view.group_for(b), first)
        self.assertIs(b.document(), buffer)
        view.drop_editor(b, first, 'tabs', 0)
        self.assertIs(first.widget(0), b)
        view.activate(view.group_for(c))
        view.close_group()
        self.assertEqual(len(view.groups), 1)
        self.assertEqual(len(view.documents), 3)
        for doc in view.documents.values():
            doc.document().setModified(False)
        view.prepare_close()

    def test_edit_menu_routes_to_active_editor_and_native_publication(self):
        page = self.page()
        one, two = self.project(page, 1), self.project(page, 2)
        for view, name in ((one, 'a.py'), (two, 'b.py')):
            path = self.root / name
            path.write_text(name)
            view.open_path(path)
            self.wait(view)
        two.current.insertPlainText('change')
        undo = next(a for a in two.menus['Edit'].actions() if a.text() == 'Undo')
        undo.trigger()
        self.assertEqual(two.current.toPlainText(), 'b.py')
        self.assertEqual(one.current.toPlainText(), 'a.py')
        from commonUtils.ui.workspaces.workspace_menus import sync_native_menus
        host = qt.QMainWindow()
        with patch('commonUtils.ui.workspaces.workspace_menus.sys.platform', 'darwin'):
            sync_native_menus(host, two)
            self.assertEqual(host.menuBar().actions(), two.menuBar().actions())
            sync_native_menus(host, one)
            self.assertEqual(host.menuBar().actions(), one.menuBar().actions())
        for view in (one, two):
            view.current.document().setModified(False)
        page.can_close()
        page.prepare_close()

    def test_repeated_side_drops_at_three_groups_match_splitter_order(self):
        view = ProjectWorkspace(Project('placement', str(self.root), autosave='off'))
        view.resize(1600, 600)
        view.show()
        for name in ('a.py','b.py','c.py','d.py'):
            path = self.root / name
            path.write_text(name)
            view.open_path(path)
        self.wait(view)
        a,b,c,d = [view.groups[0].widget(i) for i in range(4)]
        view.drop_editor(b,view.groups[0],'right')
        view.drop_editor(c,view.groups[-1],'right')
        b.insertPlainText('unsaved')
        expected = list(view.groups)
        for moving in (b,c):
            for anchor in tuple(expected):
                source = view.group_for(moving)
                if source is anchor:
                    continue
                for side in ('left','right'):
                    previous = expected.copy()
                    expected.remove(source)
                    expected.insert(expected.index(anchor)+(side=='right'),source)
                    self.assertEqual(view.drop_editor(moving,anchor,side), previous != expected)
                    self.settle()
                    self.assertEqual(view.groups,expected)
                    self.assertEqual(view.editors.count(),3)
                    self.assertEqual([view.editors.widget(i) for i in range(3)],expected)
                    self.assertEqual(sorted(expected,key=lambda g:g.x()),expected)
                    self.assertEqual(len(view.groups),3)
                    self.assertTrue(b.document().isModified())
        # Splitting a multi-file source would genuinely need a fourth group.
        self.assertFalse(view.drop_editor(a,view.group_for(b),'left'))
        bar = view.group_for(a).tabBar()
        bar.view = a
        destination = view.group_for(b)
        self.assertIsNone(bar.target(destination.mapToGlobal(qt.QPoint(2,100))))
        bar.cancel_drag()
        # The empty header strip is a tab insertion target, not a split target.
        single = view.group_for(b)
        point = single.mapToGlobal(qt.QPoint(single.width()-3, single.tabBar().height()//2))
        self.assertEqual(bar.target(point)[1],'tabs')
        # Escape cancels an in-progress move even if release is over a valid side.
        bar.view,bar.dragging = a,True
        bar.keyPressEvent(qt.QKeyEvent(qt.QEvent.Type.KeyPress,qt.Qt.Key.Key_Escape,qt.Qt.KeyboardModifier.NoModifier))
        self.assertIsNone(bar.view)
        self.assertFalse(bar.dragging)
        b.document().setModified(False)
        view.prepare_close()

    def test_duplicate_move_retains_destination_caret_scroll_and_dirty_buffer(self):
        view = ProjectWorkspace(Project('Shared views', str(self.root), autosave='off'))
        view.resize(1500, 520)
        view.show()
        path = self.root / 'source.py'
        path.write_text('a line of text\n' * 300)
        view.open_path(path)
        self.wait(view)
        original = view.current
        original.insertPlainText('modified ')
        view.split_right()
        retained = view.current
        try:
            self.assertIsNot(retained, original)
            buffer = original.buffer
            self.assertIs(retained.buffer, buffer)
            view.place_view(original, position=150, scroll=10)
            view.place_view(retained, position=1300, scroll=80)
            expected = retained.textCursor().position(), retained.verticalScrollBar().value()
            self.assertEqual(expected, (1300, 80))
            third = view.add_group()
            self.assertTrue(view.drop_editor(original, third))
            self.settle()
            self.assertIs(third.currentWidget(), original)
            self.assertIs(retained.buffer, original.buffer)
            self.assertEqual((original.textCursor().position(), original.verticalScrollBar().value()), (150, 10))
            self.assertEqual((retained.textCursor().position(), retained.verticalScrollBar().value()), expected)
            with patch.object(view, 'confirm_document', side_effect=AssertionError('Duplicate close prompted')):
                self.assertTrue(view.drop_editor(original, view.group_for(retained)))
            self.settle()
            self.assertIs(view.current, retained)
            self.assertEqual((retained.textCursor().position(), retained.verticalScrollBar().value()), expected)
            self.assertEqual(buffer.views, [retained])
            self.assertIs(view.documents[path], retained)
            self.assertTrue(retained.document().isModified())
            bar = view.active_group.tabBar()
            self.assertEqual(bar.tabToolTip(0), str(path))
            self.assertIn('unsaved', bar.tabButton(0, qt.QTabBar.ButtonPosition.RightSide).accessibleName())
            self.assertFalse(bar.tabIcon(0).isNull())
        finally:
            retained.document().setModified(False)
            view.prepare_close()
            view.close()

    def test_restore_sizes_written_with_old_hidden_preview_panes(self):
        project = Project('old layout', str(self.root), autosave='off')
        project.layout = {'groups': [{}, {}], 'editors': [0, 300, 0, 600]}
        view = ProjectWorkspace(project)
        view.resize(1200,700)
        view.show()
        self.wait(view)
        self.settle()
        self.assertEqual(view.editors.count(),2)
        sizes = view.state()['editors']
        self.assertEqual(len(sizes),2)
        self.assertAlmostEqual(sizes[1]/sizes[0],2,delta=.15)
        view.prepare_close()

    def test_delayed_restore_uses_decoded_checkpoint(self):
        first, second = self.root / 'first.py', self.root / 'second.py'
        for path in (first, second):
            path.write_text('value = 1\n' * 300)
        first_record = {'path': str(first), 'cursor': 5, 'scroll': 20}
        group = {'files': [first_record, {'path': str(second)}], 'active': str(first)}
        layout = {'groups': [group, {}], 'active_group': 0, 'editors': [0, 300, 0, 600]}
        view = ProjectWorkspace(Project('test', str(self.root), autosave='off', layout=layout))
        try:
            self.assertTrue(view.restoring)
            first_record['scroll'] = 90
            group['active'] = str(second)
            layout['active_group'] = 1
            layout['editors'][:] = [600, 300]
            view.resize(1200, 700)
            view.show()
            self.wait(view)
            self.assertIs(view.active_group, view.groups[0])
            self.assertEqual(view.current.path, first)
            self.assertEqual(view.current.textCursor().position(), 5)
            self.assertEqual(view.current.verticalScrollBar().value(), 20)
            left, right = view.editors.sizes()
            self.assertAlmostEqual(right / left, 2, delta=.15)
        finally:
            self.wait(view)
            view.prepare_close()
            view.close()

    def test_side_drop_into_empty_group_reuses_it_at_group_limit(self):
        view = ProjectWorkspace(Project('empty target',str(self.root), autosave='off'))
        view.resize(1100,650)
        view.show()
        for name in ('one.py','two.py'):
            path=self.root/name
            path.write_text(name)
            view.open_path(path)
        self.wait(view)
        doc=view.current
        source=view.active_group
        view.add_group()
        target=view.add_group()
        self.settle()
        bar=source.tabBar()
        bar.view=doc
        self.assertEqual(bar.target(target.mapToGlobal(qt.QPoint(2,100)))[1],'tabs')
        bar.cancel_drag()
        self.assertTrue(view.drop_editor(doc,target,'right'))
        self.assertIs(view.group_for(doc),target)
        self.assertEqual(view.editors.count(),2)
        self.assertEqual(len(view.groups),2)
        view.prepare_close()
