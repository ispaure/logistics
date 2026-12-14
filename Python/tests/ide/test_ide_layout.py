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
            self.assertLessEqual(max(widths) - min(widths), 1)
            self.assertGreater(sum(widths), bar.width() * .8)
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
        view.current.insertPlainText('edited')
        with patch.object(qt.QMessageBox, 'question', return_value=qt.QMessageBox.StandardButton.Cancel):
            self.assertFalse(page.close_project(view))
        self.assertIn(view, page.views)
        with patch.object(qt.QMessageBox, 'question', return_value=qt.QMessageBox.StandardButton.Discard):
            self.assertTrue(page.close_project(view))
        self.settle()
        self.assertEqual(page.views, [])
        self.assertTrue(page.workspace.empty_new_button.isVisible())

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
        view.resize(1050, 600)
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
                    expected.remove(source)
                    expected.insert(expected.index(anchor)+(side=='right'),source)
                    self.assertTrue(view.drop_editor(moving,anchor,side))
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
